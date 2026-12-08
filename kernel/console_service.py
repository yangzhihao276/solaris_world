"""控制台主干、诊断和卡带的框架无关服务。

数据库负责正式内容、设置和快照的事务与调度互斥。控制台负责请求校验、
权限判定、运行时聚合和公开 DTO 投影。M7 负责从 AstrBot 读取请求、
注册 URL，并把本服务的 (状态码, 数据或错误) 包装成统一 HTTP 信封。
"""

from __future__ import annotations

import asyncio
import base64
import inspect
import json
import math
import re
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from time import perf_counter
from typing import AbstractSet, Literal, NotRequired, Protocol, TypedDict, cast
from uuid import uuid4

from pydantic import BaseModel

from .assets import AssetError, AssetStore
from .contracts import ChannelCheckResult, JsonObject, RouteSpec
from .database import DatabaseError, WorldDatabase
from .logger import (
    API_KEY_CONFIGURED,
    REDACTED,
    InvalidLogRequest,
    StructuredLogger,
    mask_channel_api_key,
    sanitize_value,
)
from .map import MapLoadStatus
from .map_web import MapImageError, MapImages
from .models import (
    ChannelBinding,
    CharacterProfile,
    LocationNode,
    PlayerProfile,
    PlayerTodo,
    RegionPack,
    RelationEdge,
    StoryArc,
    VisualProfile,
    WorldState,
)
from .registry import Registry

_WALL_TZ = timezone(timedelta(hours=8))
_ABSENT = object()
_CLOCK_FIELDS = frozenset({
    "clock_mode", "speed_multiplier", "tick_interval_minutes",
    "low_power_enabled", "low_power_idle_hours", "low_power_multiplier",
})
_WORLD_FIELDS = _CLOCK_FIELDS | {
    "debug_mode", "log_level", "dry_run_mode", "quiet_hours_start", "quiet_hours_end",
    "max_proactive_per_day", "max_images_per_day", "proactive_cooldown_minutes",
    "max_unanswered_proactive", "chat_idle_summary_minutes", "llm_timeout_seconds", "model_routes",
}
_WORLD_VIEW_FIELDS = _WORLD_FIELDS | {
    "schema_version", "world_time_iso", "tick_count", "prologue_completed", "global_weather",
    "player_location_id", "enabled_modules", "module_settings", "ext",
}
_PRESENT_FIELDS = {
    "id", "name", "title", "active_tier", "current_location_id", "mood",
    "resonance_stability", "current_activity",
}
_TIME_PATTERN = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
# 外部探测的摘要可能引用宿主文件，识别 POSIX、盘符、UNC 与文件 URI。
_PROBE_PATH = re.compile(
    r"""(?i)(["'])(?:[A-Z]:[\\/]|/|\\\\|file://)[^"'\r\n]+\1"""
    r"""|(?<![A-Za-z0-9_./\\:+-])(?:[A-Z]:[\\/]|\\\\|/(?=[^\s/])|file://)"""
    r"""[^\s"'<>|,;)\]}，。；、！？）】]+"""
)
_DEBUG_MESSAGE = "请先在设置中心开启「开发者调试模式」后再执行此操作"
_INVALID_MESSAGE = {
    "INVALID_REQUEST": "请求字段、类型或取值无效",
    "INVALID_CLOCK_CONFIG": "时钟或低功耗巡航参数无效",
    "INVALID_SETTINGS": "设置字段、类型或取值无效",
    "INVALID_ASSET": "上传素材的请求字段无效",
    "INVALID_ASSET_NAME": "素材名称无效",
    "INVALID_CHANNEL_BINDING": "通道绑定字段无效",
}
_INTERNAL_MESSAGE = "服务内部异常，请查看调试日志"

Response = tuple[int, JsonObject]
_Action = Callable[[JsonObject], Awaitable[JsonObject]]


class ProviderView(TypedDict):
    """宿主向控制台提供的公开模型选项。"""

    id: str
    label: str
    driver_type: str


class SessionView(TypedDict):
    """宿主枚举可选会话，绑定占用由控制台从正式角色数据计算。"""

    session_umo: str
    channel_type: str
    label: str


class TokenUsage(TypedDict):
    """探测上游实际返回的 Token 用量。"""

    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class LlmProbeResult(TypedDict):
    """M2 模型路由器向控制台提供的探测结果。"""

    ok: bool
    provider_id: str
    latency_ms: int
    sample_preview: str
    detail_zh: str
    usage: NotRequired[TokenUsage]


class LlmProbe(Protocol):
    """仅依赖用途测速能力，M1 可以使用离线替身装配。"""

    async def test_purpose(self, purpose: str) -> LlmProbeResult:
        """通过当前路由探测已注册用途并返回诊断结果。"""
        ...


def _wall_now() -> datetime:
    """默认读取真实墙钟，所有显示统一用东八区。"""
    return datetime.now(_WALL_TZ)


def _invalid(code: str = "INVALID_REQUEST") -> DatabaseError:
    """将服务层字段拒绝交给统一业务错误边界。"""
    return DatabaseError(400, code, _INVALID_MESSAGE[code])


def _object(
    value: object, allowed: AbstractSet[str], code: str = "INVALID_REQUEST",
) -> JsonObject:
    """验证 DTO 为对象且键集合法，动态字典在所属接口单独校验。"""
    if not isinstance(value, dict) or value.keys() - allowed:
        raise _invalid(code)
    return value


