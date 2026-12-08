"""世界库的异步入口、显式事务及精准快照。

宿主注入插件数据目录和事件总线。连接上的操作始终串行交给工作线程，
调度锁则覆盖整个推演、闲置反哺或读档流程，包括它们的非数据库阶段。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import zlib
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any, NotRequired, TypeVar, TypedDict, cast
from uuid import uuid4

from pydantic import BaseModel, ValidationError
from pydantic_core import PydanticSerializationError

from .channels.vocechat_dm import _MAX_UID
from .contracts import (
    ASSET_URL_PREFIX, PLAYER_ID, RELATION_STAGES, CharacterMovedPayload, EventNames,
    RelationChangedPayload,
)
from .event_bus import EventBus
from .logger import API_KEY_CONFIGURED
from .map import (
    BeaconNode, Journey, JourneyStatus, MapCatalog, MapLoadStatus, RouteNotFoundError, RouteOptions,
    RoutePlan, RouteService, TravelCallback, TravelHooks, TravelService, UnknownBeaconError,
)
from .models import (
    CharacterProfile, ChannelBinding, LocationNode, NpcMovementFeedback, NpcMovementIntent,
    PlayerProfile, PlayerTodo, RegionPack, RelationEdge, RelationStage, SecretDiary, StoryArc,
    WorldEvent, WorldState,
)


_T = TypeVar("_T")
_Model = TypeVar("_Model", bound=BaseModel)
_Notice = tuple[str, BaseModel]
_Json = dict[str, Any]
_WALL_TZ = timezone(timedelta(hours=8))
_MIGRATION_NAME = re.compile(r"([0-9]+)_.+\.sql")
_EVENT_ORDER = "world_time_iso DESC, tick_id DESC, id DESC"
_SNAPSHOT_FIELDS = "id, label, is_auto, created_at_iso, world_time_iso, tick_count"
MAP_FORMAT = "beacon_v3"
_MAP_NAMESPACE = "world_map"
_MAP_KEY = "catalog"
MAP_LOCATION_FIELDS = frozenset({"id", "region_id", "x", "y", "node_type", "neighbors"})
_MAP_REGION_FIELDS = frozenset({"id", "background_image_url"})
_MAP_LOCATION_EXT_FIELDS = frozenset(BeaconNode.model_fields) | MAP_LOCATION_FIELDS | {
    "world_map", "coordinates", "base_map_source", "background_image_url",
}
_MAP_REGION_EXT_FIELDS = frozenset({"world_map", "base_map", "base_map_source", "background_image_url"})
_LEGACY_REGIONS = {"jinzhou", "black_shores"}
_LEGACY_LOCATIONS = re.compile(
    r"(?:jinzhou_(?:hub|city_hall|panhua|safehouse|beacon|watchridge|tacet_hollow)"
    r"|black_shores_(?:beacon|greenhouse|relay|watchtower|silent_reef))"
)
_JOURNEY_COLUMNS = (
    "journey_id", "actor_id", "origin_id", "destination_id", "map_version", "route_json",
    "total_minutes", "departed_at", "eta_at", "arrived_at", "status", "created_at",
)
_USAGE_FIELDS = ("call_count", "prompt_tokens", "completion_tokens", "total_tokens")
_RELATION_THRESHOLDS = ((0, 0), (25, 25), (50, 50), (72, 70), (90, 88))
_RELATION_LIMITS = {"mod_director": 12, "mod_chat_bridge": 8}
_RELATION_EDITS = {"stage", "affection", "trust", "tags", "latest_impression", "ext"}
_DYNAMIC_CHARACTER_FIELDS = {
    "mood", "mood_score", "energy", "resonance_stability", "current_activity",
    "inner_monologue", "world_knowledge", "short_term_goal", "aftermath_hook",
    "current_outfit",
}
_STORY_WORLD_FIELDS = (
    "world_time_iso", "clock_mode", "speed_multiplier", "tick_count",
    "prologue_completed", "global_weather", "player_location_id",
)

# 表顺序从父表到子表：恢复时顺序写入、逆序清理。表名与列名仅来自此
# 内置白名单；快照中的数据只作为 SQL 参数，不能指定要清理或写入的表。
_ROLLBACK_COLUMNS = {
    "world_state": (
        "id", "low_power_enabled", "low_power_idle_hours", "low_power_multiplier",
        "last_player_activity_at_iso", "data_json",
    ),
    "regions": ("id", "data_json"),
    "locations": ("id", "region_id", "node_type", "data_json"),
    "characters": (
        "id", "current_location_id", "active_tier", "short_term_goal", "aftermath_hook",
        "data_json",
    ),
    "relations": ("source_id", "target_id", "data_json"),
    "events": (
        "id", "tick_id", "world_time_iso", "region_id", "location_id", "category",
        "is_milestone", "is_public", "data_json",
    ),
    "event_participants": ("event_id", "character_id"),
    "daily_summaries": ("world_date", "summary"),
    "story_arcs": ("id", "status", "data_json"),
    "secret_diaries": ("id", "character_id", "world_date", "created_at", "data_json"),
    "todos": ("id", "character_id", "status", "created_at", "data_json"),
    "journeys": _JOURNEY_COLUMNS,
}
_WORLD_TABLES = (
    "npc_movement_intents", "snapshots", "compiler_drafts", "proactive_logs",
    "module_kv", "player_profile", *reversed(_ROLLBACK_COLUMNS),
)
_MODEL_TABLES = {
    "world_state": WorldState, "player_profile": PlayerProfile, "regions": RegionPack,
    "locations": LocationNode, "characters": CharacterProfile, "relations": RelationEdge,
    "events": WorldEvent, "story_arcs": StoryArc, "secret_diaries": SecretDiary,
    "todos": PlayerTodo,
}
_PLAYER_COLUMNS = ("id", "home_location_id", "data_json")


class DatabaseError(ValueError):
    """可预期的业务拒绝。消息使用固定中文提示，便于控制台直接映射。"""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        """记录真实状态码、稳定业务码和可展示的中文提示。"""
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message

    def to_error_dict(self) -> dict[str, str]:
        """返回错误 DTO，由宿主 API 边界添加 status 包裹。"""
        return {"code": self.code, "message": self.message}


class DatabaseStorageError(RuntimeError):
    """内部存储失败，交由 API 边界统一处理为脱敏的 HTTP 500。"""


class SnapshotSummary(TypedDict):
    """快照的六项公开元数据。载荷和格式字段留在数据库内部。"""

    id: str
    label: str
    is_auto: bool
    created_at_iso: str
    world_time_iso: str
    tick_count: int


class SnapshotRestoreResult(TypedDict):
    """恢复目标、已提交的保护性备份及可选家园修复提示。"""

    restored_id: str
    backup_id: str
    warnings: NotRequired[list[str]]


class PurposeUsage(TypedDict):
    """一个用途或当天所有用途的累计请求数和用量。"""

    call_count: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class LlmUsageToday(PurposeUsage):
    """东八区现实自然日用量，字段与控制台状态 DTO 一致。"""

    date: str
    by_purpose: dict[str, PurposeUsage]


class RelationDelta(TypedDict):
    """复合结算中的单条关系增量，来源由结算入口统一指定。"""

    source_id: str
    target_id: str
    affection_delta: NotRequired[int]
    trust_delta: NotRequired[int]


def _now() -> datetime:
    """默认现实墙钟。使用固定偏移，无需依赖操作系统时区数据库。"""
    return datetime.now(_WALL_TZ)


def _json(value: Any) -> str:
    """生成紧凑 UTF-8 可编码的 JSON，禁止写入非标准 NaN 或无穷大。"""
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _model(model: type[_Model], data: Any, code: str, message: str) -> _Model:
    """重检完整模型（含嵌套字段），确保异常不回显输入或通道密钥。"""
    try:
        if isinstance(data, model):
            data = data.model_dump(mode="python", warnings=False)
        return model.model_validate(data, strict=True)
    except (ValidationError, PydanticSerializationError):
        raise DatabaseError(400, code, message) from None


def _decode_model(model: type[_Model], raw: str) -> _Model:
    """按现有模型解码，旧 JSON 缺少的新字段使用契约默认值。"""
    try:
        return model.model_validate_json(raw)
    except (ValidationError, TypeError):
        raise DatabaseStorageError("存储中的世界数据格式无效") from None


def _object(db: sqlite3.Connection, model: type[_Model], sql: str, args: tuple = ()) -> _Model | None:
    """查询一份 JSON 模型；不存在时交由具体业务决定是否报错。"""
    row = db.execute(sql, args).fetchone()
    return _decode_model(model, row[0]) if row is not None else None


def _objects(db: sqlite3.Connection, model: type[_Model], sql: str, args: tuple = ()) -> list[_Model]:
    """按调用方提供的稳定顺序解码查询结果。"""
    return [_decode_model(model, row[0]) for row in db.execute(sql, args)]


def _upsert(
    db: sqlite3.Connection, table: str, columns: tuple[str, ...], keys: tuple[str, ...],
    values: Sequence[Any],
) -> None:
    """写入内核固定列；冲突时原位更新，避免 REPLACE 删除关联行。"""
    update = ", ".join(f"{col}=excluded.{col}" for col in columns if col not in keys)
    db.execute(
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)}) "
        f"ON CONFLICT ({', '.join(keys)}) DO UPDATE SET {update}",
        values,
    )


def _put_model(db: sqlite3.Connection, table: str, model: BaseModel) -> None:
    """从同一已校验对象写入索引列与完整 JSON，避免两份状态独立更新。"""
    data = model.model_dump(mode="json")
    columns = _PLAYER_COLUMNS if table == "player_profile" else _ROLLBACK_COLUMNS[table]
    keys = ("source_id", "target_id") if table == "relations" else ("id",)
    projected = {"data_json": _json(data), **{key: data[key] for key in columns
                                            if key != "data_json" and not (table == "world_state" and key == "id")}}
    if table == "world_state":
        projected["id"] = 1
    values = [projected[name] for name in columns]
    _upsert(db, table, columns, keys, values)


def _world(db: sqlite3.Connection) -> WorldState:
    """读取唯一世界状态，首版迁移负责建立起始记录。"""
    state = _object(db, WorldState, "SELECT data_json FROM world_state WHERE id=1")
    if state is None:
        raise DatabaseStorageError("世界状态尚未建立")
    return state


def _exists(db: sqlite3.Connection, table: str, key: str) -> bool:
    """核对内核固定表的主键存在性，实体 ID 作为绑定参数。"""
    return db.execute(f"SELECT 1 FROM {table} WHERE id=?", (key,)).fetchone() is not None


def _required_id(value: str) -> None:
    """拒绝空白标识，避免被当成合法查找或写入键。"""
    if not isinstance(value, str) or not value.strip():
        raise DatabaseError(400, "INVALID_REQUEST", "请提供非空标识")


def _day(value: str) -> date:
    """现实日与游戏日都使用规范的 YYYY-MM-DD 字符串。"""
    try:
        day = date.fromisoformat(value)
    except (ValueError, TypeError):
        raise DatabaseError(400, "INVALID_REQUEST", "日期须采用 YYYY-MM-DD 格式") from None
    if day.isoformat() != value:
        raise DatabaseError(400, "INVALID_REQUEST", "日期须采用 YYYY-MM-DD 格式")
    return day


@contextmanager
def _transaction(db: sqlite3.Connection, *, immediate: bool = True) -> Iterator[None]:
    """整个读改写和提交都在同一个工作线程；异常时只回滚在途事务。"""
    db.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def _migration_statements(sql: str) -> Iterator[str]:
    """将每个分号当成候选边界，由 SQLite 识别引号、注释和触发器。"""
    start = 0
    for delimiter in re.finditer(";", sql):
        end = delimiter.end()
        if sqlite3.complete_statement(sql[start:end]):
            yield sql[start:end]
            start = end
    # SQLite 接受末句省略分号及仅有尾注释的语句；未闭合的 SQL 会报错。
    if sql[start:].strip():
        yield sql[start:]


def _migration_authorizer(action: int, *_: Any) -> int:
    """迁移脚本只负责 schema/data，事务、连接设置及外部库由执行器控制。"""
    if action in {
        sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT,
        sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_PRAGMA,
    }:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


async def _finish_shielded(task: asyncio.Task[_T]) -> tuple[_T, bool]:
    """记住调用者取消，仍等线程或提交后通知真正结束，再由调用者传播取消。"""
    cancelled = False
    while True:
        try:
            return await asyncio.shield(task), cancelled
        except asyncio.CancelledError:
            if task.cancelled():
                raise
            cancelled = True
        except Exception:
            if cancelled:
                raise asyncio.CancelledError from None
            raise


class WorldDatabase:
    """单连接世界存储，负责原子状态变更、读档与提交后的唯一广播。"""

    def __init__(
        self, data_dir: str | Path, event_bus: EventBus | None = None, *,
        migrations_dir: str | Path | None = None, now: Callable[[], datetime] = _now,
        map_catalog: MapCatalog | None = None, route_service: RouteService | None = None,
        travel_service: TravelService | None = None, map_status: MapLoadStatus | None = None,
    ) -> None:
        """从插件数据目录推导 world.db；迁移目录和墙钟可在离线验证中注入。"""
        self.db_path = Path(data_dir) / "world.db"
        self._migrations_dir = (
            Path(migrations_dir) if migrations_dir is not None else Path(__file__).with_name("migrations")
        )
        self._now = now
        self._event_bus = event_bus
        self._connection: sqlite3.Connection | None = None
        self._connection_lock = asyncio.Lock()
        self._close_task: asyncio.Task[None] | None = None
        self.schedule_lock = asyncio.Lock()
        self._schedule_waiters = 0
        if travel_service is not None:
            if route_service is not None and travel_service.route_service is not route_service:
                raise ValueError("行程与地图路由必须共用同一服务")
            route_service = travel_service.route_service
        if route_service is not None:
            if map_catalog is not None and route_service.catalog is not map_catalog:
                raise ValueError("地图目录与路由服务必须使用同一目录")
            map_catalog = route_service.catalog
        elif map_catalog is not None:
            route_service = RouteService(map_catalog)

        self.map_catalog = map_catalog
        self.route_service = route_service
        self.travel_service = travel_service or (TravelService(route_service) if route_service else None)
        self.map_status = map_status
        if map_status is None and map_catalog is not None:
            self.map_status = MapLoadStatus(
                ready=True, requested_version=map_catalog.version, active_version=map_catalog.version,
                schema_version=map_catalog.schema_version, node_count=map_catalog.node_count,
                edge_count=map_catalog.edge_count, world_units_per_meter=map_catalog.world_units_per_meter,
            )

    def check_map_ready(self) -> None:
        """显式装配的故障地图禁止路由，独立拓扑库仍可继续使用。"""
        if self.map_status is not None and not self.map_status.ready:
            raise DatabaseError(503, "MAP_UNAVAILABLE", "地图未就绪，请检查地图版本和资源")

    @staticmethod
    def route_options(state: WorldState) -> RouteOptions:
        """以当前可回滚剧情里的解锁条件核对地图通行资格。"""
        namespace = state.ext.get("world_map")
        story = namespace.get("story") if isinstance(namespace, dict) else None
        conditions = story.get("unlocked_conditions") if isinstance(story, dict) else None
        return RouteOptions(unlocked_conditions=frozenset(
            condition for condition in conditions if isinstance(condition, str)
        ) if isinstance(conditions, list) else frozenset())

    def find_map_route(self, origin: str, destination: str, state: WorldState) -> RoutePlan:
        self.check_map_ready()
        if self.route_service is None:
            raise DatabaseError(503, "MAP_UNAVAILABLE", "地图路由尚未装配")
        try:
            return self.route_service.find_route(origin, destination, self.route_options(state))
        except (UnknownBeaconError, RouteNotFoundError) as error:
            raise self._map_route_error(error) from None

    @staticmethod
    def _map_route_error(error: UnknownBeaconError | RouteNotFoundError) -> DatabaseError:
        if isinstance(error, UnknownBeaconError):
            return DatabaseError(404, "LOCATION_NOT_FOUND", "未找到指定地图信标")
        return DatabaseError(409, "ROUTE_UNREACHABLE", "没有可通行的地图路线")

    @property
    def tick_running(self) -> bool:
        """向状态面板公开共享调度是否正在占用。"""
        return self.schedule_lock.locked()

    @asynccontextmanager
    async def scheduling(self, *, wait: bool = False) -> AsyncIterator[None]:
        """共享调度互斥；主动 API 默认冲突即拒绝，宿主私聊闲置通知可等待。"""
        # 唤醒已排队的闲置处理时，不能让新的主动请求在交接时插队或阻塞等待。
        if not wait and (self.schedule_lock.locked() or self._schedule_waiters):
            raise DatabaseError(409, "TICK_IN_PROGRESS", "世界正在推演中，请稍候片刻再操作")
        self._schedule_waiters += 1
        try:
            await self.schedule_lock.acquire()
        finally:
            self._schedule_waiters -= 1
        try:
            yield
        finally:
            self.schedule_lock.release()

    def _wall_time(self, at: datetime | None = None) -> datetime:
        """将调用发生时刻统一换算为东八区，禁止把朴素时间误作宿主本地时间。"""
        value = self._now() if at is None else at
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise DatabaseError(400, "INVALID_REQUEST", "现实时间必须带时区")
        return value.astimezone(_WALL_TZ)

    def _stamp(self) -> str:
        """统一持久化现实时间精度，便于 SQLite 文本索引稳定排序。"""
        return self._wall_time().isoformat(timespec="microseconds")

    def _open(self) -> None:
        """连接与迁移全部在工作线程内完成，部分失败立即关闭本地连接。"""
        if self._connection is not None:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.db_path, isolation_level=None, check_same_thread=False)
        try:
            db.row_factory = sqlite3.Row
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise DatabaseStorageError("无法启用世界数据库的 WAL 模式")
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute("PRAGMA foreign_keys=ON")
            self._migrate(db)
        except BaseException:
            db.close()
            raise
        self._connection = db

    def _migrate(self, db: sqlite3.Connection) -> None:
        """按数值版本依次执行，每份 SQL 与该版本登记同成同败。"""
        files: dict[int, Path] = {}
        for file in self._migrations_dir.iterdir():
            match = _MIGRATION_NAME.fullmatch(file.name)
            if match:
                version = int(match[1])
                if version < 1 or version in files:
                    raise DatabaseStorageError("迁移版本必须为唯一正整数")
                files[version] = file
        if not files:
            raise DatabaseStorageError("未找到可执行的世界库迁移")
        # 先建立独立的账本。即使首份迁移失败，也能确认没有登记该版本。
        with _transaction(db):
            db.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
        for version, file in sorted(files.items()):
            with _transaction(db):
                if db.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone():
                    continue
                sql = file.read_text(encoding="utf-8-sig")
                db.set_authorizer(_migration_authorizer)
                try:
                    for statement in _migration_statements(sql):
                        db.execute(statement)
                finally:
                    db.set_authorizer(None)
                db.execute("INSERT INTO schema_migrations VALUES (?, ?)", (version, self._stamp()))

    async def _run_locked(self, operation: Callable[[], _T]) -> tuple[_T, bool]:
        """在已取得连接锁的前提下运行，取消也要等线程退出才能解锁。"""
        try:
            task = asyncio.create_task(asyncio.to_thread(operation))
            return await _finish_shielded(task)
        except (sqlite3.Error, OSError, UnicodeError, PydanticSerializationError):
            raise DatabaseStorageError("世界数据库操作失败，请检查存储状态") from None

    async def initialize(self) -> None:
        """打开并迁移数据库；同一实例重复初始化幂等。"""
        async with self._connection_lock:
            self._ensure_open_for_work()
            _, cancelled = await self._run_locked(self._open)
        if cancelled:
            raise asyncio.CancelledError

    def _ensure_open_for_work(self) -> None:
        """关闭一经预约就拒绝新的连接操作，包括仍在等锁的请求。"""
        if self._close_task is not None:
            raise DatabaseStorageError("世界数据库正在关闭或已经关闭")

    def _require_connection(self) -> sqlite3.Connection:
        """只在连接锁保护下取得已完成初始化的连接。"""
        if self._connection is None:
            raise DatabaseStorageError("世界数据库尚未初始化")
        return self._connection

    async def _run(self, operation: Callable[[sqlite3.Connection], _T]) -> _T:
        """序列化只读或专用多事务工作；禁止在异步调用方操作 SQLite 连接。"""
        async with self._connection_lock:
            self._ensure_open_for_work()
            db = self._require_connection()
            result, cancelled = await self._run_locked(lambda: operation(db))
        if cancelled:
            raise asyncio.CancelledError
        return result

    async def _broadcast(self, notices: list[_Notice]) -> None:
        """连接已解锁，订阅者可以安全回查刚提交的正式数据。"""
        if self._event_bus is not None:
            for name, payload in notices:
                await self._event_bus.publish(name, payload)

    async def _write(self, operation: Callable[[sqlite3.Connection, list[_Notice]], _T]) -> _T:
        """收集提交后通知；回滚不发，等待者取消也不丢已提交的通知。"""
        notices: list[_Notice] = []

        def commit(db: sqlite3.Connection) -> _T:
            """让操作、回滚及提交共享一个同步事务边界。"""
            with _transaction(db):
                return operation(db, notices)

        async with self._connection_lock:
            self._ensure_open_for_work()
            db = self._require_connection()
            result, cancelled = await self._run_locked(lambda: commit(db))
        if notices and self._event_bus is not None:
            _, publish_cancelled = await _finish_shielded(
                asyncio.create_task(self._broadcast(notices))
            )
            cancelled |= publish_cancelled
        if cancelled:
            raise asyncio.CancelledError
        return result

    async def close(self) -> None:
        """并发或重复关库共用一次清理，等待者取消也会等连接安全释放。"""
        if self._close_task is None:
            self._close_task = asyncio.create_task(self._close())
        _, cancelled = await _finish_shielded(self._close_task)
        if cancelled:
            raise asyncio.CancelledError

    async def _close(self) -> None:
        """在同一把连接锁下等待在途线程，兼容未初始化及启动失败。"""
        async with self._connection_lock:
            if self._connection is not None:
                await self._run_locked(self._connection.close)
                self._connection = None

    def _map_metadata(self, db: sqlite3.Connection) -> _Json | None:
        value = self._module_value(db, _MAP_NAMESPACE, _MAP_KEY)
        return value if isinstance(value, dict) and value.get("map_format") == MAP_FORMAT else None

    def is_map_source(self, db: sqlite3.Connection, entity_id: str, *, region: bool = False) -> bool:
        """优先以已验证目录识别源数据，故障启动时仍保护已播种的地图。"""
        catalog = self.map_catalog
        if catalog is not None and (
            any(item.unit == entity_id for item in catalog.list_regions()) if region
            else catalog.get_node(entity_id) is not None
        ):
            return True
        metadata = self._map_metadata(db)
        return metadata is not None and entity_id in metadata["region_ids" if region else "location_ids"]

    @staticmethod
    def protect_map_fields(current: LocationNode | RegionPack | None, patch: Mapping[str, Any], *, region=False) -> None:
        """接受原样回传的已知核心字段，拒绝修改及自定义地理源字段。"""
        protected = _MAP_REGION_FIELDS if region else MAP_LOCATION_FIELDS
        extensions = _MAP_REGION_EXT_FIELDS if region else _MAP_LOCATION_EXT_FIELDS
        declared = RegionPack.model_fields if region else LocationNode.model_fields
        prior = current.model_dump() if current is not None else {}
        ext = patch.get("ext", {})
        if (
            patch.keys() - declared.keys()
            or any(key in patch and patch[key] != prior.get(key) for key in protected - {"id"})
            or isinstance(ext, dict) and any(
                key in extensions and value != prior.get("ext", {}).get(key) for key, value in ext.items()
            )
        ):
            raise DatabaseError(409, "MAP_SOURCE_READ_ONLY", "地图源数据的分区、信标和底图字段为只读")

    def _set_map_metadata(self, db: sqlite3.Connection, metadata: _Json) -> None:
        self._put_module_value(db, _MAP_NAMESPACE, _MAP_KEY, metadata)

    def _has_legacy_map(self, db: sqlite3.Connection, metadata: _Json | None) -> bool:
        raw, = db.execute("SELECT data_json FROM world_state WHERE id=1").fetchone()
        if metadata is None:
            # 001 迁移仅写入时钟起点，任何其他内容均属于已有存档。
            return json.loads(raw).keys() != {"world_time_iso"} or any(
                db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                for table in _WORLD_TABLES if table != "world_state"
            )

        regions = {row[0] for row in db.execute("SELECT id FROM regions")}
        if regions & _LEGACY_REGIONS:
            return True
        positions = db.execute(
            "SELECT id FROM locations UNION SELECT current_location_id FROM characters "
            "UNION SELECT home_location_id FROM player_profile "
            "UNION SELECT json_extract(data_json, '$.player_location_id') FROM world_state"
        )
        return any(value and _LEGACY_LOCATIONS.fullmatch(value) for (value,) in positions)

    def _reset_world(self, db: sqlite3.Connection) -> None:
        """在播种事务中清空旧世界，保留表结构和迁移账本。"""
        for table in _WORLD_TABLES:
            db.execute(f"DELETE FROM {table}")
        db.execute("DELETE FROM sqlite_sequence WHERE name='proactive_logs'")
        _put_model(db, "world_state", WorldState(world_time_iso=self._stamp()))

    async def get_world_state(self) -> WorldState:
        """返回内部世界模型，HTTP 层负责时钟枚举投影和运行配置脱敏。"""
        return await self._run(_world)

    async def update_world_state(self, patch: Mapping[str, Any]) -> WorldState:
        """在最新世界记录上合并内部补丁，供时钟、活动刷新与序幕重置共用。"""
        def update(db: sqlite3.Connection, _: list[_Notice]) -> WorldState:
            state = _model(
                WorldState, {**_world(db).model_dump(), **patch},
                "INVALID_SETTINGS", "世界状态字段或字段组合无效",
            )
            _put_model(db, "world_state", state)
            return state

        return await self._write(update)

    async def save_world_state(self, state: WorldState) -> WorldState:
        """写入完整内部世界模型；局部改动应使用基于最新记录的补丁入口。"""
        state = _model(WorldState, state, "INVALID_SETTINGS", "世界状态字段或字段组合无效")

        def save(db: sqlite3.Connection, _: list[_Notice]) -> WorldState:
            _put_model(db, "world_state", state)
            return state

        return await self._write(save)

    async def get_player_profile(self) -> PlayerProfile | None:
        """返回当前玩家档案，内容包尚未导入时为 None。"""
        return await self._run(self._player)

    @staticmethod
    def _player(db: sqlite3.Connection) -> PlayerProfile | None:
        """按契约唯一玩家标识读取档案。"""
        return _object(db, PlayerProfile, "SELECT data_json FROM player_profile WHERE id=?", (PLAYER_ID,))

    async def save_player_profile(self, player: PlayerProfile) -> PlayerProfile:
        """保存完整玩家档案，确认家园引用指向当前世界的有效地点。"""
        player = _model(PlayerProfile, player, "INVALID_SETTINGS", "玩家档案字段无效")

        def save(db: sqlite3.Connection, _: list[_Notice]) -> PlayerProfile:
            self._require_location(db, player.home_location_id)
            _put_model(db, "player_profile", player)
            return player

        return await self._write(save)

    async def save_settings(
        self, *, world_settings: Mapping[str, Any] | None = None,
        player_profile: Mapping[str, Any] | None = None,
        enabled_modules: Mapping[str, bool] | None = None,
        module_settings: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> tuple[WorldState, PlayerProfile | None]:
        """在同事务合并设置与玩家补丁；注册用途与模组控件由控制台预先校验。"""
        patch = dict(world_settings or {})
        clock_keys = {
            "clock_mode", "speed_multiplier", "tick_interval_minutes", "low_power_enabled",
            "low_power_idle_hours", "low_power_multiplier",
        }
        setting_keys = clock_keys | {
            "debug_mode", "log_level", "dry_run_mode", "quiet_hours_start", "quiet_hours_end",
            "max_proactive_per_day", "max_images_per_day", "proactive_cooldown_minutes",
            "max_unanswered_proactive", "chat_idle_summary_minutes", "llm_timeout_seconds", "model_routes",
        }
        if patch.keys() - setting_keys or (
            player_profile is not None
            and player_profile.keys() - (PlayerProfile.model_fields.keys() - {"id"})
        ):
            raise DatabaseError(400, "INVALID_SETTINGS", "设置包含不可修改字段")

        def save(db: sqlite3.Connection, _: list[_Notice]) -> tuple[WorldState, PlayerProfile | None]:
            """使用事务内最新状态，避免并发设置覆盖其他请求刚提交的值。"""
            state = _world(db)
            data = {**state.model_dump(), **patch}
            if patch.get("clock_mode") == "realtime" and "speed_multiplier" not in patch:
                data["speed_multiplier"] = 1.0
            if data["debug_mode"] is False:
                if patch.get("dry_run_mode") is True:
                    raise DatabaseError(403, "DEBUG_MODE_REQUIRED", "请先开启开发者调试模式")
                if "dry_run_mode" not in patch:
                    data["dry_run_mode"] = False
            if isinstance(patch.get("model_routes"), Mapping):
                data["model_routes"] = {**state.model_routes, **patch["model_routes"]}
            if enabled_modules:
                data["enabled_modules"] = {**state.enabled_modules, **enabled_modules}
            if module_settings:
                data["module_settings"] = {
                    **state.module_settings,
                    **{
                        module: {**state.module_settings.get(module, {}), **values}
                        for module, values in module_settings.items()
                    },
                }
            try:
                state = WorldState.model_validate(data)
            except ValidationError as error:
                # 不返回校验异常中的原始配置，只按出错字段选择冻结的业务码。
                is_clock = any(entry["loc"] and entry["loc"][0] in clock_keys
                               for entry in error.errors(include_input=False))
                is_clock |= (
                    data["clock_mode"] == "realtime"
                    and data["speed_multiplier"] != 1.0
                )
                code = "INVALID_CLOCK_CONFIG" if is_clock else "INVALID_SETTINGS"
                raise DatabaseError(400, code, "时间或世界设置字段无效") from None
            player = self._player(db)
            if player_profile:
                current = player.model_dump() if player is not None else {}
                player = _model(
                    PlayerProfile, {**current, **player_profile},
                    "INVALID_SETTINGS", "玩家档案字段无效",
                )
                self._require_location(db, player.home_location_id)
                _put_model(db, "player_profile", player)
            if patch or enabled_modules or module_settings:
                _put_model(db, "world_state", state)
            return state, player

        return await self._write(save)

    @staticmethod
    def _require_location(db: sqlite3.Connection, location_id: str) -> LocationNode:
        """核对正式地点，供角色、玩家和推演的引用校验共用。"""
        location = _object(db, LocationNode, "SELECT data_json FROM locations WHERE id=?", (location_id,))
        if location is None:
            raise DatabaseError(404, "LOCATION_NOT_FOUND", "未找到指定地点")
        return location

    async def move_player(self, location_id: str) -> tuple[WorldState, list[CharacterProfile]]:
        """保留玩家移动的双值调用契约。"""
        state, present, _ = await self.move_player_with_journey(location_id)
        return state, present

    async def move_player_with_journey(
        self, location_id: str, *, activity_at: datetime | None = None,
    ) -> tuple[WorldState, list[CharacterProfile], Journey | None]:
        """提交位移、世界钟和行程，再按策略顺序通知回调。"""
        _required_id(location_id)
        self.check_map_ready()
        travel = self.travel_service
        if travel is None and self.map_status is not None:
            raise DatabaseError(503, "MAP_UNAVAILABLE", "地图旅行服务尚未装配")

        async def execute() -> tuple[WorldState, list[CharacterProfile], Journey | None]:
            journey = None
            notifications: list[tuple[TravelCallback, Journey]] = []
            elapsed_minutes = 0.0

            def advance_world(minutes: float) -> None:
                nonlocal elapsed_minutes
                elapsed_minutes += minutes

            initial = await self.get_world_state() if travel is not None else None
            if initial is not None and travel is not None:
                try:
                    if initial.player_location_id == location_id:
                        travel.route_service.find_route(location_id, location_id)
                    else:
                        hooks = TravelHooks()
                        hooks.on_depart(lambda departure: notifications.append((travel.hooks.emit_depart, departure)))
                        hooks.on_arrive(lambda arrival: notifications.append((travel.hooks.emit_arrive, arrival)))
                        journey = (await travel.travel(
                            PLAYER_ID, initial.player_location_id, location_id, initial.world_time_iso,
                            route_options=self.route_options(initial), advance_clock=advance_world, hooks=hooks,
                        )).journey
                except (UnknownBeaconError, RouteNotFoundError) as error:
                    raise self._map_route_error(error) from None

            def move(db: sqlite3.Connection, _: list[_Notice]):
                self._require_location(db, location_id)
                state = _world(db)
                if initial is not None and (
                    state.player_location_id != initial.player_location_id
                    or state.world_time_iso != initial.world_time_iso
                    or self.route_options(state) != self.route_options(initial)
                ):
                    raise DatabaseError(409, "PLAYER_TRAVEL_STATE_CHANGED", "位置、时间或通行条件已变更，请重新发起移动")
                old_location = state.player_location_id
                if travel is None or (journey is not None and journey.status == JourneyStatus.COMPLETED):
                    state.player_location_id = location_id
                if elapsed_minutes:
                    state.world_time_iso = (
                        datetime.fromisoformat(state.world_time_iso) + timedelta(minutes=elapsed_minutes)
                    ).isoformat()
                if activity_at is not None:
                    state.last_player_activity_at_iso = self._wall_time(activity_at).isoformat()
                if activity_at is not None or elapsed_minutes or state.player_location_id != old_location:
                    _put_model(db, "world_state", state)
                if journey is not None:
                    self._record_journey(db, journey)
                present = _objects(
                    db, CharacterProfile,
                    "SELECT data_json FROM characters WHERE current_location_id=? AND active_tier<>'dormant' ORDER BY id",
                    (state.player_location_id,),
                )
                return state, present, journey

            result = await self._write(move)
            for notify, payload in notifications:
                try:
                    result_of_hook = notify(payload)
                    if result_of_hook is not None:
                        await result_of_hook
                except Exception:
                    logging.getLogger(__name__).warning("已提交的玩家行程回调执行失败")
            return result

        if travel is None:
            return await execute()
        async with self.scheduling():
            result, cancelled = await _finish_shielded(asyncio.create_task(execute()))
        if cancelled:
            raise asyncio.CancelledError
        return result

    @staticmethod
    def _regions(db: sqlite3.Connection, nodes: Sequence[LocationNode]) -> list[RegionPack]:
        """区包内地点与独立地点表始终来自同一读视图。"""
        by_region: dict[str, list[LocationNode]] = defaultdict(list)
        for node in nodes:
            by_region[node.region_id].append(node)
        regions = _objects(db, RegionPack, "SELECT data_json FROM regions ORDER BY id")
        for region in regions:
            region.locations = by_region[region.id]
        return regions

    async def save_region(self, region: RegionPack) -> RegionPack:
        """原子保存大区及传入节点；未传入的现有节点保持可用。"""
        region = _model(RegionPack, region, "INVALID_REGION", "大区档案字段无效")
        _required_id(region.id)
        if any(node.region_id != region.id for node in region.locations):
            raise DatabaseError(400, "INVALID_LOCATION", "区包节点必须属于当前大区")

        def save(db: sqlite3.Connection, _: list[_Notice]) -> RegionPack:
            if self.is_map_source(db, region.id, region=True):
                current = _object(db, RegionPack, "SELECT data_json FROM regions WHERE id=?", (region.id,))
                self.protect_map_fields(current, region.model_dump(), region=True)
            _put_model(db, "regions", region.model_copy(update={"locations": []}))
            self._put_locations(db, region.locations)
            nodes = _objects(
                db, LocationNode, "SELECT data_json FROM locations WHERE region_id=? ORDER BY id", (region.id,),
            )
            return region.model_copy(update={"locations": nodes})

        return await self._write(save)

    async def save_locations(self, locations: Sequence[LocationNode]) -> list[LocationNode]:
        """保存完整地点模型；同批节点允许彼此引用，全部成功才发布到数据库。"""
        nodes = [_model(LocationNode, node, "INVALID_LOCATION", "地点字段无效") for node in locations]

        def save(db: sqlite3.Connection, _: list[_Notice]) -> list[LocationNode]:
            self._put_locations(db, nodes)
            return nodes

        return await self._write(save)

    def _put_locations(self, db: sqlite3.Connection, locations: Sequence[LocationNode]) -> None:
        """在最终批次状态上校验邻接；写入前核对大区，拒绝无效引用。"""
        ids = {node.id for node in locations}
        if len(ids) != len(locations):
            raise DatabaseError(400, "INVALID_LOCATION", "同一批次的地点标识不可重复")
        # 邻接校验只读取必要的 ID，批内新节点也可以互连。
        known = ids | {row[0] for row in db.execute("SELECT id FROM locations")}
        for node in locations:
            _required_id(node.id)
            if self.is_map_source(db, node.id):
                self.protect_map_fields(self._require_location(db, node.id), node.model_dump())
            if not _exists(db, "regions", node.region_id):
                raise DatabaseError(404, "REGION_NOT_FOUND", "未找到地点所属大区")
            if node.id in node.neighbors:
                raise DatabaseError(400, "INVALID_LOCATION", "地点不能与自身相邻")
            if not known.issuperset(node.neighbors):
                raise DatabaseError(404, "LOCATION_NOT_FOUND", "未找到指定邻接地点")
        for node in locations:
            _put_model(db, "locations", node)

    @staticmethod
    def _character(db: sqlite3.Connection, character_id: str) -> CharacterProfile:
        """读取已存在的角色，供正式状态写入与隔离查询使用。"""
        character = _object(db, CharacterProfile, "SELECT data_json FROM characters WHERE id=?", (character_id,))
        if character is None:
            raise DatabaseError(404, "CHARACTER_NOT_FOUND", "未找到指定角色")
        return character

    async def get_character(self, character_id: str) -> CharacterProfile:
        """返回包含最新通道配置的内部角色模型，禁止直接作为 HTTP 出参。"""
        return await self._run(lambda db: self._character(db, character_id))

    @staticmethod
    def _binding_key(binding: ChannelBinding) -> tuple[str, str] | None:
        """非空会话才占绑定键；通道类型是唯一键的一部分。"""
        if not binding.bound_session_umo:
            return None
        return binding.channel_type, binding.bound_session_umo

    @staticmethod
    def _check_bot_uid(value: Any) -> int | None:
        """控制台以十进制文本传输大 UID，存储和适配器仍使用整数。"""
        if value is None:
            return None
        if isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value):
            value = int(value)
        if type(value) is not int or not 1 <= value <= _MAX_UID:
            raise DatabaseError(400, "INVALID_CHANNEL_BINDING", f"Bot UID 必须是 1 至 {_MAX_UID} 之间的正整数，也可留空")
        return value

    def _checked_bindings(
        self, db: sqlite3.Connection, character_id: str, values: Any,
        old_bindings: Sequence[ChannelBinding],
    ) -> list[ChannelBinding]:
        """先查同角色双份声明，再查跨角色启用占用，最后检查主绑定及掩码。"""
        if not isinstance(values, list):
            raise DatabaseError(400, "INVALID_CHANNEL_BINDING", "通道绑定须为数组")
        bindings = []
        for value in values:
            if isinstance(value, ChannelBinding):
                value = value.model_dump(mode="python", warnings=False)
            if isinstance(value, Mapping) and "bot_uid" in value:
                value = {**value, "bot_uid": self._check_bot_uid(value["bot_uid"])}
            bindings.append(_model(ChannelBinding, value, "INVALID_CHANNEL_BINDING", "通道绑定字段无效"))
        seen: set[tuple[str, str]] = set()
        enabled: set[tuple[str, str]] = set()
        for binding in bindings:
            key = self._binding_key(binding)
            if key is not None:
                if key in seen:
                    raise DatabaseError(409, "SESSION_BINDING_CONFLICT", "同一角色不能重复绑定该会话")
                seen.add(key)
                if binding.enabled:
                    enabled.add(key)
        if enabled:
            # 只读取启用的、具有实际会话键的条目。这里的默认值兼容早期没有
            # enabled 或 channel_type 字段但可按冻结模型默认值读取的绑定。
            rows = db.execute(
                """SELECT coalesce(json_extract(b.value, '$.channel_type'), 'vocechat_dm'),
                          json_extract(b.value, '$.bound_session_umo')
                   FROM characters c, json_each(c.data_json, '$.channel_bindings') b
                   WHERE c.id<>? AND coalesce(json_extract(b.value, '$.enabled'), 1)=1""",
                (character_id,),
            )
            if any(tuple(row) in enabled for row in rows):
                raise DatabaseError(409, "SESSION_BINDING_CONFLICT", "该会话已由另一角色启用绑定")
        if sum(binding.enabled and binding.is_primary for binding in bindings) > 1:
            raise DatabaseError(400, "INVALID_CHANNEL_BINDING", "同一角色只能启用一个主通道绑定")
        for binding in bindings:
            if binding.api_key != API_KEY_CONFIGURED:
                continue
            key = self._binding_key(binding)
            if key is not None:
                matches = [old for old in old_bindings if self._binding_key(old) == key]
            else:
                matches = [
                    old for old in old_bindings
                    if not old.bound_session_umo and
                    (old.channel_type, old.bot_uid, old.target_id)
                    == (binding.channel_type, binding.bot_uid, binding.target_id)
                ]
            if len(matches) != 1 or not matches[0].api_key:
                raise DatabaseError(400, "INVALID_CHANNEL_BINDING", "无法唯一匹配已有通道密钥")
            binding.api_key = matches[0].api_key
        return bindings

    @staticmethod
    def _unique_chat_character(db: sqlite3.Connection, session_umo: str) -> str | None:
        matches = db.execute(
            "SELECT c.id FROM characters c, json_each(c.data_json, '$.channel_bindings') b "
            "WHERE json_extract(b.value, '$.bound_session_umo')=? "
            "AND coalesce(json_extract(b.value, '$.enabled'), 1)=1 LIMIT 2",
            (session_umo,),
        ).fetchall()
        return matches[0][0] if len(matches) == 1 else None

    def _save_character(
        self, db: sqlite3.Connection, character_id: str, patch: Mapping[str, Any], *,
        replace: bool = False,
    ) -> CharacterProfile:
        """整批校验档案、绑定及地点，在成功写入前不改变原数据。"""
        old = _object(db, CharacterProfile, "SELECT data_json FROM characters WHERE id=?", (character_id,))
        data = old.model_dump() if old is not None and not replace else {}
        patch = dict(patch)
        if "channel_bindings" in patch:
            patch["channel_bindings"] = self._checked_bindings(
                db, character_id, patch["channel_bindings"], old.channel_bindings if old else (),
            )
        if old is not None and not replace and isinstance(patch.get("visual"), Mapping):
            patch["visual"] = {**old.visual.model_dump(), **patch["visual"]}
        character = _model(
            CharacterProfile, {**data, **patch, "id": character_id},
            "INVALID_CHARACTER", "角色档案字段无效",
        )
        self._require_location(db, character.current_location_id)
        _put_model(db, "characters", character)
        previous = old.channel_bindings if old is not None else []
        if previous != character.channel_bindings:
            enabled_sessions = {item.bound_session_umo for item in character.channel_bindings if item.enabled}
            revoked = {item.bound_session_umo for item in previous if item.enabled} - enabled_sessions
            # 不同通道可以保存同一 UMO，但宿主事件无法区分这些绑定。
            revoked.update(
                session for session in enabled_sessions if session and self._unique_chat_character(db, session) is None
            )
            revoked.discard("")
            if revoked:
                db.executemany(
                    "UPDATE npc_movement_intents SET status='withdrawn' "
                    "WHERE source_session_hash=? AND status='pending'",
                    ((sha256(session.encode("utf-8")).hexdigest(),) for session in revoked),
                )
        return character

    async def save_character(self, character: CharacterProfile | Mapping[str, Any]) -> CharacterProfile:
        """保存完整角色模型或按 ID 更新字段并保留省略的档案和绑定。"""
        data = character.model_dump(warnings=False) if isinstance(character, CharacterProfile) else dict(character)
        character_id = data.get("id")
        _required_id(character_id)
        if character_id == PLAYER_ID:
            raise DatabaseError(400, "INVALID_CHARACTER", "玩家标识不能用作角色档案")
        return await self._write(
            lambda db, _: self._save_character(db, character_id, data, replace=isinstance(character, CharacterProfile))
        )

    async def save_channel_bindings(
        self, character_id: str, bindings: list[ChannelBinding | Mapping[str, Any]],
    ) -> CharacterProfile:
        """替换现有角色的绑定数组。数组重复、跨角色占用或主绑定冲突均整批拒绝。"""
        def save(db: sqlite3.Connection, _: list[_Notice]) -> CharacterProfile:
            self._character(db, character_id)
            return self._save_character(db, character_id, {"channel_bindings": bindings})

        return await self._write(save)

    async def read_console_state(self) -> _Json:
        """取得首屏数据库侧数据的一致视图；M1.5 另装配宿主及脱敏投影。"""
        wall_date = self._wall_time().date().isoformat()

        def read(db: sqlite3.Connection) -> _Json:
            nodes = _objects(db, LocationNode, "SELECT data_json FROM locations ORDER BY id")
            return {
                "world_state": _world(db),
                "player_profile": self._player(db),
                "regions": self._regions(db, nodes),
                "locations": nodes,
                "characters": _objects(db, CharacterProfile, "SELECT data_json FROM characters ORDER BY id"),
                "relations": _objects(db, RelationEdge, "SELECT data_json FROM relations ORDER BY source_id, target_id"),
                "active_arcs": _objects(db, StoryArc, "SELECT data_json FROM story_arcs WHERE status='active' ORDER BY id"),
                "pending_todos": _objects(
                    db, PlayerTodo, "SELECT data_json FROM todos WHERE status='pending' ORDER BY created_at DESC, id DESC",
                ),
                "pending_drafts": db.execute("SELECT count(*) FROM compiler_drafts WHERE status='pending'").fetchone()[0],
                "llm_usage_today": self._llm_usage(db, wall_date),
            }

        return await self._run(read)

    async def read_status(self) -> _Json:
        """取得状态页所需世界状态、最新事件标识、真实配额与自然日用量。"""
        wall_date = self._wall_time().date().isoformat()

        def read(db: sqlite3.Connection) -> _Json:
            latest = db.execute(f"SELECT id FROM events ORDER BY {_EVENT_ORDER} LIMIT 1").fetchone()
            counts = self._delivery_counts(db, wall_date)
            return {
                "world_state": _world(db),
                "latest_event_id": latest[0] if latest is not None else None,
                "today_proactive_count": counts["text"],
                "today_image_count": counts["image"],
                "llm_usage_today": self._llm_usage(db, wall_date),
            }

        result = await self._run(read)
        result["tick_running"] = self.tick_running
        return result

    @staticmethod
    def _relation_baseline(db: sqlite3.Connection, source_id: str, target_id: str, stamp: str) -> RelationEdge:
        """统一验证方向与角色存在性，缺省边从陌生和零分开始。"""
        _required_id(source_id)
        _required_id(target_id)
        if source_id == PLAYER_ID or source_id == target_id:
            raise DatabaseError(400, "INVALID_RELATION", "关系须从角色指向玩家或另一名角色")
        if not _exists(db, "characters", source_id) or (
            target_id != PLAYER_ID and not _exists(db, "characters", target_id)
        ):
            raise DatabaseError(404, "CHARACTER_NOT_FOUND", "关系引用的角色不存在")
        edge = _object(
            db, RelationEdge, "SELECT data_json FROM relations WHERE source_id=? AND target_id=?",
            (source_id, target_id),
        )
        return edge if edge is not None else RelationEdge(
            source_id=source_id, target_id=target_id, updated_at=stamp,
        )

    @staticmethod
    def _store_relation(
        db: sqlite3.Connection, notices: list[_Notice], before: RelationEdge, after: RelationEdge,
        source_module: str, trace_id: str, stamp: str, *, insert_unchanged: bool = False,
    ) -> RelationEdge:
        """忽略纯时间戳变化，并为真正改变的关系生成一条实际变化载荷。"""
        if before == after:
            if insert_unchanged and db.execute(
                "SELECT 1 FROM relations WHERE source_id=? AND target_id=?",
                (after.source_id, after.target_id),
            ).fetchone() is None:
                # 手动创建零分关系仍可建立边。现有同值关系连 SQL 写入都跳过。
                _put_model(db, "relations", after)
            return before
        after.updated_at = stamp
        payload = RelationChangedPayload(
            source_id=after.source_id, target_id=after.target_id,
            old_stage=before.stage, new_stage=after.stage, affection=after.affection, trust=after.trust,
            affection_delta=after.affection - before.affection, trust_delta=after.trust - before.trust,
            source_module=source_module, trace_id=trace_id,
        )
        _put_model(db, "relations", after)
        notices.append((EventNames.RELATION_CHANGED, payload))
        return after

    def _apply_relation_delta(
        self, db: sqlite3.Connection, notices: list[_Notice], source_id: str, target_id: str,
        affection_delta: int, trust_delta: int, source_module: str, trace_id: str,
    ) -> RelationEdge:
        """独立增量、导演和对话复用同一读改写逻辑；调用者已经开启事务。"""
        if type(affection_delta) is not int or type(trust_delta) is not int:
            raise DatabaseError(400, "INVALID_RELATION", "关系增量须为整数")
        stamp = self._stamp()
        old = self._relation_baseline(db, source_id, target_id, stamp)
        cap = _RELATION_LIMITS.get(source_module)
        if cap is not None:
            affection_delta = max(-cap, min(cap, affection_delta))
            trust_delta = max(-cap, min(cap, trust_delta))
        affection = max(0, min(100, old.affection + affection_delta))
        trust = max(0, min(100, old.trust + trust_delta))
        wanted = max(
            index for index, (minimum_affection, minimum_trust) in enumerate(_RELATION_THRESHOLDS)
            if affection >= minimum_affection and trust >= minimum_trust
        )
        current = RELATION_STAGES.index(old.stage)
        # 只在确有数值变化时考虑升降档，单笔增量最多向目标阶段移动一格。
        if (affection, trust) == (old.affection, old.trust):
            return old
        stage = RELATION_STAGES[max(current - 1, min(current + 1, wanted))]
        new = old.model_copy(update={"affection": affection, "trust": trust, "stage": stage})
        return self._store_relation(db, notices, old, new, source_module, trace_id, stamp)

    async def apply_relation_delta(
        self, source_id: str, target_id: str, affection_delta: int, trust_delta: int,
        source_module: str, *, trace_id: str = "",
    ) -> RelationEdge:
        """原子累加一条有向边，执行来源限幅、全局数值钳制和单档变更。"""
        return await self._write(
            lambda db, notices: self._apply_relation_delta(
                db, notices, source_id, target_id, affection_delta, trust_delta, source_module, trace_id,
            )
        )

    async def save_relation_manual(
        self, source_id: str, target_id: str, *, stage: RelationStage | None = None,
        affection: int | None = None, trust: int | None = None,
        tags: list[str] | None = None, latest_impression: str | None = None,
        ext: _Json | None = None, source_module: str = "mod_world_packs", trace_id: str = "",
    ) -> RelationEdge:
        """按绝对值覆盖提供的字段；只校验契约范围，沿用未传字段和阶段。"""
        patch = {
            field: value for field, value in {
                "stage": stage, "affection": affection, "trust": trust, "tags": tags,
                "latest_impression": latest_impression, "ext": ext,
            }.items() if value is not None
        }
        if not patch:
            raise DatabaseError(400, "INVALID_RELATION", "请提供至少一个可修改的关系字段")

        def save(db: sqlite3.Connection, notices: list[_Notice]) -> RelationEdge:
            stamp = self._stamp()
            before = self._relation_baseline(db, source_id, target_id, stamp)
            after = _model(
                RelationEdge, {**before.model_dump(), **patch},
                "INVALID_RELATION", "关系数值、阶段或附加字段无效",
            )
            return self._store_relation(
                db, notices, before, after, source_module, trace_id, stamp, insert_unchanged=True,
            )

        return await self._write(save)

    def _apply_relation_batch(
        self, db: sqlite3.Connection, notices: list[_Notice], changes: Sequence[RelationDelta],
        source_module: str, trace_id: str,
    ) -> None:
        """每个事务中一条边只结算一次，防止重复项叠加绕过限幅或单档上限。"""
        processed: set[tuple[str, str]] = set()
        for change in changes:
            if not isinstance(change, Mapping):
                raise DatabaseError(400, "INVALID_RELATION", "关系增量项必须是对象")
            source_id, target_id = change.get("source_id"), change.get("target_id")
            _required_id(source_id)
            _required_id(target_id)
            edge = (source_id, target_id)
            if edge in processed:
                raise DatabaseError(400, "INVALID_RELATION", "同一批次不能重复结算一条关系")
            processed.add(edge)
            self._apply_relation_delta(
                db, notices, source_id, target_id, change.get("affection_delta", 0),
                change.get("trust_delta", 0), source_module, trace_id,
            )

    @staticmethod
    def _update_character_state(character: CharacterProfile, changes: Mapping[str, Any]) -> CharacterProfile:
        """结算只能更新动态态；唯一的位置入口是经过拓扑校验的 moves。"""
        if not isinstance(changes, Mapping) or changes.keys() - _DYNAMIC_CHARACTER_FIELDS:
            raise DatabaseError(400, "INVALID_CHARACTER", "结算包含不可修改的角色字段")
        patch = dict(changes)
        data = character.model_dump()
        if "current_outfit" in patch:
            data["visual"]["current_outfit"] = patch.pop("current_outfit")
        return _model(
            CharacterProfile, {**data, **patch}, "INVALID_CHARACTER", "角色动态状态无效",
        )

    def plan_scene_route(
        self, state: WorldState, nodes: Mapping[str, LocationNode], start: str, end: str,
        via: str | None = None, *, allow_cross_region: bool = True,
    ) -> RoutePlan | None:
        """同一入口为导演候选与事务校验提供路线，独立拓扑库用自定义邻接。"""
        self.check_map_ready()
        if start not in nodes or end not in nodes:
            raise DatabaseError(404, "LOCATION_NOT_FOUND", "移动的起点或目标不存在")
        crossing = nodes[start].region_id != nodes[end].region_id
        if crossing and not allow_cross_region:
            raise DatabaseError(409, "ROUTE_UNREACHABLE", "现场参与者的跨区行程须明确安排")
        if self.route_service is None:
            if self._reachable_custom(nodes, start, end, via):
                return None
        elif start == end and self.map_catalog is not None and self.map_catalog.get_node(start) is None:
            # 自建剧情地点可以原地定场。
            if via is None:
                return None
        else:
            route = self.find_map_route(start, end, state)
            if via is None or any(
                via in (step.from_id, step.to_id) and nodes[step.from_id].region_id != nodes[step.to_id].region_id
                for step in route.steps if step.from_id in nodes and step.to_id in nodes
            ):
                return route
        raise DatabaseError(409, "ROUTE_UNREACHABLE", "角色无法沿有效路径到达移动目标")

    @staticmethod
    def _reachable_custom(nodes: Mapping[str, LocationNode], start: str, end: str, via: str | None) -> bool:
        first, last = nodes[start].region_id, nodes[end].region_id
        crossing = first != last
        if crossing:
            if via not in nodes or nodes[via].node_type != "beacon":
                return False
        elif via is not None:
            return False
        remaining = deque([start])
        seen = {start}
        while remaining:
            key = remaining.popleft()
            if key == end:
                return True
            for adjacent in nodes[key].neighbors:
                if adjacent in seen or adjacent not in nodes:
                    continue
                region = nodes[adjacent].region_id
                if region not in {first, last}:
                    continue
                if nodes[key].region_id != region and via not in (key, adjacent):
                    continue
                seen.add(adjacent)
                remaining.append(adjacent)
        return False

    def _event_moves(
        self, db: sqlite3.Connection, state: WorldState, event: WorldEvent, moves: Sequence[Mapping[str, Any]],
    ) -> tuple[dict[str, CharacterProfile], list[_Json], dict[str, RoutePlan]]:
        """按事务内当前位置校验移动，仅记录真正发生的角色位置变化。"""
        nodes = {
            node.id: node for node in _objects(db, LocationNode, "SELECT data_json FROM locations")
        }
        scene = nodes.get(event.location_id)
        if scene is None:
            raise DatabaseError(404, "LOCATION_NOT_FOUND", "事件指定的地点不存在")
        if scene.region_id != event.region_id:
            raise DatabaseError(400, "INVALID_REQUEST", "事件地点与大区不一致")
        characters = {
            key: self._character(db, key) for key in dict.fromkeys(event.participants) if key != PLAYER_ID
        }
        planned: list[_Json] = []
        routes: dict[str, RoutePlan] = {}
        moved: set[str] = set()
        declared_beacons = {
            (move.get("character_id"), move.get("from_location_id"), move.get("to_location_id")):
                move.get("via_beacon_id")
            for move in event.planned_moves
            if all(isinstance(move.get(field), str)
                   for field in ("character_id", "from_location_id", "to_location_id"))
        }
        for move in moves:
            if not isinstance(move, Mapping):
                raise DatabaseError(400, "INVALID_REQUEST", "移动项必须是对象")
            key, destination = move.get("character_id"), move.get("to_location_id")
            _required_id(key)
            _required_id(destination)
            if key not in characters or key in moved:
                raise DatabaseError(400, "INVALID_REQUEST", "仅允许参与角色各移动一次，不能代玩家移动")
            moved.add(key)
            character = characters[key]
            origin = character.current_location_id
            if move.get("from_location_id", origin) != origin:
                raise DatabaseError(409, "CHARACTER_LOCATION_CHANGED", "角色位置已变更，请重新定场")
            if destination not in nodes:
                raise DatabaseError(404, "LOCATION_NOT_FOUND", "移动目标地点不存在")
            via = move.get("via_beacon_id", declared_beacons.get((key, origin, destination)))
            if via is not None:
                _required_id(via)
            route = self._require_event_route(state, nodes, origin, destination, via)
            if origin == destination:
                continue
            if route is not None:
                routes[key] = route
            actual = {"character_id": key, "from_location_id": origin, "to_location_id": destination}
            if via is not None:
                actual["via_beacon_id"] = via
            planned.append(actual)
            character.current_location_id = destination

        if event.scene_mode == "in_person":
            for character in characters.values():
                self._require_event_route(state, nodes, character.current_location_id, scene.id, allow_cross_region=False)
            if PLAYER_ID in event.participants:
                self._require_event_route(state, nodes, state.player_location_id, scene.id, allow_cross_region=False)
        return characters, planned, routes

    def _require_event_route(self, *args, **kwargs) -> RoutePlan | None:
        try:
            return self.plan_scene_route(*args, **kwargs)
        except DatabaseError as error:
            if error.code == "ROUTE_UNREACHABLE" and self.route_service is None:
                raise DatabaseError(400, "INVALID_REQUEST", error.message) from None
            raise

    async def commit_event_with_moves(
        self, event: WorldEvent, moves: Sequence[Mapping[str, Any]] = (), *,
        character_updates: Mapping[str, Mapping[str, Any]] | None = None,
        relation_deltas: Sequence[RelationDelta] = (), prologue_completed: bool = False,
        expected_npc_movements: Mapping[str, str] | None = None, trace_id: str = "",
    ) -> WorldEvent:
        """原子结算事件、参与关系、角色移动/动态态、关系增量和序幕标记。

        导演在进入需与读档互斥的完整流程前持有 scheduling()，本方法
        只占用连接锁。已提交的 planned_moves 按实际移动重建，不能伪造位置。
        """
        event = _model(WorldEvent, event, "INVALID_REQUEST", "世界事件字段无效")
        if event.scene_mode == "remote" and moves:
            raise DatabaseError(400, "INVALID_REQUEST", "远程连线场景不能移动角色")
        _required_id(event.id)

        def commit(db: sqlite3.Connection, notices: list[_Notice]) -> WorldEvent:
            state = _world(db)
            mark_prologue = prologue_completed or event.category == "prologue"
            if mark_prologue and state.prologue_completed:
                raise DatabaseError(409, "PROLOGUE_ALREADY_COMPLETED", "序幕已完成")
            characters, actual_moves, routes = self._event_moves(db, state, event, moves)
            # 同进程由调度锁互斥；另一连接写入或控制台停用角色后，不得执行旧的意图候选。
            if expected_npc_movements:
                for move in actual_moves:
                    key = move["character_id"]
                    if key in expected_npc_movements and (characters[key].active_tier == "dormant" or not db.execute(
                        "SELECT 1 FROM npc_movement_intents WHERE character_id=? AND destination_location_id=? "
                        "AND source_message_hash=? AND status='pending'",
                        (key, move["to_location_id"], expected_npc_movements[key]),
                    ).fetchone()):
                        raise DatabaseError(409, "NPC_MOVEMENT_INTENT_CHANGED", "角色行动意图已变更，请重新定场")
            updates = character_updates or {}
            if updates.keys() - characters.keys():
                raise DatabaseError(400, "INVALID_CHARACTER", "只能结算本场参与角色的动态状态")
            committed = event.model_copy(update={"planned_moves": actual_moves})
            _put_model(db, "events", committed)
            # 只有真正发生的位置变化可以履行意图；失败、演练或省略执行项均不消耗。
            db.executemany(
                "UPDATE npc_movement_intents SET status='completed', committed_event_id=? "
                "WHERE status='pending' AND character_id=? AND destination_location_id=?",
                ((event.id, move["character_id"], move["to_location_id"]) for move in actual_moves),
            )
            db.execute("DELETE FROM event_participants WHERE event_id=?", (event.id,))
            db.executemany(
                "INSERT INTO event_participants VALUES (?, ?)",
                ((event.id, key) for key in dict.fromkeys(event.participants)),
            )

            for move in actual_moves:
                notices.append((EventNames.CHARACTER_MOVED, CharacterMovedPayload(
                    **{key: move[key] for key in ("character_id", "from_location_id", "to_location_id")},
                    source_module="mod_director", event_id=event.id, trace_id=trace_id,
                )))
            changed = dict.fromkeys([*(move["character_id"] for move in actual_moves), *updates])
            for key in changed:
                character = characters[key]
                if key in updates:
                    character = self._update_character_state(character, updates[key])
                _put_model(db, "characters", character)

            if routes:
                # 事件结算时角色已抵达，按路线耗时回推其出发时间。
                try:
                    arrival = datetime.fromisoformat(event.world_time_iso)
                    if arrival.utcoffset() is None:
                        raise ValueError
                    arrival = arrival.astimezone(_WALL_TZ)
                except ValueError:
                    raise DatabaseError(400, "INVALID_REQUEST", "移动事件须有带时区的世界时间") from None
                for key, route in routes.items():
                    self._record_journey(db, Journey(
                        journey_id=uuid4().hex, actor_id=key, origin_id=route.origin_id,
                        destination_id=route.destination_id, route=route, map_version=route.map_version,
                        departed_at=(arrival - timedelta(minutes=route.total_minutes)).isoformat(),
                        eta_at=arrival.isoformat(), arrived_at=arrival.isoformat(), status=JourneyStatus.COMPLETED,
                    ))

            # 放在事件与角色写入之后。一条关系或最终状态落盘失败时整笔回滚。
            self._apply_relation_batch(db, notices, relation_deltas, "mod_director", trace_id)
            if mark_prologue or event.tick_id > state.tick_count:
                state.prologue_completed |= mark_prologue
                state.tick_count = max(event.tick_id, state.tick_count)
                _put_model(db, "world_state", state)
            return committed

        return await self._write(commit)

    @staticmethod
    def _put_todo(db: sqlite3.Connection, todo: PlayerTodo) -> None:
        """待办归属现存角色；全量待办与闲置反哺共用引用核验。"""
        if not _exists(db, "characters", todo.character_id):
            raise DatabaseError(404, "CHARACTER_NOT_FOUND", "待办引用的角色不存在")
        _put_model(db, "todos", todo)

    async def save_todo(self, todo: PlayerTodo) -> PlayerTodo:
        """保存单条完整待办模型，HTTP 操作合并与门禁由聊天卡带负责。"""
        todo = _model(PlayerTodo, todo, "INVALID_TODO", "待办字段无效")

        def save(db: sqlite3.Connection, _: list[_Notice]) -> PlayerTodo:
            self._put_todo(db, todo)
            return todo

        return await self._write(save)

    async def save_story_arc(self, arc: StoryArc) -> StoryArc:
        """持久化暗线全量状态，供导演读取、结算及快照恢复。"""
        arc = _model(StoryArc, arc, "INVALID_REQUEST", "暗线字段无效")

        def save(db: sqlite3.Connection, _: list[_Notice]) -> StoryArc:
            _put_model(db, "story_arcs", arc)
            return arc

        return await self._write(save)

    async def save_secret_diary(self, diary: SecretDiary) -> SecretDiary:
        """把角色私密日记写入独立表，公开日结接口不会读取此表。"""
        diary = _model(SecretDiary, diary, "INVALID_REQUEST", "日记字段无效")

        def save(db: sqlite3.Connection, _: list[_Notice]) -> SecretDiary:
            self._character(db, diary.character_id)
            _put_model(db, "secret_diaries", diary)
            return diary

        return await self._write(save)

    async def query_pending_npc_movements(self) -> list[NpcMovementIntent]:
        """供导演取用，不把私聊队列或来源标识加入控制台/角色记忆投影。"""
        return await self._run(lambda db: [
            NpcMovementIntent(**dict(row)) for row in db.execute(
                "SELECT character_id, destination_location_id, source_message_hash FROM npc_movement_intents "
                "WHERE status='pending' ORDER BY created_at, character_id",
            )
        ])

    @staticmethod
    def _pending_npc_movement(
        db: sqlite3.Connection, character_id: str, session_umo: str,
    ) -> NpcMovementIntent | None:
        row = db.execute(
            "SELECT character_id, destination_location_id, source_message_hash FROM npc_movement_intents "
            "WHERE character_id=? AND source_session_hash=? AND status='pending'",
            (character_id, sha256(session_umo.encode("utf-8")).hexdigest()),
        ).fetchone()
        return NpcMovementIntent(**dict(row)) if row is not None else None

    async def get_pending_npc_movement(self, character_id: str, session_umo: str) -> NpcMovementIntent | None:
        """仅查询该私聊能够撤回的行程。"""
        return await self._run(lambda db: self._pending_npc_movement(db, character_id, session_umo))

    async def read_chat_location(
        self, character_id: str, binding: ChannelBinding, *, module_id: str,
    ) -> tuple[str, list[LocationNode], NpcMovementIntent | None] | None:
        """在同一读边界复核绑定、正式位置和该会话的待结算行程。"""
        session_umo = binding.bound_session_umo

        def read(db: sqlite3.Connection) -> tuple[str, list[LocationNode], NpcMovementIntent | None] | None:
            with _transaction(db, immediate=False):
                if (not _world(db).enabled_modules.get(module_id, True)
                        or self._unique_chat_character(db, session_umo) != character_id):
                    return None
                character = self._character(db, character_id)
                if character.active_tier == "dormant" or binding not in character.channel_bindings:
                    return None
                return (
                    character.current_location_id,
                    _objects(db, LocationNode, "SELECT data_json FROM locations ORDER BY id"),
                    self._pending_npc_movement(db, character_id, session_umo),
                )

        return await self._run(read)

    async def withdraw_pending_npc_movement(self, session_umo: str, intent: NpcMovementIntent) -> None:
        """模型反哺失败时仍可撤回已核实的旧意图，不推进聊天水位。"""
        def withdraw(db: sqlite3.Connection, _notices: list[_Notice]) -> None:
            if self._unique_chat_character(db, session_umo) == intent.character_id:
                db.execute(
                    "UPDATE npc_movement_intents SET status='withdrawn' WHERE character_id=? AND "
                    "source_session_hash=? AND source_message_hash=? AND status='pending'",
                    (intent.character_id, sha256(session_umo.encode("utf-8")).hexdigest(), intent.source_message_hash),
                )

        await self._write(withdraw)

    def _apply_npc_movement_feedback(
        self, db: sqlite3.Connection, character: CharacterProfile, session_umo: str, feedback: NpcMovementFeedback,
    ) -> None:
        """同一水位事务写入或撤回意图，从不修改角色位置。"""
        # 控制台改绑不持有推演锁。用写入事务内的最新绑定排除竞态和跨通道同 UMO 歧义。
        if self._unique_chat_character(db, session_umo) != character.id:
            return
        destination = feedback.destination_location_id
        session_hash = sha256(session_umo.encode("utf-8")).hexdigest()
        if feedback.kind == "withdraw":
            db.execute(
                "UPDATE npc_movement_intents SET status='withdrawn' WHERE character_id=? AND "
                "(? IS NULL OR destination_location_id=?) AND source_session_hash=? AND status='pending'",
                (character.id, destination, destination, session_hash),
            )
        elif (character.id != PLAYER_ID and character.active_tier != "dormant"
              and _exists(db, "locations", destination)):
            self.check_map_ready()
            if self.map_catalog is not None and self.map_catalog.get_node(destination) is None:
                raise DatabaseError(404, "LOCATION_NOT_FOUND", "未找到指定地图信标")
            if destination == character.current_location_id:
                # An accepted replacement at the current location needs no move, but it retires the old plan.
                db.execute(
                    "UPDATE npc_movement_intents SET status='withdrawn' WHERE character_id=? AND status='pending' "
                    "AND source_message_hash<>?",
                    (character.id, feedback.source_message_hash),
                )
                return
            db.execute(
                "INSERT INTO npc_movement_intents "
                "(character_id, destination_location_id, source_session_hash, source_message_hash, created_at, status) "
                "VALUES (?, ?, ?, ?, ?, 'pending') ON CONFLICT(character_id) DO UPDATE SET "
                "destination_location_id=excluded.destination_location_id, source_session_hash=excluded.source_session_hash, "
                "source_message_hash=excluded.source_message_hash, "
                "created_at=CASE WHEN npc_movement_intents.status='pending' AND "
                "npc_movement_intents.destination_location_id=excluded.destination_location_id "
                "THEN npc_movement_intents.created_at ELSE excluded.created_at END, "
                "status='pending', committed_event_id=NULL "
                "WHERE npc_movement_intents.source_message_hash<>excluded.source_message_hash",
                (character.id, destination, session_hash, feedback.source_message_hash, self._stamp()),
            )

    async def commit_idle_feedback(
        self, character_id: str, session_umo: str, watermark: _Json, *,
        expected_watermark: _Json | None = None, character_updates: Mapping[str, Any] | None = None,
        relation_deltas: Sequence[RelationDelta] = (), todos: Sequence[PlayerTodo] = (),
        npc_movement: NpcMovementFeedback | None = None, trace_id: str = "",
    ) -> bool:
        """同时写入闲置反哺和新水位；相同水位重试直接返回 False。

        薄壳或卡带用 scheduling() 包住会话复核、模型处理与本次写入。
        expected_watermark 是提取前读取的值；失败或旧水位不匹配均不推进。
        """
        _required_id(character_id)
        _required_id(session_umo)
        if (
            not isinstance(watermark, dict)
            or type(watermark.get("last_message_count")) is not int
            or watermark["last_message_count"] < 0
            or not isinstance(watermark.get("last_message_hash"), str)
            or not isinstance(watermark.get("last_summarized_at_iso"), str)
            or ("conversation_id" in watermark and not isinstance(watermark["conversation_id"], str))
        ):
            raise DatabaseError(400, "INVALID_REQUEST", "闲置对话水位线格式无效")
        key = f"idle_watermark:{character_id}:{session_umo}"

        def commit(db: sqlite3.Connection, notices: list[_Notice]) -> bool:
            character = self._character(db, character_id)
            original = self._module_value(db, "mod_chat_bridge", key)
            if original == watermark or (
                original is not None
                and original["last_message_count"] == watermark["last_message_count"]
                and original["last_message_hash"] == watermark["last_message_hash"]
                and original.get("conversation_id") == watermark.get("conversation_id")
            ):
                return False
            if original != expected_watermark:
                raise DatabaseError(409, "IDLE_WATERMARK_CHANGED", "对话已由另一任务处理，请重新读取水位线")
            if character_updates:
                revised = self._update_character_state(character, character_updates)
                _put_model(db, "characters", revised)
            for todo in todos:
                validated = _model(PlayerTodo, todo, "INVALID_TODO", "待办字段无效")
                if validated.character_id != character_id:
                    raise DatabaseError(400, "INVALID_TODO", "只能反哺当前角色的待办")
                self._put_todo(db, validated)
            if npc_movement is not None:
                validated = _model(NpcMovementFeedback, npc_movement, "INVALID_REQUEST", "角色行动意图无效")
                self._apply_npc_movement_feedback(db, character, session_umo, validated)
            self._apply_relation_batch(db, notices, relation_deltas, "mod_chat_bridge", trace_id)
            self._put_module_value(db, "mod_chat_bridge", key, watermark)
            return True

        return await self._write(commit)

    async def query_recent_events(self, limit: int = 8) -> list[WorldEvent]:
        """导演全局 L1，允许查看全局事件；角色记忆须走独立隔离接口。"""
        return await self._run(lambda db: _objects(
            db, WorldEvent, f"SELECT data_json FROM events ORDER BY {_EVENT_ORDER} LIMIT ?", (limit,),
        ))

    @staticmethod
    def _memory_events(events: list[WorldEvent]) -> list[WorldEvent]:
        """为记忆查询移除诊断 Trace，避免把后台调试数据带入角色上下文。"""
        for event in events:
            event.trace = {}
        return events

    async def query_character_visible_events(
        self, character_id: str, *, region_id: str | None = None, limit: int = 6,
        public_limit: int | None = None,
    ) -> list[WorldEvent]:
        """取最近亲历事件，再补同区公开事件并按 ID 去重。调用方可另限公开条数。"""
        if (
            type(limit) is not int or limit < 0
            or (public_limit is not None and (type(public_limit) is not int or public_limit < 0))
        ):
            raise DatabaseError(400, "INVALID_REQUEST", "记忆查询条数须为非负整数")

        public_budget = -1 if public_limit is None else public_limit

        def read(db: sqlite3.Connection) -> list[WorldEvent]:
            character = self._character(db, character_id)
            region = region_id
            if region is None:
                region = self._require_location(db, character.current_location_id).region_id
            rows = db.execute(
                f"""WITH firsthand AS (
                     SELECT e.* FROM event_participants p JOIN events e ON e.id=p.event_id
                     WHERE p.character_id=? ORDER BY {_EVENT_ORDER} LIMIT ?
                   ), public_events AS (
                     SELECT e.* FROM events e WHERE e.region_id=? AND e.is_public=1
                     AND NOT EXISTS (SELECT 1 FROM firsthand f WHERE f.id=e.id)
                     ORDER BY {_EVENT_ORDER} LIMIT ?
                   )
                   SELECT data_json FROM (
                     SELECT * FROM firsthand UNION ALL SELECT * FROM public_events
                   ) ORDER BY {_EVENT_ORDER}""",
                (character_id, limit, region, public_budget),
            )
            return self._memory_events([_decode_model(WorldEvent, row[0]) for row in rows])

        return await self._run(read)

    async def query_character_milestones(
        self, character_id: str, *, limit: int = 15, character_budget: int = 1500,
    ) -> list[WorldEvent]:
        """仅取角色亲历或公开的永久里程碑，按时间及摘要字数限制注入量。"""
        if any(type(n) is not int or n < 0 for n in (limit, character_budget)):
            raise DatabaseError(400, "INVALID_REQUEST", "记忆查询预算须为非负整数")

        def read(db: sqlite3.Connection) -> list[WorldEvent]:
            self._character(db, character_id)
            selected: list[WorldEvent] = []
            remaining = character_budget
            for row in db.execute(
                f"""SELECT e.data_json FROM events e WHERE e.is_milestone=1 AND (
                    e.is_public=1 OR EXISTS (
                        SELECT 1 FROM event_participants p WHERE p.event_id=e.id AND p.character_id=?
                    )
                ) ORDER BY {_EVENT_ORDER} LIMIT ?""",
                (character_id, limit),
            ):
                event = _decode_model(WorldEvent, row[0])
                remaining -= len(event.title) + len(event.summary)
                if remaining < 0:
                    break
                selected.append(event)
            return self._memory_events(selected)

        return await self._run(read)

    async def query_character_diaries(
        self, character_id: str, *, limit: int = 3, offset: int = 0,
    ) -> list[SecretDiary]:
        """L2 私密补充严格限定为本人；控制台同样按指定角色分别读取。"""
        if any(type(n) is not int or n < 0 for n in (limit, offset)):
            raise DatabaseError(400, "INVALID_REQUEST", "日记查询范围须为非负整数")

        def read(db: sqlite3.Connection) -> list[SecretDiary]:
            self._character(db, character_id)
            return _objects(
                db, SecretDiary, "SELECT data_json FROM secret_diaries WHERE character_id=? "
                "ORDER BY world_date DESC, created_at DESC, id DESC LIMIT ? OFFSET ?",
                (character_id, limit, offset),
            )

        return await self._run(read)

    async def query_public_events_for_day(self, world_date: str) -> list[WorldEvent]:
        """生成公开日结的事件输入，只选公开事件且完全不访问角色日记。"""
        _day(world_date)
        events = await self._run(lambda db: _objects(
            db, WorldEvent, f"SELECT data_json FROM events WHERE is_public=1 "
            f"AND substr(world_time_iso, 1, 10)=? ORDER BY {_EVENT_ORDER}", (world_date,),
        ))
        return self._memory_events(events)

    async def save_daily_summary(self, world_date: str, summary: str) -> None:
        """保存公开世界纪要文本；生成器使用 query_public_events_for_day 获取来源。"""
        _day(world_date)
        if not isinstance(summary, str):
            raise DatabaseError(400, "INVALID_REQUEST", "日结须为公开的文本纪要")

        def save(db: sqlite3.Connection, _: list[_Notice]) -> None:
            _upsert(db, "daily_summaries", ("world_date", "summary"), ("world_date",), (world_date, summary))

        await self._write(save)

    async def query_daily_summaries(self, *, through: str | None = None, days: int = 7) -> list[_Json]:
        """L2 公开日结只读取世界纪要表，依据游戏日期而非现实墙钟。"""
        if type(days) is not int or days < 1:
            raise DatabaseError(400, "INVALID_REQUEST", "日结查询天数须为正整数")
        explicit_day = _day(through) if through is not None else None

        def read(db: sqlite3.Connection) -> list[_Json]:
            end = explicit_day or _day(_world(db).world_time_iso[:10])
            start = date.fromordinal(max(1, end.toordinal() - days + 1))
            return [
                dict(row) for row in db.execute(
                    "SELECT world_date, summary FROM daily_summaries WHERE world_date BETWEEN ? AND ? "
                    "ORDER BY world_date DESC", (start.isoformat(), end.isoformat()),
                )
            ]

        return await self._run(read)

    @staticmethod
    def _journey_from_row(row: Mapping[str, Any]) -> Journey:
        data = dict(row)
        data["route"] = json.loads(data.pop("route_json"))
        total = data.pop("total_minutes")
        data.pop("created_at")
        journey = Journey.model_validate_json(_json(data))
        if (
            (journey.origin_id, journey.destination_id, journey.map_version)
            != (journey.route.origin_id, journey.route.destination_id, journey.route.map_version)
            or journey.route.total_minutes != total
            or (journey.status == JourneyStatus.COMPLETED) != (journey.arrived_at is not None)
        ):
            raise ValueError("行程与路线记录不一致")
        return journey

    async def record_journey(self, journey: Journey) -> Journey:
        """保存行程并保留首次落库时间。"""
        self.check_map_ready()
        return await self._write(lambda db, _: self._record_journey(db, journey))

    def _record_journey(self, db: sqlite3.Connection, journey: Journey) -> Journey:
        """供独立行程保存、玩家移动和角色结算共用。"""
        data = journey.model_dump(mode="json", exclude={"route"})
        data["route_json"] = journey.route.model_dump_json()
        data["total_minutes"] = journey.route.total_minutes
        data["created_at"] = self._stamp()
        try:
            journey = self._journey_from_row(data)
        except ValueError:
            raise DatabaseError(400, "INVALID_JOURNEY", "行程字段或路线无效") from None

        if journey.actor_id != PLAYER_ID:
            self._character(db, journey.actor_id)
        for key in {*journey.route.node_ids, journey.origin_id, journey.destination_id}:
            self._require_location(db, key)
        previous = db.execute(
            "SELECT created_at FROM journeys WHERE journey_id=?", (journey.journey_id,),
        ).fetchone()
        if previous is not None:
            data["created_at"] = previous[0]
        _upsert(db, "journeys", _JOURNEY_COLUMNS, ("journey_id",), tuple(data[key] for key in _JOURNEY_COLUMNS))
        return journey

    async def get_journey(self, journey_id: str) -> Journey | None:
        _required_id(journey_id)

        def read(db: sqlite3.Connection) -> Journey | None:
            row = db.execute("SELECT * FROM journeys WHERE journey_id=?", (journey_id,)).fetchone()
            return self._journey_from_row(row) if row is not None else None

        return await self._run(read)

    async def query_journeys(
        self, actor_id: str, *, status: JourneyStatus | None = None, limit: int = 50,
    ) -> list[Journey]:
        _required_id(actor_id)
        if type(limit) is not int or limit < 1 or (status is not None and status not in tuple(JourneyStatus)):
            raise DatabaseError(400, "INVALID_REQUEST", "行程筛选条件无效")
        predicate = " AND status=?" if status is not None else ""
        args = (actor_id, status, limit) if status is not None else (actor_id, limit)
        return await self._run(lambda db: [
            self._journey_from_row(row) for row in db.execute(
                f"SELECT * FROM journeys WHERE actor_id=?{predicate} ORDER BY departed_at DESC, journey_id DESC LIMIT ?",
                args,
            )
        ])

    async def save_compiler_draft(self, draft: Mapping[str, Any]) -> _Json:
        """保存待审草案的内部 DTO，目标可引用尚未存在的世界实体。"""
        fields = (
            "id", "draft_type", "source_type", "status", "target_id", "payload",
            "source_summary", "warnings", "created_at_iso", "updated_at_iso",
        )
        if draft.keys() != set(fields):
            raise DatabaseError(400, "INVALID_REQUEST", "待审草案字段不完整")
        values = tuple(draft[field] for field in fields)
        if (
            not all(isinstance(draft[field], str) for field in fields if field not in {"payload", "warnings"})
            or not isinstance(draft["payload"], dict)
            or not isinstance(draft["warnings"], list)
            or not all(isinstance(warning, str) for warning in draft["warnings"])
        ):
            raise DatabaseError(400, "INVALID_REQUEST", "待审草案字段格式无效")
        columns = tuple(f"{key}_json" if key in {"payload", "warnings"} else key for key in fields)

        def save(db: sqlite3.Connection, _: list[_Notice]) -> _Json:
            encoded = tuple(
                _json(value) if field in {"payload", "warnings"} else value
                for field, value in zip(fields, values)
            )
            _upsert(db, "compiler_drafts", columns, ("id",), encoded)
            return dict(draft)

        return await self._write(save)

    @staticmethod
    def _module_value(db: sqlite3.Connection, namespace: str, key: str) -> Any:
        """在已有事务或连接读操作中取出通用键值；键不存在时返回 None。"""
        row = db.execute(
            "SELECT value_json FROM module_kv WHERE namespace=? AND key=?", (namespace, key),
        ).fetchone()
        if row is None:
            return None
        try:
            return json.loads(row[0])
        except ValueError:
            raise DatabaseStorageError("模组持久数据格式无效") from None

    def _put_module_value(self, db: sqlite3.Connection, namespace: str, key: str, value: Any) -> None:
        """在现有事务内写入通用键值，独立于剧情快照。"""
        try:
            raw = _json(value)
        except (ValueError, TypeError, RecursionError):
            raise DatabaseError(400, "INVALID_REQUEST", "模组持久数据须为有效 JSON") from None
        _upsert(
            db, "module_kv", ("namespace", "key", "value_json", "updated_at"),
            ("namespace", "key"), (namespace, key, raw, self._stamp()),
        )

    async def get_module_value(self, namespace: str, key: str) -> Any:
        """读取模组自有命名空间中的持久值，例如闲置反哺前的已消费水位。"""
        return await self._run(lambda db: self._module_value(db, namespace, key))

    async def set_module_value(self, namespace: str, key: str, value: Any) -> None:
        """写入独立运行值；反哺结果与水位一起落盘时走复合入口。"""
        _required_id(namespace)
        _required_id(key)
        await self._write(lambda db, _: self._put_module_value(db, namespace, key, value))

    def _llm_usage(self, db: sqlite3.Connection, wall_date: str) -> LlmUsageToday:
        """投影固定自然日 DTO；日期由键推导，缺省日返回零计数。"""
        stored = self._module_value(db, "llm_router", f"llm_usage_today:{wall_date}")
        counts = stored if stored is not None else dict.fromkeys(_USAGE_FIELDS, 0)
        return LlmUsageToday(
            date=wall_date, call_count=counts["call_count"], prompt_tokens=counts["prompt_tokens"],
            completion_tokens=counts["completion_tokens"], total_tokens=counts["total_tokens"],
            by_purpose=counts.get("by_purpose", {}),
        )

    async def get_llm_usage_today(self, *, at: datetime | None = None) -> LlmUsageToday:
        """读取当前东八区自然日统计；注入时点可查指定现实自然日。"""
        wall_date = self._wall_time(at).date().isoformat()
        return await self._run(lambda db: self._llm_usage(db, wall_date))

    async def record_llm_usage(
        self, purpose: str, *, prompt_tokens: int | None = None, completion_tokens: int | None = None,
        total_tokens: int | None = None, at: datetime | None = None, dry_run: bool = False,
    ) -> LlmUsageToday:
        """每次实际 Provider 调用记一笔，含重试/切换；缺报计零，演练只读。"""
        _required_id(purpose)
        at = self._wall_time(at)
        wall_date = at.date().isoformat()
        if dry_run:
            return await self.get_llm_usage_today(at=at)
        tokens = (prompt_tokens, completion_tokens, total_tokens)
        if any(value is not None and (type(value) is not int or value < 0) for value in tokens):
            raise DatabaseError(400, "INVALID_REQUEST", "LLM 用量必须为非负整数或空值")
        counts = PurposeUsage(
            call_count=1, prompt_tokens=prompt_tokens or 0,
            completion_tokens=completion_tokens or 0, total_tokens=total_tokens or 0,
        )

        def add(db: sqlite3.Connection, _: list[_Notice]) -> LlmUsageToday:
            usage = self._llm_usage(db, wall_date)
            by_purpose = usage["by_purpose"]
            purpose_counts = by_purpose.setdefault(purpose, cast(PurposeUsage, dict.fromkeys(_USAGE_FIELDS, 0)))
            for key in _USAGE_FIELDS:
                usage[key] += counts[key]
                purpose_counts[key] += counts[key]
            self._put_module_value(
                db, "llm_router", f"llm_usage_today:{wall_date}",
                {key: value for key, value in usage.items() if key != "date"},
            )
            return usage

        return await self._write(add)

    async def record_proactive_log(
        self, character_id: str, *, kind: str = "text", status: str = "sent",
        event_id: str = "", reason: str = "", summary: str = "", trace_id: str = "",
        at: datetime | None = None, dry_run: bool = False,
    ) -> int | None:
        """记录图文发送结果；演练不写，统计只消费真实送达记录。"""
        if dry_run or status == "dry_run":
            return None
        _required_id(character_id)
        if kind not in {"text", "image"} or status not in {"sent", "skipped", "failed"}:
            raise DatabaseError(400, "INVALID_REQUEST", "主动联系记录类型或状态无效")
        when = self._wall_time(at)

        def save(db: sqlite3.Connection, _: list[_Notice]) -> int:
            cursor = db.execute(
                "INSERT INTO proactive_logs (character_id, event_id, kind, status, reason, summary, sent_at_iso, "
                "wall_date, trace_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (character_id, event_id, kind, status, reason, summary,
                 when.isoformat(timespec="microseconds"), when.date().isoformat(), trace_id),
            )
            return cast(int, cursor.lastrowid)

        return await self._write(save)

    async def query_proactive_logs(
        self, *, character_id: str | None = None, kind: str | None = None,
        status: str | None = None, wall_date: str | None = None,
        page: int = 1, page_size: int = 20,
    ) -> _Json:
        """按角色、现实日、类型及送达状态筛选，返回当前页和筛选后总数。"""
        if (
            type(page) is not int or page < 1 or type(page_size) is not int or not 1 <= page_size <= 100
            or kind not in (None, "text", "image")
            or status not in (None, "sent", "skipped", "failed", "dry_run")
        ):
            raise DatabaseError(400, "INVALID_REQUEST", "主动联系记录的筛选或分页参数无效")
        if character_id is not None:
            _required_id(character_id)
        if wall_date is not None:
            _day(wall_date)
        filters = {
            "character_id": character_id, "kind": kind, "status": status, "wall_date": wall_date,
        }
        active = {key: value for key, value in filters.items() if value is not None}
        predicate = " WHERE " + " AND ".join(f"{key}=?" for key in active) if active else ""
        args = tuple(active.values())

        def read(db: sqlite3.Connection) -> _Json:
            """历史日志可引用已回滚角色，不联接当前角色表。"""
            total = db.execute(f"SELECT count(*) FROM proactive_logs{predicate}", args).fetchone()[0]
            offset = (page - 1) * page_size
            rows = db.execute(
                f"SELECT * FROM proactive_logs{predicate} ORDER BY sent_at_iso DESC, id DESC LIMIT ? OFFSET ?",
                (*args, page_size, offset),
            ) if offset < total else ()
            items = [
                {**dict(row), "is_dry_run": bool(row["is_dry_run"]), "answered": bool(row["answered"])}
                for row in rows
            ]
            return {"items": items, "total": total}

        return await self._run(read)

    @staticmethod
    def _delivery_counts(db: sqlite3.Connection, day: str) -> dict[str, int]:
        """按现实日统计真实送达次数，分别计算文字与配图。"""
        counts = {"text": 0, "image": 0}
        counts.update(db.execute(
            "SELECT kind, count(*) FROM proactive_logs WHERE wall_date=? "
            "AND status='sent' AND is_dry_run=0 GROUP BY kind", (day,),
        ))
        return counts

    async def get_proactive_counts(self, *, wall_date: str | None = None) -> dict[str, int]:
        """返回真实送达的当日文字与配图用量。"""
        day = _day(wall_date) if wall_date is not None else self._wall_time().date()
        return await self._run(lambda db: self._delivery_counts(db, day.isoformat()))

    async def get_character_proactive_state(self, character_id: str) -> _Json:
        """返回角色最近文字送达时间及连续未回复数，供调用方计算冷却。"""
        def read(db: sqlite3.Connection) -> _Json:
            latest = None
            unanswered = 0
            for row in db.execute(
                "SELECT sent_at_iso, answered FROM proactive_logs "
                "WHERE character_id=? AND kind='text' AND status='sent' AND is_dry_run=0 "
                "ORDER BY sent_at_iso DESC, id DESC", (character_id,),
            ):
                if latest is None:
                    latest = row["sent_at_iso"]
                if row["answered"]:
                    break
                unanswered += 1
            return {"last_sent_at_iso": latest, "consecutive_unreplied": unanswered}

        return await self._run(read)

    async def mark_proactive_answered(self, character_id: str) -> int:
        """玩家回信时只清零该角色真实送达且未回复的记录。"""
        def mark(db: sqlite3.Connection, _: list[_Notice]) -> int:
            return db.execute(
                "UPDATE proactive_logs SET answered=1 WHERE character_id=? "
                "AND status='sent' AND is_dry_run=0 AND answered=0", (character_id,),
            ).rowcount

        return await self._write(mark)

    @staticmethod
    def _snapshot_summary(row: sqlite3.Row) -> SnapshotSummary:
        """精确投影六个公开字段，SQL 的 0/1 转成布尔值。"""
        return SnapshotSummary(
            id=row["id"], label=row["label"], is_auto=bool(row["is_auto"]),
            created_at_iso=row["created_at_iso"], world_time_iso=row["world_time_iso"],
            tick_count=row["tick_count"],
        )

    def _capture_snapshot(self, db: sqlite3.Connection) -> bytes:
        """在同一事务中采集地图标识和剧情表，并去掉事件调试 Trace。"""
        tables = {}
        try:
            for table, columns in _ROLLBACK_COLUMNS.items():
                rows = [dict(row) for row in db.execute(f"SELECT {', '.join(columns)} FROM {table}")]
                if "data_json" in columns:
                    for row in rows:
                        data = json.loads(row["data_json"])
                        if table == "events":
                            data.pop("trace", None)
                        row["data_json"] = data
                tables[table] = rows
            metadata = self._map_metadata(db)
            identity = {key: metadata[key] for key in ("map_format", "map_version", "catalog_digest")} if metadata else None
            return zlib.compress(_json({"map": identity, "tables": tables}).encode("utf-8"))
        except (ValueError, TypeError, RecursionError):
            raise DatabaseStorageError("无法将世界数据编码为快照") from None

    def _create_snapshot(self, db: sqlite3.Connection, label: str, is_auto: bool) -> SnapshotSummary:
        """在已有事务中写入压缩载荷并按现实写入时间滚动清理自动快照。"""
        stamp = self._stamp()
        world = _world(db)
        snapshot = SnapshotSummary(
            id=uuid4().hex, label=label, is_auto=is_auto, created_at_iso=stamp,
            world_time_iso=world.world_time_iso, tick_count=world.tick_count,
        )
        db.execute(
            f"INSERT INTO snapshots ({_SNAPSHOT_FIELDS}, payload_codec, payload_format_version, payload_blob) "
            "VALUES (?, ?, ?, ?, ?, ?, 'zlib', 2, ?)",
            (*snapshot.values(), self._capture_snapshot(db)),
        )
        if is_auto:
            # 相同墙钟时间以插入次序判断新旧；手动快照与保护备份不会被选中。
            db.execute(
                "DELETE FROM snapshots WHERE id IN (SELECT id FROM snapshots WHERE is_auto=1 "
                "ORDER BY created_at_iso DESC, rowid DESC LIMIT -1 OFFSET 14)",
            )
        return snapshot

    async def create_snapshot(self, label: str, *, is_auto: bool = False) -> SnapshotSummary:
        """创建快照；手动标签必填，自动快照在同次提交中执行轮转。"""
        if not isinstance(label, str) or not label.strip() or type(is_auto) is not bool:
            raise DatabaseError(400, "INVALID_REQUEST", "快照标签须为非空字符串")
        return await self._write(lambda db, _: self._create_snapshot(db, label, is_auto))

    async def list_snapshots(self) -> list[SnapshotSummary]:
        """按现实创建时间及 ID 降序读取快照列表，不载入压缩数据。"""
        return await self._run(lambda db: [
            self._snapshot_summary(row) for row in db.execute(
                f"SELECT {_SNAPSHOT_FIELDS} FROM snapshots ORDER BY created_at_iso DESC, id DESC",
            )
        ])

    async def delete_snapshot(self, snapshot_id: str) -> dict[str, str]:
        """只允许删除手动快照或保护性快照，校验和删除在同一事务。"""
        _required_id(snapshot_id)

        def delete(db: sqlite3.Connection, _: list[_Notice]) -> dict[str, str]:
            row = db.execute("SELECT is_auto FROM snapshots WHERE id=?", (snapshot_id,)).fetchone()
            if row is None:
                raise DatabaseError(404, "SNAPSHOT_NOT_FOUND", "未找到指定快照")
            if row["is_auto"]:
                raise DatabaseError(400, "AUTO_SNAPSHOT_PROTECTED", "自动快照由系统保留，不能手动删除")
            db.execute("DELETE FROM snapshots WHERE id=?", (snapshot_id,))
            return {"deleted_id": snapshot_id}

        return await self._write(delete)

    def _load_snapshot(
        self, db: sqlite3.Connection, snapshot_id: str,
    ) -> tuple[dict[str, list[_Json]], _Json | None]:
        """先验证编码版本、压缩流和表结构，再允许进入恢复调度。"""
        row = db.execute(
            "SELECT payload_codec, payload_format_version, payload_blob FROM snapshots WHERE id=?",
            (snapshot_id,),
        ).fetchone()
        if row is None:
            raise DatabaseError(404, "SNAPSHOT_NOT_FOUND", "未找到指定快照")
        if (row["payload_codec"], row["payload_format_version"]) != ("zlib", 2):
            raise DatabaseError(400, "INVALID_REQUEST", "该快照使用了不支持的存档格式")
        try:
            decoder = zlib.decompressobj()
            raw = decoder.decompress(row["payload_blob"])
            if not decoder.eof or decoder.unused_data:
                raise ValueError
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict) or payload.keys() != {"map", "tables"}:
                raise ValueError
            self._validate_snapshot_map(db, payload["map"])
            tables = payload["tables"]
            if not isinstance(tables, dict) or tables.keys() != _ROLLBACK_COLUMNS.keys():
                raise ValueError
            for key, columns in _ROLLBACK_COLUMNS.items():
                if not isinstance(tables[key], list):
                    raise ValueError
                for item in tables[key]:
                    if not isinstance(item, dict) or item.keys() != set(columns):
                        raise ValueError
                    if "data_json" in columns:
                        # 确认 JSON 模型及核心索引列一致；恢复使用模型补齐可选旧字段。
                        data = _MODEL_TABLES[key].model_validate(item["data_json"]).model_dump(mode="json")
                        if key == "events":
                            data["trace"] = {}
                        for col in columns:
                            if col != "data_json" and not (key == "world_state" and col == "id"):
                                if item[col] != data[col]:
                                    raise ValueError
                        item["data_json"] = data
                    elif key == "journeys":
                        self._journey_from_row(item)
            if len(tables["world_state"]) != 1 or tables["world_state"][0]["id"] != 1:
                raise ValueError
            expected = {
                (event["id"], char) for event in tables["events"]
                for char in event["data_json"]["participants"]
            }
            participants = {(item["event_id"], item["character_id"]) for item in tables["event_participants"]}
            if participants != expected:
                raise ValueError
            if payload["map"] is not None:
                self._validate_snapshot_locations(tables)
        except DatabaseError:
            raise
        except (ValueError, TypeError, KeyError, RecursionError, zlib.error):
            raise DatabaseError(400, "INVALID_REQUEST", "快照数据损坏或不完整，无法读档") from None
        return tables, payload["map"]

    def _validate_snapshot_map(self, db: sqlite3.Connection, identity: _Json | None) -> None:
        current = self._map_metadata(db)
        if current is None and identity is None:
            return
        if (
            current is None or not isinstance(identity, dict)
            or identity.get("map_format") != MAP_FORMAT
            or not isinstance(identity.get("map_version"), str) or not identity["map_version"]
            or identity.get("catalog_digest") != current["catalog_digest"]
        ):
            raise DatabaseError(400, "SNAPSHOT_MAP_INCOMPATIBLE", "快照地图与当前地图不兼容，无法读档")

    @staticmethod
    def _validate_snapshot_locations(tables: dict[str, list[_Json]]) -> None:
        regions = {region["id"] for region in tables["regions"]}
        locations = {location["id"] for location in tables["locations"]}
        positions = [tables["world_state"][0]["data_json"]["player_location_id"]]
        positions.extend(row["current_location_id"] for row in tables["characters"])
        if (
            regions & _LEGACY_REGIONS or any(_LEGACY_LOCATIONS.fullmatch(key) for key in locations)
            or not locations.issuperset(positions)
            or any(row["region_id"] not in regions or not locations.issuperset(row["data_json"]["neighbors"])
                   for row in tables["locations"])
        ):
            raise ValueError

    @staticmethod
    def _restore_world_ext(current: _Json, saved: _Json) -> _Json:
        """仅用快照替换命名空间的 story，保留 runtime 和未分类旧键。"""
        ext = dict(current)
        for name in current.keys() | saved.keys():
            old = current.get(name)
            snapshot = saved.get(name)
            if name in current and not isinstance(old, dict):
                # 旧版非字典命名空间属于未分类数据，优先保留原值和原形状。
                continue
            merged = dict(old or {})
            had_story = "story" in merged
            merged.pop("story", None)
            if isinstance(snapshot, dict) and "story" in snapshot:
                merged["story"] = snapshot["story"]
            if merged or (name in current and not had_story):
                ext[name] = merged
            else:
                ext.pop(name, None)
        return ext

    def _merge_snapshot_state(self, db: sqlite3.Connection, tables: dict[str, list[_Json]]) -> None:
        """在恢复事务读取最新运行设置和素材、绑定引用，合并进目标剧情。"""
        current = _world(db)
        target = tables["world_state"][0]["data_json"]
        world = current.model_dump(mode="json")
        world.update({key: target[key] for key in _STORY_WORLD_FIELDS})
        world["ext"] = self._restore_world_ext(current.ext, target["ext"])
        tables["world_state"][0].update(
            data_json=world, low_power_enabled=current.low_power_enabled,
            low_power_idle_hours=current.low_power_idle_hours,
            low_power_multiplier=current.low_power_multiplier,
            last_player_activity_at_iso=current.last_player_activity_at_iso,
        )

        assets = {
            region.id: region.background_image_url for region in _objects(
                db, RegionPack, "SELECT data_json FROM regions",
            ) if region.background_image_url.startswith(ASSET_URL_PREFIX)
        }
        for item in tables["regions"]:
            if item["id"] in assets:
                item["data_json"]["background_image_url"] = assets[item["id"]]

        current_characters = {
            character.id: character
            for character in _objects(db, CharacterProfile, "SELECT data_json FROM characters")
        }
        enabled: set[tuple[str, str]] = set()
        for item in tables["characters"]:
            profile = item["data_json"]
            old = current_characters.get(item["id"])
            if old is not None:
                profile["channel_bindings"] = [binding.model_dump(mode="json") for binding in old.channel_bindings]
                if old.visual.avatar_url.startswith(ASSET_URL_PREFIX):
                    profile["visual"]["avatar_url"] = old.visual.avatar_url
            # 复活的旧角色和仍存在角色的当前绑定可能互撞。拒绝恢复并保留
            # 保护备份，不静默删绑定或把一个会话指派给另一个角色。
            seen: set[tuple[str, str]] = set()
            for binding in profile["channel_bindings"]:
                key = (binding["channel_type"], binding["bound_session_umo"])
                if not key[1]:
                    continue
                if key in seen or (binding["enabled"] and key in enabled):
                    raise DatabaseError(409, "SESSION_BINDING_CONFLICT", "恢复后角色通道绑定会发生冲突")
                seen.add(key)
                if binding["enabled"]:
                    enabled.add(key)

    def _repair_player_home(self, db: sqlite3.Connection) -> list[str]:
        """恢复后只修复玩家档案中的悬空家园；安全屋优先且按 ID 稳定排序。"""
        player = self._player(db)
        if player is None or _exists(db, "locations", player.home_location_id):
            return []
        anchor = db.execute(
            "SELECT id FROM locations WHERE node_type IN ('safehouse', 'hub') "
            "ORDER BY CASE node_type WHEN 'safehouse' THEN 0 ELSE 1 END, id LIMIT 1",
        ).fetchone()
        if anchor is None:
            raise DatabaseError(400, "INVALID_REQUEST", "快照中没有可用的家园安全屋或枢纽，读档已取消")
        player.home_location_id = anchor["id"]
        _put_model(db, "player_profile", player)
        return ["玩家原家园在快照中不存在，已改用当前世界的安全地点。"]

    def _rollback(
        self, db: sqlite3.Connection, snapshot_id: str, tables: dict[str, list[_Json]], identity: _Json | None,
    ) -> SnapshotRestoreResult:
        """先独立提交保护性备份，再开启恢复事务；恢复失败仍保有备份。"""
        with _transaction(db):
            # 从目标验证到取得调度锁期间，别的请求可能已经删除或轮转目标。
            if not _exists(db, "snapshots", snapshot_id):
                raise DatabaseError(404, "SNAPSHOT_NOT_FOUND", "未找到指定快照")
            self._validate_snapshot_map(db, identity)
            backup = self._create_snapshot(db, "读档前安全备份", False)
        with _transaction(db):
            self._validate_snapshot_map(db, identity)
            self._merge_snapshot_state(db, tables)
            # 保留五张明确列出的业务表和独立迁移账本，删写只触及剧情表。
            for table in reversed(_ROLLBACK_COLUMNS):
                db.execute(f"DELETE FROM {table}")
            for table, columns in _ROLLBACK_COLUMNS.items():
                db.executemany(
                    f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                    (
                        tuple(_json(row[column]) if column == "data_json" else row[column] for column in columns)
                        for row in tables[table]
                    ),
                )
            warnings = self._repair_player_home(db)
        result = SnapshotRestoreResult(restored_id=snapshot_id, backup_id=backup["id"])
        if warnings:
            result["warnings"] = warnings
        return result

    async def rollback_snapshot(self, snapshot_id: str) -> SnapshotRestoreResult:
        """目标缺失或调度忙时无副作用；取得互斥后先备份、再精准恢复。"""
        _required_id(snapshot_id)
        # 记住请求到达时已占用的调度，避免等连接读完时原推演刚结束，
        # 把本应拒绝的恢复变成排队执行。缺失目标始终优先返回 404。
        busy_at_request = self.tick_running
        tables, identity = await self._run(lambda db: self._load_snapshot(db, snapshot_id))
        if busy_at_request:
            raise DatabaseError(409, "TICK_IN_PROGRESS", "世界正在推演中，请稍候片刻再操作")
        async with self.scheduling():
            return await self._run(lambda db: self._rollback(db, snapshot_id, tables, identity))
