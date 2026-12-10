"""已打包地图、路线和旅程的只读数据模型。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, Field, JsonValue, PlainSerializer,
    StringConstraints, field_validator,
)


def _freeze_json(value):
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(map(_freeze_json, value))
    return value


def _thaw_json(value):
    if isinstance(value, MappingProxyType):
        return {key: _thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return list(map(_thaw_json, value))
    return value


# 审计信息及前端布局细节保留原始 JSON 结构，读取时递归冻结。
_JsonObject = Annotated[
    dict[str, JsonValue], AfterValidator(_freeze_json), PlainSerializer(_thaw_json)
]
_Identifier = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
_PositiveMinutes = Annotated[float, Field(gt=0)]
_Point = tuple[float, float]
_Pixel = tuple[int, int]
_PixelBox = tuple[int, int, int, int]
EdgeKind = Literal["explicit", "hub_teleport", "floor_change"]
_Direction = Literal["双向", "单向", "待核"]


class _MapModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, allow_inf_nan=False, hide_input_in_errors=True,
    )


class MapLoadStatus(_MapModel):
    ready: bool
    requested_version: str
    active_version: str | None = None
    error_message: str | None = None
    schema_version: str | None = None
    node_count: int = 0
    edge_count: int = 0
    world_units_per_meter: float | None = None


class BeaconNode(_MapModel):
    """使用官方 kuro_id 定位，id 保留总表内部编号。"""

    kuro_id: _Identifier
    id: _Identifier
    unit: _Identifier
    region: _Identifier
    area_l2: str
    area_l3: str
    region_basis: str
    region_confidence: str
    country: str
    country_id: int
    state_id: int
    category: Literal["中枢信标", "小型信标"]
    map_name: str
    base_map: str
    layer: str
    floor_id: str
    level: str
    gravity_type: int
    is_antigravity: bool
    world_x: float
    world_y: float
    stitched_x: float
    stitched_y: float
    px_x: float
    px_y: float
    pct_x: float
    pct_y: float
    kuro_description: str
    location_description: str
    note: str

    @property
    def is_hub(self) -> bool:
        return self.category == "中枢信标"

    @property
    def display_name(self) -> str:
        if self.is_hub and not self.area_l3:
            point = "城区主中枢" if "城区主中枢" in self.note else self.category
            return f"{self.region}·{point}"
        # 样例的原表编号在分号之前，保留后面的实地点位说明。
        note = self.note.strip()
        if note.startswith("原表 "):
            _, _, note = note.partition("；")
        if note and not note.startswith(("原拟", "官方原始", "清单")):
            place = re.split(r"[；。]", note, maxsplit=1)[0]
        else:
            description = self.location_description.removeprefix("位于")
            place = re.split(r"[，。；]", description, maxsplit=1)[0]
        place = place.removeprefix(self.region)
        return f"{self.region}·{place or self.area_l3 or self.category}"


class _ApproachWaypoints(_MapModel):
    origin: tuple[_Point, ...] = Field(alias="from")
    destination: tuple[_Point, ...] = Field(alias="to")


class _PreviewEndpoints(_MapModel):
    origin: _Point = Field(alias="from")
    destination: _Point = Field(alias="to")


class MapEdge(_MapModel):
    """总表原始连接。目录中的 from_id、to_id 已映射为官方 kuro_id。"""

    model_config = ConfigDict(populate_by_name=True)

    edge_id: _Identifier = Field(alias="id")
    from_id: _Identifier = Field(alias="from")
    to_id: _Identifier = Field(alias="to")
    world_minutes: _PositiveMinutes
    direction: _Direction
    kind: EdgeKind = "explicit"
    verify_method: str
    unlock_condition: str
    mode: tuple[str, ...]
    minutes_basis: str
    via: str
    note: str
    region: str
    units: tuple[str, str]
    cross_map: bool
    cross_region: bool
    cross_unit: bool
    distance_world: float
    waypoints_px: tuple[_Point, ...] = ()
    approach_waypoints_px: _ApproachWaypoints | None = None
    waypoints_world: tuple[_Point, ...] = ()
    preview_endpoints_world: _PreviewEndpoints | None = None
    preview_transfer: str | None = None

    @property
    def one_way(self) -> bool:
        return self.direction == "单向"

    @property
    def verified(self) -> bool:
        """以总表方向状态区分可用边和 README 所称的待核边。"""
        return self.direction != "待核"


class MapRegion(_MapModel):
    """按交付分区 unit 汇总，跨分区显式边计入涉及的两个分区。"""

    unit: str
    area_names: tuple[str, ...]
    node_count: int
    hub_count: int
    internal_edge_count: int
    cross_unit_edge_count: int
    unverified_edge_count: int


class _PlaceCoordinateSource(_MapModel):
    kind: str
    file: str
    fields: tuple[str, ...]
    beacon_count: int | None = None


class PlaceLabel(_MapModel):
    name: _Identifier
    level: Literal[1, 2, 3]
    country_id: int
    state_id: int
    parent_name: str | None
    map_group: str | None
    unit: str | None
    world_x: float
    world_y: float
    stitched_x: float
    stitched_y: float
    coordinate_source: _PlaceCoordinateSource


class _PlacementMeta(_MapModel):
    canvas_px: _Pixel
    origin_global_px: _Pixel
    tile_px: int = Field(gt=0)
    world_per_tile: int = Field(gt=0)
    resource_version: _Identifier
    coordinate_formula: str
    collection: _JsonObject
    coverage_audit: _JsonObject
    finalized_at: str
    generated_at: str
    hub_teleport_layer: _JsonObject
    name_sources: _JsonObject
    names_note: str
    overlays: _JsonObject
    pyramid: _JsonObject
    scheme_definition: _JsonObject
    status: str
    tile_stats: _JsonObject


class _PlacementScene(_MapModel):
    name: _Identifier
    state_id: int
    scale: int = Field(gt=0)
    scheme: str
    reason: str
    offset_px: _Pixel
    offset_tiles: _Pixel
    canvas_box_px: _PixelBox
    surface_canvas_box_px: _PixelBox
    panel_canvas_box_px: _PixelBox | None = None
    offset_world: _JsonObject
    collision: _JsonObject
    entry_beacons: tuple[_JsonObject, ...]
    entry_guides: tuple[_JsonObject, ...]
    nearest_node_to_box: _JsonObject
    nearest_world_area: _JsonObject
    original_bbox_with_layers_world: _JsonObject
    original_bbox_world: _JsonObject
    original_position_world_neighbor: _JsonObject | None = None
    overlap_original_position: _JsonObject | None
    overlap_placed_position: _JsonObject | None
    placed_bbox_world: _JsonObject
    vault_guide: _JsonObject | None = None


class MapPlacement(_MapModel):
    meta: _PlacementMeta
    scenes: tuple[_PlacementScene, ...]
    counts: _JsonObject


class _FixedMinutes(_MapModel):
    teleport: _PositiveMinutes = Field(alias="传送")
    floor_change: _PositiveMinutes = Field(alias="换楼层")


class _HubTeleport(_MapModel):
    category: Literal["中枢信标"]
    direction: Literal["双向"]
    minutes: _PositiveMinutes
    pair_count: int = Field(ge=0)
    scope: Literal["跨分区"]
    unit_field: Literal["unit"]


class MapTravelConfig(_MapModel):
    version: _Identifier
    description: str
    detour_factor: float = Field(gt=0)
    fixed_minutes: _FixedMinutes
    hub_teleport: _HubTeleport
    minimum_minutes: int = Field(gt=0)
    round_up_minutes: int = Field(gt=0)
    speed_m_per_min: _JsonObject
    world_units_per_meter: float = Field(gt=0)


class RouteStep(_MapModel):
    edge_id: str
    from_id: str
    to_id: str
    world_minutes: _PositiveMinutes
    kind: EdgeKind
    mode: tuple[str, ...]
    verified: bool = True
    unlock_condition: str = ""


class RoutePlan(_MapModel):
    origin_id: str
    destination_id: str
    map_version: str
    total_minutes: float = Field(ge=0)
    steps: tuple[RouteStep, ...]
    node_ids: tuple[str, ...]


class JourneyStatus(StrEnum):
    PENDING = "pending"
    IN_TRANSIT = "in_transit"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


def _world_datetime(value: str) -> datetime:
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() != timedelta(hours=8):
        raise ValueError("世界时间必须为带 +08:00 时区的 ISO-8601 日期时间")
    return instant


class Journey(_MapModel):
    journey_id: _Identifier
    actor_id: _Identifier
    origin_id: str
    destination_id: str
    route: RoutePlan
    map_version: str
    departed_at: str
    eta_at: str
    arrived_at: str | None = None
    status: JourneyStatus = JourneyStatus.PENDING

    @field_validator("departed_at", "eta_at", "arrived_at")
    @classmethod
    def _validate_world_time(cls, value: str | None) -> str | None:
        if value is not None:
            _world_datetime(value)
        return value


class TravelResult(_MapModel):
    journey: Journey