def _required_text(data: JsonObject, key: str, code: str = "INVALID_REQUEST") -> str:
    """要求必填且非空的标识或文本，保留有效原值供存储层使用。"""
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _invalid(code)
    return value


def _view(model: BaseModel, model_type: type[BaseModel], **nested: object) -> JsonObject:
    """投影指定模型声明的字段，保留 ext 并排除存储模型的未知顶层键。"""
    return {
        **model.model_dump(mode="json", include=set(model_type.model_fields) - nested.keys()),
        **nested,
    }


def _browser_bot_uid(uid: int | None) -> int | str | None:
    """保留浏览器 JSON 数字无法精确表示的角色 Bot UID。"""
    return str(uid) if type(uid) is int and abs(uid) > 2**53 - 1 else uid


def _character_view(character: CharacterProfile) -> JsonObject:
    """单独投影角色及绑定，先区分空密钥和已配置密钥，再做全局脱敏。"""
    return _view(
        character, CharacterProfile,
        visual=_view(character.visual, VisualProfile),
        channel_bindings=[
            _view(binding, ChannelBinding, bot_uid=_browser_bot_uid(binding.bot_uid), api_key=mask_channel_api_key(binding.api_key))
            for binding in character.channel_bindings
        ],
    )


def _world_view(state: WorldState) -> JsonObject:
    """只公开 HTTP 声明字段，内部活动时间供派生巡航使用。"""
    data = state.model_dump(mode="json", include=_WORLD_VIEW_FIELDS)
    if state.clock_mode == "accelerated":
        data["clock_mode"] = "scaled"
    return data


def _player_view(state: WorldState, player: PlayerProfile | None) -> JsonObject:
    """内容包导入前用当前地点投影临时玩家档案，读取不会写入占位数据。"""
    return _view(player or PlayerProfile(name="", home_location_id=state.player_location_id), PlayerProfile)


def _clock_patch(data: JsonObject) -> JsonObject:
    """转换 HTTP 枚举。数值范围和最终模式组合由数据库在事务中验证。"""
    patch = dict(data)
    if "clock_mode" in patch:
        mode = patch["clock_mode"]
        if mode not in ("realtime", "scaled", "paused"):
            raise _invalid("INVALID_CLOCK_CONFIG")
        if mode == "scaled":
            patch["clock_mode"] = "accelerated"
        elif mode == "realtime":
            patch.setdefault("speed_multiplier", 1.0)
    return patch


def _restore_masks(value: object, previous: object) -> object:
    """按字典键或可确定的数组项保留原秘密值，禁止按旧下标猜测。"""
    if isinstance(value, dict):
        old = previous if isinstance(previous, dict) else {}
        result = {}
        for key, item in value.items():
            prior = old.get(key)
            if item in (REDACTED, API_KEY_CONFIGURED) and sanitize_value({key: "x"}) == {key: REDACTED}:
                if not isinstance(prior, str) or not prior or prior in (REDACTED, API_KEY_CONFIGURED):
                    raise _invalid("INVALID_SETTINGS")
                item = prior
            else:
                item = _restore_masks(item, prior)
            result[key] = item
        return result
    if isinstance(value, list):
        if not isinstance(previous, list):
            return [_restore_masks(item, None) for item in value]

        # 整表原样回传时保留原顺序和每项原值，匿名项也能安全还原。
        if sanitize_value(previous) == value:
            return deepcopy(previous)

        # 变更后的数组不再用下标关联，先比较完整的脱敏投影。
        projected = [(old, sanitize_value(old)) for old in previous]
        restored = []
        for item in value:
            matches = [old for old, masked in projected if masked == item]
            if matches:
                if all(old == matches[0] for old in matches[1:]):
                    restored.append(deepcopy(matches[0]))
                else:
                    # 多个不同原值共享同一投影，拒绝还原无法归属的掩码。
                    restored.append(_restore_masks(item, None))
                continue

            prior = None
            item_id = item.get("id") if isinstance(item, dict) else None
            if isinstance(item_id, str) and item_id:
                # 非敏感字段可能已修改，只有唯一的同 ID 旧对象可提供原值。
                id_matches = [old for old in previous if isinstance(old, dict) and old.get("id") == item_id]
                if len(id_matches) == 1:
                    prior = id_matches[0]
            restored.append(_restore_masks(item, prior))
        return restored
    return value


def _setting_value_valid(value: object, field: JsonObject) -> bool:
    """校验 Registry 控件的 JSON 类型、可空默认值、范围及枚举选项。"""
    if value is None:
        return field["default"] is None
    kind = field["field_type"]
    if kind == "bool":
        return type(value) is bool
    if kind in ("int", "float"):
        if type(value) not in ((int,) if kind == "int" else (int, float)):
            return False
        number = cast(int | float, value)
        return (
            (type(number) is int or math.isfinite(number))
            and (field["min_val"] is None or number >= field["min_val"])
            and (field["max_val"] is None or number <= field["max_val"])
        )
    if not isinstance(value, str):
        return False
    if kind == "time":
        return _TIME_PATTERN.fullmatch(value) is not None
    if kind == "select":
        return any(value == option["value"] for option in field["options"])
    return kind in ("string", "text")


