"""从插件自带的清单校验地图资源，再构建以官方 ID 为键的只读目录。"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from math import comb
from pathlib import Path
from types import MappingProxyType
from typing import Literal, TypeVar, overload

from pydantic import Field, ValidationError

from .models import (
    BeaconNode, MapEdge, MapPlacement, MapRegion, MapTravelConfig, PlaceLabel,
    _Identifier, _JsonObject, _MapModel,
)

DEFAULT_MAP_VERSION = "V1.0"
_VERSION_PATTERN = re.compile(r"V[0-9]+\.[0-9]+")
_DEFAULT_MAPS_ROOT = Path(__file__).resolve().parents[2] / "maps"
_Model = TypeVar("_Model", bound=_MapModel)


class MapLoadError(ValueError):
    """地图核心层无法装配。"""


class MapVersionError(MapLoadError):
    """显式请求的地图版本未列在清单中。"""


class MapIntegrityError(MapLoadError):
    """地图资源缺失、校验失败或数据结构无效。"""


@overload
def normalize_map_version(value: str | None) -> str: ...


@overload
def normalize_map_version(value: object) -> object: ...


def normalize_map_version(value: object) -> object:
    """采用默认版本或规范化符合版本格式的字符串，原样保留其他显式配置。"""
    if value is None:
        return DEFAULT_MAP_VERSION
    if isinstance(value, str):
        canonical = value.strip().upper()
        if not canonical:
            return DEFAULT_MAP_VERSION
        if _VERSION_PATTERN.fullmatch(canonical):
            return canonical
    return value


class _FileInfo(_MapModel):
    path: str
    size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class _AssetInfo(_MapModel):
    path: str
    file_count: int = Field(ge=0)
    total_size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class _VersionFiles(_MapModel):
    master: _FileInfo = Field(alias="master.json")
    config: _FileInfo = Field(alias="travel_config.json")


class _VersionInfo(_MapModel):
    schema_version: Literal["v3"]
    node_count: int = Field(gt=0)
    edge_count: int = Field(ge=0)
    region_count: int | None = Field(default=None, gt=0)
    world_units_per_meter: float = Field(gt=0)
    files: _VersionFiles


class _SharedInfo(_MapModel):
    places: _FileInfo = Field(alias="places.json")
    placement: _FileInfo = Field(alias="placement.json")
    tiles: _AssetInfo
    overlays: _AssetInfo


class _Manifest(_MapModel):
    manifest_version: Literal[1]
    default_version: str
    supported_versions: tuple[_Identifier, ...]
    versions: dict[str, _VersionInfo]
    shared: _SharedInfo


class _MasterMetadata(_MapModel):
    schema_version: Literal["v3"]
    resource_version: _Identifier
    unit: str
    units: tuple[_Identifier, ...]
    regions: tuple[str, ...]
    states: tuple[int, ...]
    total_nodes: int
    total_edges: int
    total_cs01: int
    total_cs02: int
    collected_date: str
    project: str
    source: str
    source_url: str
    stage: int


class _Master(_MapModel):
    metadata: _MasterMetadata
    maps: tuple[_JsonObject, ...]
    nodes: tuple[BeaconNode, ...]
    edges: tuple[MapEdge, ...]
    graph_audit: _JsonObject


class _Places(_MapModel):
    resource_version: _Identifier
    labels: tuple[PlaceLabel, ...]


@dataclass(frozen=True, slots=True, eq=False)
class MapCatalog:
    """已校验的选定版本，边目录包含总表边，路线服务负责互传规则。"""

    version: str
    schema_version: str
    world_units_per_meter: float
    travel_config: MapTravelConfig
    places: tuple[PlaceLabel, ...]
    placement: MapPlacement
    layers: tuple[Mapping[str, object], ...]
    supported_versions: tuple[str, ...]
    _nodes: Mapping[str, BeaconNode]
    _edges: Mapping[str, MapEdge]
    _by_region: Mapping[str, tuple[BeaconNode, ...]]
    _regions: tuple[MapRegion, ...]
    _hubs: tuple[BeaconNode, ...]
    _search_text: tuple[tuple[BeaconNode, str], ...]

    @property
    def node_count(self) -> int:
        return len(self._nodes)

    @property
    def edge_count(self) -> int:
        return len(self._edges)

    def get_node(self, kuro_id: str) -> BeaconNode | None:
        return self._nodes.get(kuro_id)

    def list_nodes(self, region: str | None = None) -> tuple[BeaconNode, ...]:
        """按总表顺序列出信标，可用地理区名 region 或交付分区 unit 筛选。"""
        if region is None:
            return tuple(self._nodes.values())
        return self._by_region.get(region, ())

    def get_edge(self, edge_id: str) -> MapEdge | None:
        return self._edges.get(edge_id)

    def list_edges(self) -> tuple[MapEdge, ...]:
        return tuple(self._edges.values())

    def list_hub_nodes(self) -> tuple[BeaconNode, ...]:
        return self._hubs

    def list_regions(self) -> tuple[MapRegion, ...]:
        return self._regions

    @staticmethod
    def beacon_aliases(node: BeaconNode) -> tuple[str, ...]:
        """提供可精确匹配的编号、点位名和地名。共享别名会返回所有匹配信标。"""
        return tuple(dict.fromkeys(filter(None, (
            node.kuro_id, node.id, node.display_name, node.display_name.partition("·")[2],
            node.region, node.area_l2, node.area_l3, node.unit,
        ))))

    def resolve_beacons(self, query: str) -> tuple[BeaconNode, ...]:
        needle = query.strip().casefold()
        if not needle:
            return ()
        exact_id = self.get_node(needle)
        if exact_id is not None:
            return (exact_id,)
        return tuple(node for node in self._nodes.values()
                     if needle in {alias.casefold() for alias in self.beacon_aliases(node)})

    def find_places_by_text(self, query: str) -> tuple[PlaceLabel, ...]:
        needle = query.strip().casefold()
        return tuple(place for place in self.places if needle and any(
            needle in field.casefold() for field in (place.name, place.parent_name or "", place.unit or "")
        ))

    def find_nodes_by_text(self, query: str) -> tuple[BeaconNode, ...]:
        """按官方/内部编号、地名及信标描述执行不区分大小写的子串搜索。"""
        needle = query.strip().casefold()
        if not needle:
            return ()
        return tuple(node for node, haystack in self._search_text if needle in haystack)


def _asset_path(root: Path, relative: str) -> Path:
    try:
        path = (root / relative).resolve()
    except (OSError, RuntimeError) as exc:
        raise MapIntegrityError(f"无法定位地图资源 {relative}") from exc
    if not path.is_relative_to(root):
        raise MapIntegrityError(f"地图资源路径超出 maps 目录：{relative}")
    return path


def _read_bytes(path: Path, relative: str) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise MapIntegrityError(f"缺少地图文件 {relative}") from exc
    except OSError as exc:
        raise MapIntegrityError(f"无法读取地图文件 {relative}（{type(exc).__name__}）") from exc


def _parse(model: type[_Model], contents: bytes, relative: str) -> _Model:
    try:
        return model.model_validate_json(contents)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_url=False)
        locations = [
            f"{'.'.join(map(str, error['loc'])) or 'JSON'} ({error['type']})"
            for error in errors[:3]
        ]
        raise MapIntegrityError(f"{relative} 数据无效：{', '.join(locations)}") from exc


def _load_file(root: Path, info: _FileInfo, expected: str, model: type[_Model]) -> _Model:
    if info.path != expected:
        raise MapIntegrityError(f"manifest.json 中 {expected} 的路径声明无效")
    contents = _read_bytes(_asset_path(root, expected), expected)
    if len(contents) != info.size:
        raise MapIntegrityError(f"{expected} 字节大小校验失败（预期 {info.size}，实际 {len(contents)}）")
    if sha256(contents).hexdigest() != info.sha256:
        raise MapIntegrityError(f"{expected} SHA-256 校验失败")
    return _parse(model, contents, expected)


def _verify_asset_tree(root: Path, info: _AssetInfo, expected: str) -> None:
    if info.path != expected:
        raise MapIntegrityError(f"manifest.json 中 {expected} 的路径声明无效")
    directory = _asset_path(root, expected)
    if not directory.is_dir():
        raise MapIntegrityError(f"缺少地图资源目录 {expected}")

    aggregate = sha256()
    total_size = 0
    try:
        paths = sorted(
            path.relative_to(directory).as_posix() for path in directory.rglob("*") if path.is_file()
        )
        for relative in paths:
            asset = f"{expected}/{relative}"
            contents = _read_bytes(_asset_path(root, asset), asset)
            size = len(contents)
            total_size += size
            aggregate.update(f"{relative}:{size}:{sha256(contents).hexdigest()}\n".encode("utf-8"))
    except OSError as exc:
        raise MapIntegrityError(f"无法枚举地图资源目录 {expected}（{type(exc).__name__}）") from exc
    if len(paths) != info.file_count:
        raise MapIntegrityError(f"{expected} 文件数校验失败（预期 {info.file_count}，实际 {len(paths)}）")
    if total_size != info.total_size:
        raise MapIntegrityError(f"{expected} 总字节数校验失败（预期 {info.total_size}，实际 {total_size}）")
    if aggregate.hexdigest() != info.sha256:
        raise MapIntegrityError(f"{expected} 聚合 SHA-256 校验失败")


def _read_manifest(root: Path) -> _Manifest:
    relative = "manifest.json"
    manifest = _parse(_Manifest, _read_bytes(_asset_path(root, relative), relative), relative)
    versions = manifest.supported_versions
    if (len(set(versions)) != len(versions) or set(versions) != manifest.versions.keys()
            or manifest.default_version not in versions
            or any(not _VERSION_PATTERN.fullmatch(version) for version in versions)):
        raise MapIntegrityError("manifest.json 的版本列表、版本明细或默认版本不一致")
    return manifest


def _index_edges(master: _Master, by_internal_id: Mapping[str, BeaconNode],
                 config: MapTravelConfig) -> dict[str, MapEdge]:
    edges: dict[str, MapEdge] = {}
    for edge in master.edges:
        if edge.edge_id in edges:
            raise MapIntegrityError(f"master.json 含重复的边 ID {edge.edge_id}")
        origin = by_internal_id.get(edge.from_id)
        destination = by_internal_id.get(edge.to_id)
        if origin is None or destination is None:
            raise MapIntegrityError(f"master.json 的边 {edge.edge_id} 引用了未知信标端点")
        units = (origin.unit, destination.unit)
        if edge.units != units or edge.cross_unit != (origin.unit != destination.unit):
            raise MapIntegrityError(f"master.json 的边 {edge.edge_id} 的分区与端点不一致")
        if (edge.mode == ("换楼层",) and edge.minutes_basis == "估算"
                and edge.world_minutes != config.fixed_minutes.floor_change):
            raise MapIntegrityError(f"master.json 的换层边 {edge.edge_id} 耗时与 travel_config.json 不一致")
        edges[edge.edge_id] = edge.model_copy(update={
            "from_id": origin.kuro_id,
            "to_id": destination.kuro_id,
            "kind": "floor_change" if "换楼层" in edge.mode else "explicit",
        })
    return edges


def _summarize_regions(units: tuple[str, ...], by_region: Mapping[str, list[BeaconNode]],
                       edges: Mapping[str, MapEdge]) -> tuple[MapRegion, ...]:
    incident_edges: dict[str, list[MapEdge]] = defaultdict(list)
    for edge in edges.values():
        for unit in set(edge.units):
            incident_edges[unit].append(edge)
    return tuple(
        MapRegion(
            unit=unit,
            area_names=tuple(sorted({node.region for node in by_region[unit]})),
            node_count=len(by_region[unit]),
            hub_count=sum(node.is_hub for node in by_region[unit]),
            internal_edge_count=sum(not edge.cross_unit for edge in incident_edges[unit]),
            cross_unit_edge_count=sum(edge.cross_unit for edge in incident_edges[unit]),
            unverified_edge_count=sum(not edge.verified for edge in incident_edges[unit]),
        )
        for unit in units
    )


def _assemble_catalog(version: str, info: _VersionInfo, master: _Master,
                      config: MapTravelConfig, places: _Places, placement: MapPlacement,
                      supported_versions: tuple[str, ...]) -> MapCatalog:
    metadata = master.metadata
    if metadata.schema_version != info.schema_version:
        raise MapIntegrityError("master.json 的 schema_version 与 manifest.json 不一致")
    if config.version != version or config.world_units_per_meter != info.world_units_per_meter:
        raise MapIntegrityError("travel_config.json 的版本或距离尺度与 manifest.json 不一致")
    if not (metadata.resource_version == places.resource_version == placement.meta.resource_version):
        raise MapIntegrityError("master.json、places.json 和 placement.json 的资源版本不一致")
    if (len(master.nodes) != info.node_count or metadata.total_nodes != info.node_count
            or len(master.edges) != info.edge_count or metadata.total_edges != info.edge_count):
        raise MapIntegrityError("master.json 的信标或边数量与 manifest.json 不一致")

    nodes = {node.kuro_id: node for node in master.nodes}
    if len(nodes) != len(master.nodes):
        raise MapIntegrityError("master.json 含重复的信标 kuro_id")
    by_internal_id = {node.id: node for node in master.nodes}
    if len(by_internal_id) != len(nodes):
        raise MapIntegrityError("master.json 含重复的信标内部 ID")
    unit_names = {node.unit for node in master.nodes}
    if set(metadata.units) != unit_names or len(metadata.units) != len(unit_names):
        raise MapIntegrityError("master.json 的分区列表与信标分区不一致")
    if info.region_count is not None and info.region_count != len(unit_names):
        raise MapIntegrityError("master.json 的分区数量与 manifest.json 不一致")

    hubs = tuple(node for node in master.nodes if node.is_hub)
    hub_counts = Counter(node.unit for node in hubs)
    pair_count = comb(len(hubs), 2) - sum(comb(count, 2) for count in hub_counts.values())
    if pair_count != config.hub_teleport.pair_count:
        raise MapIntegrityError(f"travel_config.json 的中枢互传对数与信标分区不一致（实际 {pair_count}）")
    edges = _index_edges(master, by_internal_id, config)
    by_unit: dict[str, list[BeaconNode]] = defaultdict(list)
    by_region: dict[str, list[BeaconNode]] = defaultdict(list)
    for node in master.nodes:
        by_unit[node.unit].append(node)
        for region in {node.unit, node.region}:
            by_region[region].append(node)
    search_text = tuple(
        (node, "\n".join((
            node.kuro_id, node.id, node.unit, node.country, node.region, node.area_l2, node.area_l3,
            node.layer, node.category, node.display_name, node.kuro_description, node.location_description, node.note,
        )).casefold())
        for node in master.nodes
    )
    return MapCatalog(
        version=version, schema_version=metadata.schema_version,
        world_units_per_meter=config.world_units_per_meter, travel_config=config,
        places=places.labels, placement=placement, layers=master.maps, supported_versions=supported_versions,
        _nodes=MappingProxyType(nodes), _edges=MappingProxyType(edges),
        _by_region=MappingProxyType({name: tuple(group) for name, group in by_region.items()}),
        _regions=_summarize_regions(metadata.units, by_unit, edges), _hubs=hubs, _search_text=search_text,
    )


def _maps_root(maps_root: Path | None) -> Path:
    try:
        return (maps_root if maps_root is not None else _DEFAULT_MAPS_ROOT).resolve()
    except (OSError, RuntimeError) as exc:
        raise MapIntegrityError("无法定位 maps 目录") from exc


def list_map_versions(maps_root: Path | None = None) -> tuple[str, ...]:
    """读取清单声明，选中版本的文件损坏时仍可查询可选版本。"""
    return _read_manifest(_maps_root(maps_root)).supported_versions


def load_map_catalog(version: object = None, maps_root: Path | None = None, verify_assets: bool = False) -> MapCatalog:
    """加载清单列明的版本。始终校验四份核心 JSON，可选校验瓦片及叠图。"""
    root = _maps_root(maps_root)
    manifest = _read_manifest(root)
    if version is None or isinstance(version, str) and not version.strip():
        version = manifest.default_version
    else:
        version = normalize_map_version(version)
    if not isinstance(version, str) or version not in manifest.supported_versions:
        raise MapVersionError(
            f"不支持地图版本 {version!r}，可选版本：{', '.join(manifest.supported_versions)}"
        )
    info = manifest.versions[version]
    shared = manifest.shared
    master = _load_file(root, info.files.master, f"{version}/master.json", _Master)
    config = _load_file(root, info.files.config, f"{version}/travel_config.json", MapTravelConfig)
    places = _load_file(root, shared.places, "shared/places.json", _Places)
    placement = _load_file(root, shared.placement, "shared/placement.json", MapPlacement)
    if verify_assets:
        _verify_asset_tree(root, shared.tiles, "shared/tiles")
        _verify_asset_tree(root, shared.overlays, "shared/overlays")
    return _assemble_catalog(version, info, master, config, places, placement, manifest.supported_versions)
