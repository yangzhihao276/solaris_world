"""世界内容包的离线导入、人工编辑与脱敏导出。

卡带只借用内核服务。文件读取在工作线程内完成，涉及正式数据的取值、
字段锁合并、引用检查和落库共用世界库的事务，避免并发写入覆盖人工更改。
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from collections.abc import Awaitable, Callable, Iterable, Mapping, Set
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, TypeVar, cast

from pydantic import BaseModel, ValidationError

from .base import WorldModule

if "." in __package__:
    from ..kernel import database as storage
    from ..kernel.assets import AssetError, AssetStore
    from ..kernel.contracts import (
        ASSET_URL_PREFIX, CONTRACT_VERSION, PLAYER_ID, JsonObject, LoggerProtocol, RouteSpec,
    )
    from ..kernel.logger import API_KEY_CONFIGURED, REDACTED, mask_channel_api_key, sanitize_value
    from ..kernel.map import DEFAULT_MAP_VERSION, MapCatalog, MapSeedAdapter, WorldMapProjection, load_map_catalog
    from ..kernel.models import (
        DEFAULT_LOCATION_ID,
        ChannelBinding, CharacterProfile, LocationNode, PlayerProfile, RegionPack,
        RelationEdge, StoryArc, UIPanelSpec, VisualProfile,
    )
    from ..kernel.registry import Registry
else:
    from kernel import database as storage
    from kernel.assets import AssetError, AssetStore
    from kernel.contracts import (
        ASSET_URL_PREFIX, CONTRACT_VERSION, PLAYER_ID, JsonObject, LoggerProtocol, RouteSpec,
    )
    from kernel.logger import API_KEY_CONFIGURED, REDACTED, mask_channel_api_key, sanitize_value
    from kernel.map import DEFAULT_MAP_VERSION, MapCatalog, MapSeedAdapter, WorldMapProjection, load_map_catalog
    from kernel.models import (
        DEFAULT_LOCATION_ID,
        ChannelBinding, CharacterProfile, LocationNode, PlayerProfile, RegionPack,
        RelationEdge, StoryArc, UIPanelSpec, VisualProfile,
    )
    from kernel.registry import Registry

# 保持与控制台文件路径和排序一致，面板作为卡带声明随模组原子注册及注销。
_PANELS = (
    UIPanelSpec(id="map", title="世界地图", icon="◇", order=10, module_js="js/map_view.js"),
    UIPanelSpec(
        id="characters", title="角色档案", icon="♧", order=30,
        module_js="js/panels/characters.js", badge_key="pending_todos",
    ),
)
_COLOR = re.compile(r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})", re.IGNORECASE)
_DISPLAY_ID = re.compile(r"[\w.-]{1,120}")
_PACK_ERROR = "INVALID_WORLD_PACK"
_RELATION_FIELDS = {
    "stage": "stage", "affinity": "affection", "trust": "trust",
    "tags": "tags", "impression": "latest_impression",
}
_REGION_FIELDS = RegionPack.model_fields.keys() - {"locations", "locked_fields"}
_LOCATION_FIELDS = LocationNode.model_fields.keys() - {"locked_fields"}
_CHARACTER_FIELDS = CharacterProfile.model_fields.keys() - {"locked_fields"}
_WALL_TZ = timezone(timedelta(hours=8))
_Model = TypeVar("_Model", bound=BaseModel)


def _invalid(code: str, message: str) -> storage.DatabaseError:
    """构造可安全返回给控制台的参数错误。"""
    return storage.DatabaseError(400, code, message)


def _safe_id(value: object) -> str:
    """仅回显常见形状的标识，隐藏路径、控制字符及可识别的凭据。"""
    if not value:
        return "未填写"
    if isinstance(value, str) and _DISPLAY_ID.fullmatch(value):
        return cast(str, sanitize_value(value))
    return REDACTED


def _object(
    value: object, allowed: Iterable[str], code: str, context: str,
) -> JsonObject:
    """校验 DTO 允许字段，扩展字典仍由对应内核模型校验。"""
    if not isinstance(value, dict):
        raise _invalid(code, f"{context}须为 JSON 对象")
    unknown = value.keys() - set(allowed)
    if unknown:
        fields = '、'.join(sorted(_safe_id(field) for field in unknown))
        raise _invalid(code, f"{context}包含不允许的字段（{fields}）")
    for field, item in value.items():
        try:
            json.dumps(item, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (ValueError, TypeError, RecursionError):
            raise _invalid(code, f"{context}的 {field} 须为可保存的 JSON 值") from None
    return value


def _required(data: Mapping[str, object], key: str, code: str, context: str) -> str:
    """校验必须提供的非空文本，保留其原始大小写和值。"""
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _invalid(code, f"{context}的 {key} 须为非空字符串")
    return value


def _validate(model: type[_Model], value: object, code: str, context: str) -> _Model:
    """使用内核模型做严格类型检查，只返回字段位置，不回显无效值。"""
    try:
        return model.model_validate(value, strict=True)
    except ValidationError as error:
        issue = error.errors(include_input=False, include_context=False, include_url=False)[0]
        field = ".".join(_safe_id(part) if isinstance(part, str) else str(part) for part in issue["loc"])
        problem = "缺少必填字段" if issue["type"] == "missing" else "字段类型或取值无效"
        raise _invalid(code, f"{context}的 {field or '数据'}{problem}") from None


def _dto(model: BaseModel, **nested: object) -> JsonObject:
    """按公开模型字段投影；扩展统一从 ext 输出。"""
    return {
        **model.model_dump(mode="json", include=type(model).model_fields.keys() - nested.keys()),
        **nested,
    }


def _region_dto(region: RegionPack) -> JsonObject:
    """区包内地点与独立地点采用同一份公开投影。"""
    return _dto(region, locations=[_dto(node) for node in region.locations])


def _character_dto(character: CharacterProfile, *, export: bool = False) -> JsonObject:
    """编辑响应只回掩码，导出直接排除整个绑定数组。"""
    return _dto(
        character, visual=_dto(character.visual),
        channel_bindings=[] if export else [
            _dto(binding, api_key=mask_channel_api_key(binding.api_key))
            for binding in character.channel_bindings
        ],
    )


def _edited(old: BaseModel | None, patch: JsonObject) -> JsonObject:
    """旧档案在事务中读取，本次明确提交的人工字段并入已有锁。"""
    data = old.model_dump() if old is not None else {}
    locks = dict.fromkeys([*data.get("locked_fields", []), *(key for key in patch if key != "id")])
    return {**data, **patch, "locked_fields": list(locks)}


def _with_locks(
    incoming: _Model, old: _Model | None, context: str, *, source_fields: Set[str] = frozenset(),
) -> _Model:
    """合并正式库字段锁，包括模型当前版本尚未定义的扩展字段。"""
    if old is None or not getattr(old, "locked_fields", None):
        return incoming
    current = old.model_dump()
    merged = incoming.model_dump()
    retained_locks = [field for field in old.locked_fields if field not in source_fields]
    for field in retained_locks:
        if field in current:
            merged[field] = current[field]
        else:
            merged.pop(field, None)
    merged["locked_fields"] = retained_locks
    return _validate(type(incoming), merged, _PACK_ERROR, context)


def _check_region(region: RegionPack, code: str, context: str) -> None:
    """确保区名非空，主题色为前端可直接使用的十六进制颜色。"""
    _required(dict(region), "name", code, context)
    for field in ("theme_accent", "theme_secondary"):
        if not _COLOR.fullmatch(getattr(region, field)):
            raise _invalid(code, f"{context}的 {field} 须为十六进制色值，例如 #d4af37")


def _check_region_names(regions: Iterable[RegionPack], code: str) -> None:
    """按去除首尾空白和忽略大小写后的显示名称判断重名。"""
    names: set[str] = set()
    for region in regions:
        name = region.name.strip().casefold()
        if name in names:
            raise _invalid(code, f"大区（ID {_safe_id(region.id)}）与其他大区重名")
        names.add(name)


def _check_node(
    node: LocationNode, regions: Set[str], locations: Set[str], context: str, *, importing: bool = False,
) -> None:
    """在候选最终地图中检查所属大区与有向邻接，允许跨区与同批新节点。"""
    invalid = _PACK_ERROR if importing else "INVALID_LOCATION"
    for field in ("region_id", "name", "atmosphere"):
        _required(dict(node), field, invalid, context)
    if node.region_id not in regions:
        raise storage.DatabaseError(
            400 if importing else 404, _PACK_ERROR if importing else "REGION_NOT_FOUND",
            f"{context}的 region_id 引用的大区不存在",
        )
    if node.id in node.neighbors or len(set(node.neighbors)) != len(node.neighbors):
        raise _invalid(invalid, f"{context}的 neighbors 不能包含自身或重复的地点")
    if any(not neighbor.strip() for neighbor in node.neighbors):
        raise _invalid(invalid, f"{context}的 neighbors 须为非空地点标识")
    if not locations >= set(node.neighbors):
        raise storage.DatabaseError(
            400 if importing else 404, _PACK_ERROR if importing else "LOCATION_NOT_FOUND",
            f"{context}的 neighbors 引用了不存在的地点",
        )


@dataclass
class _Pack:
    """已通过文件侧检查的强类型实体，地点索引独立于嵌套区包。"""

    characters: dict[str, CharacterProfile]
    player: PlayerProfile
    arcs: dict[str, StoryArc]
    relations: list[RelationEdge]


def _strict_pairs(pairs: list[tuple[str, object]]) -> JsonObject:
    """拒绝同一 JSON 对象的重复字段，避免旧值在校验之前被静默覆盖。"""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 对象的字段重复")
    return result


def _reject_constant(_: str) -> None:
    """JSON 世界包只接受标准有限数字。"""
    raise ValueError("JSON 数字须为有限值")


def _read_json(root: Path, path: Path) -> object:
    """读取一份纯 JSON，错误只标记文件在包内的相对位置。"""
    label = "/".join(_safe_id(part) for part in path.relative_to(root).parts)
    try:
        raw = json.loads(
            path.read_text(encoding="utf-8-sig"), object_pairs_hook=_strict_pairs,
            parse_constant=_reject_constant,
        )
        # 类似 1e999 的值可由 JSON 解析器得到无穷大，扩展字段也须可持久化。
        json.dumps(raw, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return raw
    except (OSError, UnicodeError, ValueError, RecursionError):
        raise _invalid(_PACK_ERROR, f"无法读取 {label}，请检查文件是否存在且为有效 JSON") from None


def _read_entities(root: Path, folder: str, model: type[_Model]) -> dict[str, _Model]:
    """按包内文件名稳定读取实体；同类实体 ID 不能重复。"""
    entities = {}
    try:
        paths = sorted((root / folder).glob("*.json"))
    except OSError:
        raise _invalid(_PACK_ERROR, f"无法读取 {folder} 目录") from None
    for path in paths:
        context = f"{folder}/{_safe_id(path.name)}"
        entity = _validate(model, _read_json(root, path), _PACK_ERROR, context)
        key = _required(dict(entity), "id", _PACK_ERROR, context)
        if key in entities:
            raise _invalid(_PACK_ERROR, f"{context}使用了重复的 ID（{_safe_id(key)}）")
        entities[key] = entity
    return entities


def _read_pack(root: Path) -> _Pack:
    """构建原始包索引，校验文件之间的引用，再交给正式库合并。"""
    characters = _read_entities(root, "characters", CharacterProfile)
    arcs = _read_entities(root, "arcs", StoryArc)
    player = _validate(PlayerProfile, _read_json(root, root / "player.json"), _PACK_ERROR, "player.json")
    envelope = _object(
        _read_json(root, root / "relations.json"), {"schema_version", "items"}, _PACK_ERROR, "relations.json",
    )
    if envelope.get("schema_version") != CONTRACT_VERSION or not isinstance(envelope.get("items"), list):
        raise _invalid(_PACK_ERROR, "relations.json 须提供 2.0 版本的关系数组")
    for arc in arcs.values():
        if not characters.keys() >= set(arc.involved_characters):
            raise _invalid(_PACK_ERROR, f"暗线（ID {_safe_id(arc.id)}）的 involved_characters 引用了不存在的角色")
    if PLAYER_ID in characters:
        raise _invalid(_PACK_ERROR, "玩家标识不能用作角色档案")
    relations = []
    seen = set()
    for index, value in enumerate(envelope["items"]):
        context = f"relations.json 的 items[{index}]"
        edge = _validate(RelationEdge, value, _PACK_ERROR, context)
        key = edge.source_id, edge.target_id
        if key in seen:
            raise _invalid(_PACK_ERROR, f"{context}重复声明了同一有向关系")
        if edge.source_id not in characters or (edge.target_id != PLAYER_ID and edge.target_id not in characters):
            raise _invalid(_PACK_ERROR, f"{context}引用了不存在的角色")
        try:
            if datetime.fromisoformat(edge.updated_at).utcoffset() is None:
                raise ValueError
        except ValueError:
            raise _invalid(_PACK_ERROR, f"{context}的 updated_at 须为带时区的日期时间") from None
        seen.add(key)
        relations.append(edge)
    return _Pack(characters, player, arcs, relations)


def _resolve_location(
    current: str, places: set[str], fallback: str | None, context: str, warnings: list[str],
) -> str:
    """保留有效原地点，有安全屋或枢纽时记录回退，否则拒绝整包导入。"""
    if current in places:
        return current
    if fallback is None:
        raise _invalid(
            _PACK_ERROR, f"{context}的原地点（{_safe_id(current)}）不可用，且地图中无可用安全屋或枢纽可回退",
        )
    warnings.append(f"{context}的原地点（{_safe_id(current)}）不可用，已改用地点（{_safe_id(fallback)}）")
    return fallback


def _check_import_bindings(characters: Iterable[CharacterProfile]) -> None:
    """用合并后的最终角色视图核对会话键，避免换绑时读取到另一角色的旧值。"""
    occupied: set[tuple[str, str]] = set()
    for character in characters:
        enabled: set[tuple[str, str]] = set()
        seen: set[tuple[str, str]] = set()
        for binding in character.channel_bindings:
            if binding.api_key in (API_KEY_CONFIGURED, REDACTED):
                raise _invalid(_PACK_ERROR, "内容包不能使用通道密钥的显示掩码")
            key = storage.WorldDatabase._binding_key(binding)
            if key is not None:
                if key in seen:
                    raise _invalid(_PACK_ERROR, f"角色（ID {_safe_id(character.id)}）重复绑定同一会话")
                seen.add(key)
                if binding.enabled:
                    enabled.add(key)
        if occupied & enabled:
            raise _invalid(_PACK_ERROR, f"角色（ID {_safe_id(character.id)}）的启用会话已由另一角色占用")
        # 与内核的保存校验一致，停用的主绑定不计入启用名额。
        if sum(binding.enabled and binding.is_primary for binding in character.channel_bindings) > 1:
            raise _invalid(_PACK_ERROR, f"角色（ID {_safe_id(character.id)}）只能启用一个主通道绑定")
        occupied.update(enabled)


class WorldPacksModule(WorldModule):
    """为薄壳提供世界包导入能力及六条控制台路由。"""

    id = "mod_world_packs"
    route_namespace = "world_packs"
    name = "世界内容包"
    description = "加载世界地图、角色与初始关系，支持人工编辑和脱敏导出"

    def __init__(
        self, db: storage.WorldDatabase, registry: Registry, logger: LoggerProtocol,
        assets: AssetStore | None = None, *, world_packs_dir: str | Path | None = None,
        map_catalog: MapCatalog | None = None, map_seed_adapter: MapSeedAdapter | None = None,
    ) -> None:
        """注入世界库、注册表、日志和可选素材服务及数据目录。"""
        super().__init__()
        self.db = db
        self.registry = registry
        self.logger = logger
        self.assets = assets if assets is not None else AssetStore(db.db_path.parent)
        self.world_packs_dir = (
            Path(world_packs_dir) if world_packs_dir is not None else Path(__file__).resolve().parents[1] / "world_packs"
        )
        self.map_catalog = map_catalog
        self.map_seed_adapter = map_seed_adapter if map_seed_adapter is not None else MapSeedAdapter()
        self._load_lock = asyncio.Lock()

    async def setup(self) -> None:
        """登记本卡带和声明；首次导入由薄壳通过公开能力显式触发。"""
        if self._teardown_task is not None:
            raise RuntimeError("已卸载的世界内容包卡带不能重新登记，请创建新实例")
        current = self.registry.get_module(self.id)
        if current is self and self._cleanup_callbacks:
            return

        def unregister() -> None:
            """只撤销本实例注册，避免误删其他实例占用的同名插槽。"""
            if self.registry.get_module(self.id) is self:
                self.registry.unregister_module(self.id)

        # 先登记对称清理，确保注入的注册表在登记后异常也能回滚。
        self._add_cleanup(unregister)
        try:
            if current is not self:
                self.registry.register_module(self)
        except (Exception, asyncio.CancelledError):
            await self.teardown()
            raise

    async def teardown(self) -> None:
        """重复调用共用基类清理，借用的数据库和日志由宿主关闭。"""
        await super().teardown()

    def ui_panels(self) -> list[UIPanelSpec]:
        """声明世界地图与角色档案，供注册表清单动态挂载。"""
        return [panel.model_copy() for panel in _PANELS]

    def web_routes(self) -> list[RouteSpec]:
        """声明相对路径，由控制台负责命名空间和停用门禁。"""
        return [
            self._route("POST", "region/save", self._save_region, "保存大区"),
            self._route("POST", "location/save", self._save_locations, "保存地点"),
            self._route("POST", "location/delete", self._delete_location, "删除地点及其邻接"),
            self._route("POST", "character/save", self._save_character, "保存角色档案和通道"),
            self._route("POST", "relation/save", self._save_relation, "手动调整关系"),
            self._route("GET", "export", self._export, "导出脱敏世界包"),
        ]

    @staticmethod
    def _route(
        method: Literal["GET", "POST"], path: str, action: Callable[[JsonObject], Awaitable[JsonObject]],
        description: str,
    ) -> RouteSpec:
        """将业务错误转为契约 DTO，未知异常交给控制台统一记录和返回。"""
        async def handler(params: JsonObject, body: JsonObject) -> tuple[int, JsonObject]:
            """兼容宿主调度和离线直接调用，统一拒绝多余请求参数。"""
            try:
                if not isinstance(params, dict) or params or not isinstance(body, dict) or (method == "GET" and body):
                    raise _invalid("INVALID_REQUEST", "该接口不接受额外查询参数或非约定的请求体")
                result = await action(body)
                return 200, cast(JsonObject, sanitize_value(result))
            except (storage.DatabaseError, AssetError) as error:
                return error.status_code, cast(JsonObject, sanitize_value(error.to_error_dict()))

        return RouteSpec(method=method, path=path, handler=handler, description=description)

    async def sync_map_catalog_to_db(self, catalog: MapCatalog) -> None:
        """启动时原子播种或同步选定目录，已有信标存档保留剧情数据。"""
        projection = await asyncio.to_thread(self.map_seed_adapter.project, catalog)
        async with self._load_lock, self.db.scheduling(wait=True):
            def sync(conn: sqlite3.Connection, _: list) -> tuple[bool, list[str]]:
                previous = self.db._map_metadata(conn)
                legacy = self.db._has_legacy_map(conn, previous)
                warnings = []
                if previous is None or legacy:
                    pack = _read_pack(self.world_packs_dir)
                    required = {
                        DEFAULT_LOCATION_ID, pack.player.home_location_id,
                        *(character.current_location_id for character in pack.characters.values()),
                    }
                    if not projection.locations.keys() >= required:
                        raise _invalid(_PACK_ERROR, "首发角色、家园或默认出生点缺少信标")
                    for arc in pack.arcs.values():
                        references = arc.ext.get("world_map", {}).get("location_ids", {})
                        if not all(key in projection.locations for key in references.values()):
                            raise _invalid(_PACK_ERROR, "首发暗线引用了地图中不存在的信标")
                    if legacy:
                        self.db._reset_world(conn)
                    nodes = self._write_map(conn, projection)
                    warnings = self._import_pack(conn, pack, nodes)
                elif previous["catalog_digest"] != projection.digest or not previous.get("source_fields_protected"):
                    self._write_and_sync_map(conn, previous, projection, warnings)
                elif previous["map_version"] == catalog.version:
                    return False, []

                self._record_map(conn, catalog, projection)
                return legacy, warnings

            reset, warnings = await self.db._write(sync)
            self.map_catalog = catalog
            if reset:
                with suppress(Exception):
                    self.logger.log("WARNING", self.id, "world_packs.legacy_map_reset", "旧地图存档已清空并按信标地图重建")
            self._warn_fallbacks(warnings)

    def _record_map(self, conn: sqlite3.Connection, catalog: MapCatalog, projection: WorldMapProjection) -> None:
        self.db._set_map_metadata(conn, {
            "map_format": storage.MAP_FORMAT, "map_version": catalog.version, "catalog_digest": projection.digest,
            "location_ids": list(projection.locations), "region_ids": list(projection.regions),
            "source_fields_protected": True,
        })

    async def load_world_packs(self, world_packs_dir: str | Path | None = None) -> JsonObject:
        """重导内容和当前地图，保留字段锁及回退行为。"""
        root = self.world_packs_dir if world_packs_dir is None else Path(world_packs_dir)
        async with self._load_lock:
            self.db.check_map_ready()
            catalog = self.map_catalog
            if catalog is None:
                catalog = await asyncio.to_thread(load_map_catalog, DEFAULT_MAP_VERSION)
            projection, pack = await asyncio.to_thread(
                lambda: (self.map_seed_adapter.project(catalog), _read_pack(root)),
            )

            def load(conn: sqlite3.Connection, _: list) -> list[str]:
                previous = self.db._map_metadata(conn)
                warnings: list[str] = []
                nodes = self._write_and_sync_map(conn, previous, projection, warnings)
                warnings.extend(self._import_pack(conn, pack, nodes))
                self._record_map(conn, catalog, projection)
                return warnings

            warnings = await self.db._write(load)
            self._warn_fallbacks(warnings)
        return {"warnings": warnings}

    def _warn_fallbacks(self, warnings: list[str]) -> None:
        for message in warnings:
            with suppress(Exception):
                self.logger.log("WARNING", self.id, "world_packs.location_fallback", message)

    def _write_map(
        self, conn: sqlite3.Connection, projection: WorldMapProjection, *, removed: Set[str] = frozenset(),
    ) -> dict[str, LocationNode]:
        """投影分区和地点，保留手工锁，清理已退役信标的入边。"""
        old_nodes = {
            node.id: node for node in storage._objects(conn, LocationNode, "SELECT data_json FROM locations ORDER BY id")
        }
        old_regions = {region.id: region for region in self.db._regions(conn, list(old_nodes.values()))}
        regions = {
            key: _with_locks(
                region, old_regions.get(key), "大区档案", source_fields={"locations", "background_image_url"},
            ) for key, region in projection.regions.items()
        }
        all_regions = old_regions | regions
        _check_region_names(all_regions.values(), _PACK_ERROR)

        locations = {}
        for key, node in projection.locations.items():
            previous = old_nodes.get(key)
            if previous is not None:
                node = node.model_copy(update={"ext": previous.ext})
            locations[key] = _with_locks(node, previous, "地点档案", source_fields=storage.MAP_LOCATION_FIELDS)
        all_nodes = {key: node for key, node in (old_nodes | locations).items() if key not in removed}
        for key, node in all_nodes.items():
            if removed.intersection(node.neighbors):
                locations[key] = all_nodes[key] = node.model_copy(
                    update={"neighbors": [neighbor for neighbor in node.neighbors if neighbor not in removed]},
                )
        for node in locations.values():
            _check_node(node, all_regions.keys(), all_nodes.keys(), f"地点（ID {_safe_id(node.id)}）", importing=True)
        for region in regions.values():
            storage._put_model(conn, "regions", region.model_copy(update={"locations": []}))
        for node in locations.values():
            storage._put_model(conn, "locations", node)
        return all_nodes

    @staticmethod
    def _map_fallback(nodes: Iterable[LocationNode]) -> str | None:
        priority = {"safehouse": 0, "hub": 1}
        node = min(
            (node for node in nodes if node.node_type in priority),
            key=lambda node: (priority[node.node_type], node.id != DEFAULT_LOCATION_ID, node.id),
            default=None,
        )
        return node.id if node else None

    def _write_and_sync_map(
        self, conn: sqlite3.Connection, previous: JsonObject | None, projection: WorldMapProjection,
        warnings: list[str],
    ) -> dict[str, LocationNode]:
        removed = set(previous["location_ids"]) - projection.locations.keys() if previous else set()
        nodes = self._write_map(conn, projection, removed=removed)
        if previous is None:
            return nodes
        fallback = self._map_fallback(nodes.values())
        place_ids = set(nodes)
        world = storage._world(conn)
        if world.player_location_id in removed:
            world.player_location_id = _resolve_location(world.player_location_id, place_ids, fallback, "玩家当前位置", warnings)
            storage._put_model(conn, "world_state", world)
        player = self.db._player(conn)
        if player is not None and player.home_location_id in removed:
            player.home_location_id = _resolve_location(player.home_location_id, place_ids, fallback, "玩家家园", warnings)
            storage._put_model(conn, "player_profile", player)
        for character in storage._objects(
            conn, CharacterProfile, "SELECT data_json FROM characters WHERE current_location_id IN "
            "(SELECT value FROM json_each(?)) ORDER BY id", (storage._json(sorted(removed)),),
        ):
            character.current_location_id = _resolve_location(
                character.current_location_id, place_ids, fallback, f"角色（ID {_safe_id(character.id)}）当前位置", warnings,
            )
            storage._put_model(conn, "characters", character)
        conn.executemany("DELETE FROM locations WHERE id=?", ((key,) for key in sorted(removed)))
        conn.executemany(
            "DELETE FROM regions WHERE id=? AND NOT EXISTS (SELECT 1 FROM locations WHERE region_id=regions.id)",
            ((key,) for key in sorted(set(previous["region_ids"]) - projection.regions.keys())),
        )
        return nodes

    def _import_pack(
        self, conn: sqlite3.Connection, pack: _Pack, nodes: dict[str, LocationNode],
    ) -> list[str]:
        """在地图播种事务内写入角色、玩家及初始关系。"""
        place_ids = set(nodes)
        fallback = self._map_fallback(nodes.values())
        warnings: list[str] = []
        player = _with_locks(pack.player, self.db._player(conn), "玩家档案")
        player.home_location_id = _resolve_location(
            player.home_location_id, place_ids, fallback, "玩家家园", warnings,
        )
        world = storage._world(conn)
        current_location = _resolve_location(
            world.player_location_id, place_ids, fallback, "玩家当前位置", warnings,
        )
        old_characters = {character.id: character for character in storage._objects(
            conn, CharacterProfile, "SELECT data_json FROM characters ORDER BY id",
        )}
        characters = {}
        for key, character in pack.characters.items():
            merged = _with_locks(character, old_characters.get(key), "角色档案")
            merged.current_location_id = _resolve_location(
                merged.current_location_id, place_ids, fallback, f"角色（ID {_safe_id(key)}）当前位置", warnings,
            )
            characters[key] = merged
        all_characters = old_characters | characters
        _check_import_bindings(all_characters.values())

        old_arcs = {
            arc.id: arc for arc in storage._objects(conn, StoryArc, "SELECT data_json FROM story_arcs")
        }
        arcs = {key: _with_locks(arc, old_arcs.get(key), "暗线档案") for key, arc in pack.arcs.items()}
        for arc in arcs.values():
            if not all_characters.keys() >= set(arc.involved_characters):
                raise _invalid(_PACK_ERROR, f"暗线（ID {_safe_id(arc.id)}）的 involved_characters 引用了不存在的角色")

        # 原包已核验关系端点。合并阶段只新增或更新实体，端点不会从正式库消失。
        # 校验结束后按外键依赖顺序写入，任何查询或写入失败都会回滚。
        for character in characters.values():
            storage._put_model(conn, "characters", character)
        for arc in arcs.values():
            storage._put_model(conn, "story_arcs", arc)
        storage._put_model(conn, "player_profile", player)
        if "player_location_id" not in world.model_fields_set or current_location != world.player_location_id:
            world.player_location_id = current_location
            storage._put_model(conn, "world_state", world)
        conn.executemany(
            "INSERT INTO relations (source_id, target_id, data_json) VALUES (?, ?, ?) "
            "ON CONFLICT (source_id, target_id) DO NOTHING",
            ((edge.source_id, edge.target_id, storage._json(edge.model_dump(mode="json"))) for edge in pack.relations),
        )
        return warnings

    async def _check_asset(self, value: str, code: str) -> None:
        """本地引用由素材服务核验；外链只验证形状，无须联网。"""
        if not value.startswith(ASSET_URL_PREFIX):
            return
        try:
            await asyncio.to_thread(self.assets.get, value[len(ASSET_URL_PREFIX):])
        except AssetError as error:
            if error.code == "ASSET_NOT_FOUND" and code == "INVALID_REGION":
                raise
            raise _invalid(code, "本地图片引用无效，请确认图片已上传") from None

    async def _save_region(self, body: JsonObject) -> JsonObject:
        """合并大区人工补丁，并用正式地点表刷新响应内的节点。"""
        code = "INVALID_REGION"
        patch = _object(body, _REGION_FIELDS, code, "大区补丁")
        key = _required(patch, "id", code, "大区补丁")
        if "background_image_url" in patch and not await self.db._run(
            lambda conn: self.db.is_map_source(conn, key, region=True)
        ):
            # 先校验形状再访问素材存储。只检查本次提交的引用，旧数据可独立修复。
            sample = _validate(
                RegionPack, {"id": key, "name": "", "background_image_url": patch["background_image_url"]},
                code, "大区补丁",
            )
            await self._check_asset(sample.background_image_url, code)

        def save(conn: sqlite3.Connection, _: list) -> RegionPack:
            """在最新区包上合并人工字段并检查大区重名。"""
            regions = {region.id: region for region in storage._objects(
                conn, RegionPack, "SELECT data_json FROM regions ORDER BY id",
            )}
            if self.db.is_map_source(conn, key, region=True):
                self.db.protect_map_fields(regions.get(key), patch, region=True)
            region = _validate(RegionPack, {**_edited(regions.get(key), patch), "locations": []}, code, "大区")
            _check_region(region, code, "大区")
            regions[key] = region
            _check_region_names(regions.values(), code)
            storage._put_model(conn, "regions", region)
            region.locations = storage._objects(
                conn, LocationNode, "SELECT data_json FROM locations WHERE region_id=? ORDER BY id", (key,),
            )
            return region

        return {"region": _region_dto(await self.db._write(save))}

    async def _save_locations(self, body: JsonObject) -> JsonObject:
        """一次处理单条或多条地图补丁，并保留输入顺序和错误定位。"""
        code = "INVALID_LOCATION"
        if "locations" in body:
            if body.keys() != {"locations"}:
                raise _invalid(code, "地点批量请求只能包含 locations 数组")
            patches = body["locations"]
            if not isinstance(patches, list) or not patches:
                raise _invalid(code, "locations 须为非空地点数组")
        else:
            patches = [body]

        def save(conn: sqlite3.Connection, _: list) -> list[LocationNode]:
            """先读旧值并构造完整候选，再按最终批次统一检查引用、写入。"""
            candidates: dict[str, LocationNode] = {}
            contexts = {}
            for index, raw in enumerate(patches):
                label = f"locations[{index}]"
                if isinstance(raw, dict) and isinstance(raw.get("id"), str):
                    label += f"（ID {_safe_id(raw['id'])}）"
                key = _required(raw, "id", code, label) if isinstance(raw, dict) else ""
                source = bool(key) and self.db.is_map_source(conn, key)
                old = storage._object(conn, LocationNode, "SELECT data_json FROM locations WHERE id=?", (key,))
                if source:
                    self.db.protect_map_fields(old, raw)
                patch = _object(raw, _LOCATION_FIELDS, code, label)
                if key in candidates:
                    raise _invalid(code, f"{label}的 id 在本次请求中重复")
                if source:
                    patch = {field: value for field, value in patch.items()
                             if field == "id" or field not in storage.MAP_LOCATION_FIELDS}
                else:
                    for field in ("x", "y"):
                        if field not in patch:
                            raise _invalid(code, f"{label}缺少坐标 {field}")
                candidates[key] = _validate(LocationNode, _edited(old, patch), code, label)
                contexts[key] = label
            regions = {row[0] for row in conn.execute("SELECT id FROM regions")}
            known = {row[0] for row in conn.execute("SELECT id FROM locations")} | candidates.keys()
            for node in candidates.values():
                _check_node(node, regions, known, contexts[node.id])
            for node in candidates.values():
                storage._put_model(conn, "locations", node)
            return list(candidates.values())

        return {"locations": [_dto(node) for node in await self.db._write(save)]}

    async def _delete_location(self, body: JsonObject) -> JsonObject:
        """核对活跃引用后，原子删除地点及地图上的所有入边。"""
        code = "INVALID_REQUEST"
        request = _object(body, {"location_id"}, code, "删除地点请求")
        key = _required(request, "location_id", code, "删除地点请求")

        def delete(conn: sqlite3.Connection, _: list) -> JsonObject:
            """只处理地图邻接，不删除仍有价值的历史记录。"""
            node = self.db._require_location(conn, key)
            player = self.db._player(conn)
            if (
                storage._world(conn).player_location_id == key
                or (player is not None and player.home_location_id == key)
                or conn.execute("SELECT 1 FROM characters WHERE current_location_id=? LIMIT 1", (key,)).fetchone()
            ):
                raise storage.DatabaseError(409, "LOCATION_IN_USE", "该地点仍被玩家位置、玩家家园或角色使用")
            if self.db.is_map_source(conn, key):
                raise storage.DatabaseError(409, "MAP_SOURCE_READ_ONLY", "地图源信标不能删除")
            count = len(node.neighbors)
            for other in storage._objects(conn, LocationNode, "SELECT data_json FROM locations WHERE id<>?", (key,)):
                if key in other.neighbors:
                    remaining = [neighbor for neighbor in other.neighbors if neighbor != key]
                    count += len(other.neighbors) - len(remaining)
                    other.neighbors = remaining
                    storage._put_model(conn, "locations", other)
            conn.execute("DELETE FROM locations WHERE id=?", (key,))
            return {"deleted_id": key, "removed_relations_count": count}

        return await self.db._write(delete)

    async def _save_character(self, body: JsonObject) -> JsonObject:
        """使用内核事务检查绑定优先级、掩码身份、当前位置并保存。"""
        code = "INVALID_CHARACTER"
        patch = _object(body, _CHARACTER_FIELDS, code, "角色补丁")
        key = _required(patch, "id", code, "角色补丁")
        if key == PLAYER_ID:
            raise _invalid(code, "玩家标识不能用作角色档案")
        if "channel_bindings" in patch:
            bindings = patch["channel_bindings"]
            binding_code = "INVALID_CHANNEL_BINDING"
            if not isinstance(bindings, list):
                raise _invalid(binding_code, "通道绑定须为数组")
            bindings = [_object(binding, ChannelBinding.model_fields, binding_code, "通道绑定") for binding in bindings]
            # 控制台会转换通用掩码，直接调用 RouteSpec 时沿用同一口径。
            patch = {**patch, "channel_bindings": [
                {**binding, "api_key": API_KEY_CONFIGURED} if binding.get("api_key") == REDACTED else binding
                for binding in bindings
            ]}
        if "visual" in patch:
            visual = _object(patch["visual"], VisualProfile.model_fields, code, "角色视觉补丁")
            if "avatar_url" in visual:
                sample = _validate(
                    VisualProfile, {"danbooru_name_hint": "", "avatar_url": visual["avatar_url"]}, code, "角色视觉",
                )
                await self._check_asset(sample.avatar_url, code)

        def save(conn: sqlite3.Connection, _: list) -> CharacterProfile:
            """人工锁读取和内核角色提交必须共用一笔事务。"""
            old = storage._object(conn, CharacterProfile, "SELECT data_json FROM characters WHERE id=?", (key,))
            if old is None:
                for field in ("name", "personality"):
                    _required(patch, field, code, "新建角色")
                _required(patch.get("visual", {}), "danbooru_name_hint", code, "新建角色的视觉档案")
            fields = {**patch, "locked_fields": _edited(old, patch)["locked_fields"]}
            character = self.db._save_character(conn, key, fields)
            if "channel_bindings" in fields and any(
                binding.api_key in (API_KEY_CONFIGURED, REDACTED) for binding in character.channel_bindings
            ):
                raise _invalid("INVALID_CHANNEL_BINDING", "无法还原已有通道密钥，请重新填写")
            return character

        return {"character": _character_dto(await self.db._write(save))}

    async def _save_relation(self, body: JsonObject) -> JsonObject:
        """把写入专用字段映射到内核绝对赋值入口，由内核提交后单点通知。"""
        code = "INVALID_RELATION"
        patch = _object(body, {"source_id", "target_id", *_RELATION_FIELDS}, code, "关系补丁")
        source = _required(patch, "source_id", code, "关系补丁")
        target = _required(patch, "target_id", code, "关系补丁")
        edits = {field: patch[key] for key, field in _RELATION_FIELDS.items() if key in patch}
        if source == PLAYER_ID or source == target or not edits or any(value is None for value in edits.values()):
            raise _invalid(code, "关系须从角色指向玩家或另一名角色，并提供至少一个有效修改项")
        # 先校验请求取值，避免非法补丁在端点不存在时被归类为缺角色。
        _validate(
            RelationEdge, {"source_id": source, "target_id": target, "updated_at": "", **edits},
            code, "关系补丁",
        )
        edge = await self.db.save_relation_manual(source, target, source_module=self.id, **edits)
        return {"relation": _dto(edge)}

    async def _export(self, _: JsonObject) -> JsonObject:
        """从同一 SQLite 读快照取得全部暗线及其他实体，按标识稳定排序。"""
        def read(conn: sqlite3.Connection) -> JsonObject:
            """导出查询使用显式读事务，在快照中组装嵌套和扁平地图。"""
            conn.execute("BEGIN")
            try:
                locations = storage._objects(conn, LocationNode, "SELECT data_json FROM locations ORDER BY id")
                regions = self.db._regions(conn, locations)
                player = self.db._player(conn)
                if player is None:
                    player = PlayerProfile(name="", home_location_id=storage._world(conn).player_location_id)
                characters = storage._objects(conn, CharacterProfile, "SELECT data_json FROM characters ORDER BY id")
                relations = storage._objects(
                    conn, RelationEdge, "SELECT data_json FROM relations ORDER BY source_id, target_id",
                )
                arcs = storage._objects(conn, StoryArc, "SELECT data_json FROM story_arcs ORDER BY id")
                return {
                    "schema_version": CONTRACT_VERSION, "exported_at_iso": datetime.now(_WALL_TZ).isoformat(),
                    "player_profile": _dto(player), "regions": [_region_dto(region) for region in regions],
                    "locations": [_dto(node) for node in locations],
                    "characters": [_character_dto(character, export=True) for character in characters],
                    "relations": [_dto(edge) for edge in relations], "story_arcs": [_dto(arc) for arc in arcs],
                }
            finally:
                conn.execute("ROLLBACK")  # 只读事务结束后立即释放该快照。

        return await self.db._run(read)