def _probe_text(value: str, secret: str = "") -> str:
    """探测文本除通用脱敏外，再遮盖绝对路径和适配器使用的实际密钥。"""
    if secret:
        value = value.replace(secret, REDACTED)
    return _PROBE_PATH.sub(REDACTED, cast(str, sanitize_value(value)))


class ConsoleService:
    """组装 M1 服务及可选宿主能力，集中执行门禁和错误映射。"""

    def __init__(
        self,
        db: WorldDatabase,
        registry: Registry,
        logger: StructuredLogger,
        assets: AssetStore,
        *,
        list_providers: Callable[[], Sequence[ProviderView] | Awaitable[Sequence[ProviderView]]] | None = None,
        list_sessions: Callable[[], Sequence[SessionView] | Awaitable[Sequence[SessionView]]] | None = None,
        llm_router: LlmProbe | None = None,
        now: Callable[[], datetime] = _wall_now,
        plugin_version: str = "2.0.0",
        supported_versions: Sequence[str] | None = None,
        map_images: MapImages | None = None,
    ) -> None:
        """注入业务依赖和现实墙钟。服务不获取或持有宿主网络连接。"""
        self.db = db
        self.registry = registry
        self.logger = logger
        self.assets = assets
        self._map_images = map_images
        self._map_image_inventory: JsonObject | None = None
        self._list_providers = list_providers
        self._list_sessions = list_sessions
        self._llm_router = llm_router
        self._now = now
        self._plugin_version = plugin_version
        self._supported_versions = tuple(supported_versions) if supported_versions is not None else None
        self._started_at = self.wall_time()
        # 让依赖旧值的掩码解析、数据库提交和同步启停按请求顺序完成。
        self._settings_lock = asyncio.Lock()
        self._routes = {(route.method, route.path): route for route in self._build_routes()}

    def wall_time(self) -> datetime:
        """返回东八区墙钟，薄壳可用于 HTTP 信封时间。"""
        now = self._now()
        if now.utcoffset() is None:
            raise ValueError("控制台的现实墙钟必须带时区")
        return now.astimezone(_WALL_TZ)

    def web_routes(self) -> tuple[RouteSpec, ...]:
        """交给 M7 的短路径路由，处理器可直接调用且总是执行统一门禁。"""
        return tuple(self._routes.values())

    def _build_routes(self) -> tuple[RouteSpec, ...]:
        """登记控制台基础业务及只读地图接口。"""
        return (
            self._route("GET", "manifest", self._manifest, "查询能力清单"),
            self._route("GET", "bootstrap", self._bootstrap, "读取控制台首屏"),
            self._route("GET", "status", self._status, "查询世界运行状态"),
            self._route("POST", "clock", self._save_clock, "更新时钟和巡航设置"),
            self._route("POST", "player/move", self._move_player, "移动玩家"),
            self._route("GET", "map/catalog", self._map_catalog, "读取地图目录"),
            self._route("GET", "map/image", self._map_image, "通过控制台 Bridge 读取地图图片"),
            self._route("GET", "map/route", self._preview_route, "预览地图路线"),
            self._route("POST", "settings/save", self._save_settings, "热保存运行设置"),
            self._route("GET", "snapshots", self._list_snapshots, "列出世界快照"),
            self._route("POST", "snapshots/create", self._create_snapshot, "创建手动快照"),
            self._route("POST", "snapshots/restore", self._restore_snapshot, "恢复世界快照"),
            self._route("POST", "snapshots/delete", self._delete_snapshot, "删除手动快照"),
            self._route("POST", "assets/upload", self._upload_asset, "上传本地素材"),
            self._route("GET", "assets/get", self._read_asset, "读取本地素材"),
            self._route("POST", "debug/channel/test", self._probe_channel, "探测角色通道"),
            self._route("POST", "debug/llm/test", self._probe_llm, "探测模型用途"),
            self._route("GET", "debug/logs", self._query_logs, "查询脱敏日志"),
            self._route("GET", "debug/logs/export", self._export_logs, "导出脱敏排障包"),
            self._route("POST", "debug/logs/clear", self._clear_logs, "清空或归档日志"),
            self._route("GET", "clock", self._read_clock, "读取时钟和巡航设置"),
            self._route("GET", "settings", self._read_settings, "读取脱敏设置"),
        )

    def _route(
        self, method: Literal["GET", "POST"], path: str, action: _Action, description: str,
    ) -> RouteSpec:
        """把主干业务方法包装成 RouteSpec 的统一 (query, body) 处理器。"""
        short_path = f"console/{path}"
        require_debug = path.startswith("debug/")

        async def handler(query: JsonObject, body: JsonObject) -> Response:
            """调试门禁先于输入解析和实际处理，拒绝请求不碰外部副作用。"""
            async def execute() -> Response:
                if require_debug:
                    self._check_debug((await self.db.get_world_state()).debug_mode)
                self._check_input_source(method, query, body)
                return 200, await action(query if method == "GET" else body)

            return await self._boundary(short_path, execute)

        return RouteSpec(
            method=method, path=short_path, handler=handler, description=description,
            require_debug=require_debug,
        )

    async def dispatch(
        self, method: str, path: str, query: object = _ABSENT, body: object = _ABSENT,
    ) -> Response:
        """按短路径调用主干 RouteSpec，省略的参数用空对象，显式 null 交由门禁校验。"""
        route = self._routes.get((method, path))
        if route is None:
            return 404, {"code": "ROUTE_NOT_FOUND", "message": "未找到指定接口"}
        return await route.handler(
            {} if query is _ABSENT else cast(JsonObject, query),
            {} if body is _ABSENT else cast(JsonObject, body),
        )

    @staticmethod
    def _check_input_source(method: str, query: object, body: object) -> None:
        """只允许 GET 使用 Query、POST 使用 JSON 对象，空对象表示未传参。"""
        if not isinstance(query, dict) or not isinstance(body, dict):
            raise _invalid()
        if (method == "GET" and body) or (method == "POST" and query):
            raise _invalid()

    @staticmethod
    def _check_debug(enabled: bool) -> None:
        """统一抛出调试关闭的业务拒绝。"""
        if not enabled:
            raise DatabaseError(403, "DEBUG_MODE_REQUIRED", _DEBUG_MESSAGE)

    async def _boundary(self, path: str, execute: Callable[[], Awaitable[Response]]) -> Response:
        """保留业务状态码，未知异常只记录可关联的安全元数据。"""
        try:
            status, data = await execute()
            return status, cast(JsonObject, sanitize_value(data))
        except (DatabaseError, AssetError) as error:
            data = error.to_error_dict()
            if error.code == "DEBUG_MODE_REQUIRED":
                data["message"] = _DEBUG_MESSAGE
            return error.status_code, cast(JsonObject, sanitize_value(data))
        except InvalidLogRequest:
            return 400, {"code": "INVALID_REQUEST", "message": "日志查询或清空参数无效"}
        except Exception as error:
            # 原始异常可能携带任意地址或密钥。通过路由、类型和 Trace 定位，
            # 不将异常文本、堆栈、请求或外部响应传入日志。
            with suppress(Exception):
                self.logger.log(
                    "ERROR", "console_service", "route.failed", _INTERNAL_MESSAGE,
                    trace_id=uuid4().hex,
                    detail=cast(JsonObject, sanitize_value({
                        "route": path, "exception_type": type(error).__name__,
                    })),
                )
            return 500, {"code": "INTERNAL_ERROR", "message": _INTERNAL_MESSAGE}

    @staticmethod
    def _module_requires_debug(namespace: str, route: RouteSpec, body: JsonObject) -> bool:
        """显式声明的调试路由优先；导演混合接口只拦截特定调试操作。"""
        if route.require_debug:
            return True
        if namespace != "director" or route.method != "POST":
            return False
        if route.path == "tick":
            return body.get("dry_run") is True or body.get("force_proactive") is True
        if route.path == "prologue":
            return body.get("action") == "reset"
        # 地图抽屉的空投属于日常游玩，排队和立即推演均可在纯净模式下操作。
        return False

    async def dispatch_module_route(
        self, route_namespace: str, route: RouteSpec,
        query: object = _ABSENT, body: object = _ABSENT,
    ) -> Response:
        """供 M7 调用已挂载的卡带 RouteSpec，在调用处理器前复核注册和门禁。"""
        request_query = {} if query is _ABSENT else cast(JsonObject, query)
        request_body = {} if body is _ABSENT else cast(JsonObject, body)

        async def execute() -> Response:
            """停用卡带不读取调试状态，也不调用卡带处理器。"""
            module = self.registry.get_module_by_namespace(route_namespace)
            if module is None:
                raise DatabaseError(404, "ROUTE_NOT_FOUND", "未找到指定卡带接口")
            if not self.registry.is_module_enabled(module.id):
                raise DatabaseError(409, "MODULE_DISABLED", "该卡带已停用，请先在设置中心启用")
            guard_body = request_body if isinstance(request_body, dict) else {}
            if self._module_requires_debug(route_namespace, route, guard_body):
                self._check_debug((await self.db.get_world_state()).debug_mode)
            self._check_input_source(route.method, request_query, request_body)

            params = request_body
            is_character_save = (route_namespace, route.method, route.path) == (
                "world_packs", "POST", "character/save",
            )
            if is_character_save and isinstance(params.get("channel_bindings"), list):
                # 数据库在同一角色事务中按绑定身份还原掩码，并检查主绑定与会话冲突。
                params = {
                    **params,
                    "channel_bindings": [
                        {**item, "api_key": API_KEY_CONFIGURED}
                        if isinstance(item, dict) and item.get("api_key") == REDACTED else item
                        for item in params["channel_bindings"]
                    ],
                }
            status, data = await route.handler(request_query, params)
            if status == 200 and isinstance(data.get("character"), dict):
                # 卡带投影仍由卡带负责，此处统一强制角色凭据显示口径。
                character = data["character"]
                bindings = character.get("channel_bindings")
                if isinstance(bindings, list):
                    if is_character_save:
                        bindings = [
                            {**item, "bot_uid": _browser_bot_uid(item["bot_uid"])}
                            if isinstance(item, dict) and "bot_uid" in item else item
                            for item in bindings
                        ]
                    data = {**data, "character": {**character, "channel_bindings": [
                        {**item, "api_key": mask_channel_api_key(item.get("api_key", ""))}
                        if isinstance(item, dict) else item
                        for item in bindings
                    ]}}
            return status, data

        return await self._boundary(f"console/mod/{route_namespace}/{route.path}", execute)

    async def _providers(self) -> list[ProviderView]:
        """只取宿主枚举声明的三个公开字段，供首屏和模型用途校验共用。"""
        listings = self._list_providers() if self._list_providers else ()
        if inspect.isawaitable(listings):
            listings = await listings
        return [
            {"id": item["id"], "label": item["label"], "driver_type": item["driver_type"]}
            for item in listings
        ]

    async def _sessions(self, characters: list[CharacterProfile]) -> list[JsonObject]:
        """按启用绑定的 (通道类型, 会话标识) 查询占用，停用不占用。"""
        listings = self._list_sessions() if self._list_sessions else ()
        if inspect.isawaitable(listings):
            listings = await listings
        owners = {
            (binding.channel_type, binding.bound_session_umo): character.id
            for character in characters
            for binding in character.channel_bindings
            if binding.enabled and binding.bound_session_umo
        }
        return [{
            "session_umo": item["session_umo"],
            "channel_type": item["channel_type"],
            "label": item["label"],
            "bound_character_id": owners.get((item["channel_type"], item["session_umo"])),
        } for item in listings]

    def _cruise(self, state: WorldState) -> tuple[bool, int]:
        """以现实闲置时长派生巡航状态和心跳间隔，世界暂停也可报告。"""
        since = (
            datetime.fromisoformat(state.last_player_activity_at_iso)
            if state.last_player_activity_at_iso else self._started_at
        )
        idle_seconds = (self.wall_time() - since).total_seconds()
        cruising = state.low_power_enabled and idle_seconds >= state.low_power_idle_hours * 3600
        interval = state.tick_interval_minutes
        return cruising, min(1440, math.ceil(interval * state.low_power_multiplier)) if cruising else interval

    async def _manifest(self, query: JsonObject) -> JsonObject:
        """返回 Registry 已登记能力的七键投影。"""
        _object(query, set())
        return self.registry.manifest()

    def _map_status_view(self) -> JsonObject:
        catalog = self.db.map_catalog
        status = self.db.map_status or MapLoadStatus(
            ready=False, requested_version="", error_message="地图目录未装配",
        )
        supported = catalog.supported_versions if catalog is not None else self._supported_versions or ()
        return {"map_status": status.model_dump(mode="json"), "supported_versions": list(supported)}

    async def _map_catalog(self, query: JsonObject) -> JsonObject:
        _object(query, set())
        self.db.check_map_ready()
        catalog = self.db.map_catalog
        if catalog is None:
            raise DatabaseError(503, "MAP_UNAVAILABLE", "地图目录未装配")
        if self._map_images is not None and self._map_image_inventory is None:
            self._map_image_inventory = await asyncio.to_thread(self._map_images.inventory, catalog)
        names = {node.id: node.name for node in (await self.db.read_console_state())["locations"]}
        return {
            **self._map_status_view(),
            "regions": [region.model_dump(mode="json") for region in catalog.list_regions()],
            "beacons": [
                {**node.model_dump(mode="json"), "display_name": names.get(node.kuro_id, node.display_name)}
                for node in catalog.list_nodes()
            ],
            "edges": [edge.model_dump(mode="json") for edge in catalog.list_edges()],
            "places": [place.model_dump(mode="json") for place in catalog.places],
            "placement": catalog.placement.model_dump(mode="json"),
            "imagery": self._map_image_inventory or {"tiles": {}, "overlays": []},
        }

    async def _map_image(self, query: JsonObject) -> JsonObject:
        """Bridge API 返回 JSON。直接 HTTP 图片请求则由宿主发送文件。"""
        _object(query, {"kind", "path"})
        kind, path = (_required_text(query, key) for key in ("kind", "path"))
        if self._map_images is None:
            raise DatabaseError(404, "MAP_IMAGE_NOT_FOUND", "未找到地图图片")

        def read() -> JsonObject:
            try:
                file, mime = self._map_images.resolve(kind, path)
                return {"mime_type": mime, "data_base64": base64.b64encode(file.read_bytes()).decode("ascii")}
            except MapImageError as error:
                raise DatabaseError(error.status, "MAP_IMAGE_UNAVAILABLE", str(error)) from None
            except FileNotFoundError:
                raise DatabaseError(404, "MAP_IMAGE_NOT_FOUND", "未找到地图图片") from None

        return await asyncio.to_thread(read)

    async def preview_route(self, origin_id: str, destination_id: str) -> JsonObject:
        """预览基于当前剧情解锁状态的最短路线。"""
        route = self.db.find_map_route(origin_id, destination_id, await self.db.get_world_state())
        catalog = self.db.map_catalog
        return {
            **route.model_dump(mode="json"),
            "cross_region": bool(catalog and len({catalog.get_node(key).unit for key in route.node_ids}) > 1),
            "uses_hub_teleport": any(step.kind == "hub_teleport" for step in route.steps),
            "uses_floor_change": any(step.kind == "floor_change" for step in route.steps),
        }

    async def _preview_route(self, query: JsonObject) -> JsonObject:
        _object(query, {"origin_id", "destination_id"})
        return await self.preview_route(_required_text(query, "origin_id"), _required_text(query, "destination_id"))

    async def _bootstrap(self, query: JsonObject) -> JsonObject:
        """聚合同一数据库视图、宿主可选项及当前日志角标。"""
        _object(query, set())
        state = await self.db.read_console_state()
        characters = state["characters"]
        world = state["world_state"]
        return {
            **self._map_status_view(),
            "world_state": _world_view(world),
            "max_upload_bytes": self.assets.max_upload_bytes,
            "player_profile": _player_view(world, state["player_profile"]),
            "regions": [_view(region, RegionPack, locations=[
                _view(node, LocationNode) for node in region.locations
            ]) for region in state["regions"]],
            "locations": [_view(node, LocationNode) for node in state["locations"]],
            "characters": [_character_view(character) for character in characters],
            "relations": [_view(edge, RelationEdge) for edge in state["relations"]],
            "active_arcs": [_view(arc, StoryArc) for arc in state["active_arcs"]],
            "pending_todos": [_view(todo, PlayerTodo) for todo in state["pending_todos"]],
            "available_providers": await self._providers(),
            "available_sessions": await self._sessions(characters),
            "badges": {
                "pending_drafts": state["pending_drafts"], "pending_todos": len(state["pending_todos"]),
                "recent_errors": self.logger.recent_error_count(),
            },
            "llm_usage_today": state["llm_usage_today"],
        }

    async def _status(self, query: JsonObject) -> JsonObject:
        """用数据库现实日账本和共享调度状态刷新顶栏。"""
        _object(query, set())
        data = await self.db.read_status()
        state = data["world_state"]
        cruising, interval = self._cruise(state)
        return {
            **self._map_status_view(),
            "latest_event_id": data["latest_event_id"],
            "tick_running": data["tick_running"],
            "today_proactive_count": data["today_proactive_count"],
            "today_image_count": data["today_image_count"],
            "llm_usage_today": data["llm_usage_today"],
            "tick_count": state.tick_count,
            "debug_mode": state.debug_mode,
            "world_time_iso": state.world_time_iso,
            "global_weather": state.global_weather,
            "recent_error_count": self.logger.recent_error_count(),
            "low_power_mode": cruising,
            "effective_tick_interval_minutes": interval,
        }

    async def _read_clock(self, query: JsonObject) -> JsonObject:
        """读取已投影的时钟配置和世界状态，轮询不登记玩家活动。"""
        _object(query, set())
        return {"world_state": _world_view(await self.db.get_world_state())}

    async def _save_clock(self, body: JsonObject) -> JsonObject:
        """使用内部补丁入口一次提交时钟与玩家活动，空补丁等同读取。"""
        patch = _clock_patch(_object(body, _CLOCK_FIELDS, "INVALID_CLOCK_CONFIG"))
        if not patch:
            return await self._read_clock({})
        async with self._settings_lock:
            try:
                state = await self.db.update_world_state({
                    **patch, "last_player_activity_at_iso": self.wall_time().isoformat(),
                })
            except DatabaseError as error:
                if error.code == "INVALID_SETTINGS":
                    raise _invalid("INVALID_CLOCK_CONFIG") from None
                raise
        return {"world_state": _world_view(state)}

    async def record_player_activity(self) -> None:
        """供显式玩家操作与 M7 排程桥接刷新现实活跃时间，不改变当前时钟模式。"""
        await self.db.update_world_state({"last_player_activity_at_iso": self.wall_time().isoformat()})

    async def _move_player(self, body: JsonObject) -> JsonObject:
        """移动复用数据库事务，返回同一次移动得到的在场角色精简视图。"""
        location_id = _required_text(_object(body, {"location_id"}), "location_id")
        state, present, journey = await self.db.move_player_with_journey(location_id, activity_at=self.wall_time())
        result = {
            "world_state": _world_view(state),
            "present_characters": [{
                **character.model_dump(mode="json", include=_PRESENT_FIELDS),
                "visual": character.visual.model_dump(mode="json", include={"avatar_url", "halo_mode"}),
            } for character in present],
        }
        if self.db.route_service is not None:
            result.update(
                journey_id=journey.journey_id if journey else None,
                total_minutes=journey.route.total_minutes if journey else 0,
                map_version=journey.map_version if journey else self.db.route_service.map_version,
                steps=[step.model_dump(mode="json") for step in journey.route.steps] if journey else [],
                world_time=state.world_time_iso,
            )
        return result

    @staticmethod
    def _settings_view(state: WorldState, player: PlayerProfile | None) -> JsonObject:
        """统一投影热保存结果与设置读回的数据，所有凭据由边界再脱敏。"""
        return {
            "world_state": _world_view(state), "player_profile": _player_view(state, player),
            "enabled_modules": state.enabled_modules, "module_settings": state.module_settings,
        }

    async def _read_settings(self, query: JsonObject) -> JsonObject:
        """以同一视图返回设置、玩家档案及掩码化的角色通道信息。"""
        _object(query, set())
        view = await self.db.read_console_state()
        return {
            **self._settings_view(view["world_state"], view["player_profile"]),
            "characters": [_character_view(character) for character in view["characters"]],
        }

    async def _save_settings(self, body: JsonObject) -> JsonObject:
        """串行热保存，提交开始后确保完成进程内同步，即使请求端取消。"""
        async with self._settings_lock:
            # 在独立任务中完成提交及同步更新。屏蔽外部取消直到该任务结束，
            # 否则数据库可能已提交而启停开关仍留在旧值。
            task = asyncio.create_task(self._commit_settings(body))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                while not task.done():
                    with suppress(asyncio.CancelledError, Exception):
                        await asyncio.shield(task)
                if not task.cancelled():
                    task.exception()
                raise

    async def _commit_settings(self, body: JsonObject) -> JsonObject:
        """全部字段校验成功后一次交给数据库，随后同步启停开关和日志级别。"""
        _object(body, {"world_settings", "player_profile", "enabled_modules", "module_settings"}, "INVALID_SETTINGS")
        world = _clock_patch(_object(body.get("world_settings", {}), _WORLD_FIELDS, "INVALID_SETTINGS"))
        player = _object(body.get("player_profile", {}), PlayerProfile.model_fields.keys() - {"id"}, "INVALID_SETTINGS")
        manifest = self.registry.manifest()
        modules = {module["id"]: module for module in manifest["modules"]}
        enabled = _object(body.get("enabled_modules", {}), modules.keys(), "INVALID_SETTINGS")
        changed_settings = _object(body.get("module_settings", {}), modules.keys(), "INVALID_SETTINGS")
        if any(type(value) is not bool for value in enabled.values()):
            raise _invalid("INVALID_SETTINGS")
        current = None
        if changed_settings or (world.get("dry_run_mode") is True and "debug_mode" not in world):
            current = await self.db.get_world_state()
        if world.get("dry_run_mode") is True:
            debug = world.get("debug_mode", current.debug_mode if current else False)
            if type(debug) is not bool:
                raise _invalid("INVALID_SETTINGS")
            self._check_debug(debug)
        if "model_routes" in world:
            purposes = {purpose["key"] for purpose in manifest["llm_purposes"]}
            routes = _object(world["model_routes"], purposes, "INVALID_SETTINGS")
            if any(not isinstance(value, str) for value in routes.values()):
                raise _invalid("INVALID_SETTINGS")
            selected = set(routes.values()) - {""}
            if selected and selected - {item["id"] for item in await self._providers()}:
                raise _invalid("INVALID_SETTINGS")

        previous = current.module_settings if current else {}
        settings = {}
        for module_id, patch in changed_settings.items():
            declared = {field["key"]: field for field in modules[module_id]["settings_schema"]}
            values = _object(patch, declared.keys(), "INVALID_SETTINGS")
            resolved = cast(JsonObject, _restore_masks(values, previous.get(module_id, {})))
            if any(not _setting_value_valid(value, declared[key]) for key, value in resolved.items()):
                raise _invalid("INVALID_SETTINGS")
            if resolved:
                settings[module_id] = resolved

        if "ext" in player:
            if not isinstance(player["ext"], dict):
                raise _invalid("INVALID_SETTINGS")
            try:
                json.dumps(player["ext"], allow_nan=False)
            except (TypeError, ValueError, RecursionError):
                raise _invalid("INVALID_SETTINGS") from None
            previous_player = await self.db.get_player_profile()
            player = {**player, "ext": _restore_masks(player["ext"], previous_player.ext if previous_player else {})}

        state, saved_player = await self.db.save_settings(
            world_settings=world, player_profile=player, enabled_modules=enabled, module_settings=settings,
        )
        for module_id in enabled:
            self.registry.set_module_enabled(module_id, state.enabled_modules[module_id])
        if "log_level" in world:
            self.logger.set_level(state.log_level)
        # 只在实际提交设置后刷新活动时间，空补丁保持原有的巡航状态。
        # 刷新也在受 shield 保护的任务内完成，客户端取消不会打断它。
        if world or player or enabled or settings:
            await self.record_player_activity()
        return self._settings_view(state, saved_player)

    async def _list_snapshots(self, query: JsonObject) -> JsonObject:
        """按时间列出数据库保存的全部快照摘要。"""
        _object(query, set())
        return {"items": await self.db.list_snapshots()}

    async def _create_snapshot(self, body: JsonObject) -> JsonObject:
        """创建不参与自动滚动淘汰的手动快照。"""
        label = _required_text(_object(body, {"label"}), "label")
        snapshot = await self.db.create_snapshot(label)
        await self.record_player_activity()
        return {"snapshot": snapshot}

    async def _restore_snapshot(self, body: JsonObject) -> JsonObject:
        """交由数据库按存在性、调度互斥、保护性备份的顺序恢复。"""
        snapshot = _required_text(_object(body, {"snapshot_id"}), "snapshot_id")
        return dict(await self.db.rollback_snapshot(snapshot))

    async def _delete_snapshot(self, body: JsonObject) -> JsonObject:
        """删除手动快照，数据库负责在同笔事务保护自动快照。"""
        snapshot = _required_text(_object(body, {"snapshot_id"}), "snapshot_id")
        deleted = await self.db.delete_snapshot(snapshot)
        await self.record_player_activity()
        return deleted

    async def _upload_asset(self, body: JsonObject) -> JsonObject:
        """在线程中校验、解码和保存素材，业务错误保留原状态码。"""
        fields = ("filename", "mime_type", "data_base64")
        _object(body, set(fields), "INVALID_ASSET")
        filename, mime_type, data = (_required_text(body, key, "INVALID_ASSET") for key in fields)
        uploaded = await asyncio.to_thread(self.assets.upload, filename, mime_type, data)
        await self.record_player_activity()
        return dict(uploaded)

    async def _read_asset(self, query: JsonObject) -> JsonObject:
        """只允许按素材规范名称读取，不接受宿主文件路径。"""
        name = _required_text(_object(query, {"name"}), "name", "INVALID_ASSET_NAME")
        return dict(await asyncio.to_thread(self.assets.get, name))

    async def _probe_channel(self, body: JsonObject) -> JsonObject:
        """选择角色最新启用绑定，探测连接或按请求发送一次握手。"""
        _object(body, {"character_id", "binding_index", "send_handshake"})
        character_id = _required_text(body, "character_id")
        handshake = body.get("send_handshake", False)
        index = body.get("binding_index")
        if type(handshake) is not bool or ("binding_index" in body and type(index) is not int):
            raise _invalid()
        bindings = (await self.db.get_character(character_id)).channel_bindings
        if index is None:
            enabled = [binding for binding in bindings if binding.enabled]
            binding = next((binding for binding in enabled if binding.is_primary), enabled[0] if enabled else None)
        else:
            binding = bindings[index] if 0 <= index < len(bindings) and bindings[index].enabled else None
        if binding is None:
            raise DatabaseError(400, "INVALID_BINDING_INDEX", "未找到指定的启用通道绑定")

        channel_type = binding.channel_type
        channel = self.registry.get_channel(channel_type, enabled_only=True)
        if channel is None:
            if self.registry.get_channel(channel_type, enabled_only=False) is not None:
                detail = f'通道 "{channel_type}" 当前已停用'
            else:
                registered_types = ", ".join(adapter.channel_type for adapter in self.registry.get_channels())
                registration = f"当前已注册通道：{registered_types}" if registered_types else "当前无已注册通道"
                detail = f'通道类型 "{channel_type}" 未注册（{registration}）'
            return {"ok": False, "latency_ms": 0, "detail_zh": _probe_text(detail, binding.api_key)}
        started = perf_counter()
        try:
            result: ChannelCheckResult = await (
                channel.send_test_handshake(binding) if handshake else channel.health_check(binding)
            )
        except TimeoutError:
            return {"ok": False, "latency_ms": int((perf_counter() - started) * 1000), "detail_zh": "通道探测超时"}
        except Exception:
            # 外部适配器的异常不含可依赖的状态或中文文案，统一给出安全诊断。
            return {
                "ok": False, "latency_ms": int((perf_counter() - started) * 1000),
                "detail_zh": "通道探测失败，请检查连接和授权设置",
            }
        return {
            "ok": result["ok"], "latency_ms": result["latency_ms"],
            "detail_zh": _probe_text(result["detail_zh"], binding.api_key),
        }

    async def _probe_llm(self, body: JsonObject) -> JsonObject:
        """校验注册用途，再将运行层实际探测结果投影为诊断 DTO。"""
        purpose = _required_text(_object(body, {"purpose"}), "purpose")
        if purpose not in {item["key"] for item in self.registry.get_llm_purposes()}:
            raise DatabaseError(400, "INVALID_LLM_PURPOSE", "该模型用途尚未注册")
        failed = {"ok": False, "provider_id": "", "latency_ms": 0, "sample_preview": ""}
        if self._llm_router is None:
            return {**failed, "detail_zh": "模型服务未配置或当前不可用"}
        started = perf_counter()
        try:
            result = await self._llm_router.test_purpose(purpose)
        except TimeoutError:
            return {**failed, "latency_ms": int((perf_counter() - started) * 1000), "detail_zh": "模型用途探测超时"}
        except Exception:
            return {
                **failed, "latency_ms": int((perf_counter() - started) * 1000),
                "detail_zh": "模型用途探测失败，请检查模型和授权设置",
            }
        response = {
            "ok": result["ok"], "provider_id": _probe_text(result["provider_id"]),
            "latency_ms": result["latency_ms"], "sample_preview": _probe_text(result["sample_preview"]),
            "detail_zh": _probe_text(result["detail_zh"]),
        }
        if "usage" in result:
            usage = result["usage"]
            response["usage"] = {key: usage[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens")}
        return response

    async def _query_logs(self, query: JsonObject) -> JsonObject:
        """读取当前日志视图，兼容宿主从 URL 解析的整数字符串。"""
        _object(query, {"level", "module", "trace_id", "keyword", "limit"})
        if any(not isinstance(value, str) for key, value in query.items() if key != "limit"):
            raise _invalid()
        params = dict(query)
        limit = params.get("limit", 100)
        if isinstance(limit, str) and re.fullmatch(r"[0-9]{1,3}", limit):
            limit = int(limit)
        if type(limit) is not int:
            raise _invalid()
        params["limit"] = limit
        return dict(await asyncio.to_thread(self.logger.query_logs, **params))

    async def _export_logs(self, query: JsonObject) -> JsonObject:
        """由日志组件选取排障字段、整理 Trace 并按诊断口径脱敏。"""
        _object(query, set())
        state = await self.db.get_world_state()
        cruising, interval = self._cruise(state)
        enabled = [module.id for module in self.registry.get_modules(enabled_only=True)]
        return dict(await asyncio.to_thread(
            self.logger.export_diagnostic_pack,
            world_state=state, plugin_version=self._plugin_version, enabled_modules=enabled,
            low_power_mode=cruising, effective_tick_interval_minutes=interval,
        ))

    async def _clear_logs(self, body: JsonObject) -> JsonObject:
        """等待日志组件完成归档，再返回清空结果。归档失败由边界记录。"""
        _object(body, {"archive"})
        return dict(await asyncio.to_thread(self.logger.clear_logs, archive=body.get("archive", True)))
