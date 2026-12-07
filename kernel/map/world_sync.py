"""将地图目录投影为世界库可用的分区、地点与邻接。"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from hashlib import sha256

from ..models import DEFAULT_LOCATION_ID, LocationNode, RegionPack
from .catalog import MapCatalog
from .models import BeaconNode
from .routing import RouteService


@dataclass(frozen=True, slots=True)
class WorldMapProjection:
    regions: dict[str, RegionPack]
    locations: dict[str, LocationNode]
    digest: str


def _display_name(beacon: BeaconNode) -> str:
    if beacon.is_hub and not beacon.area_l3:
        point = "城区主中枢" if "城区主中枢" in beacon.note else beacon.category
        return f"{beacon.region}·{point}"
    # 样例的原表编号在分号之前，保留后面的实地点位说明。
    note = beacon.note.strip()
    if note.startswith("原表 "):
        _, _, note = note.partition("；")
    if note and not note.startswith(("原拟", "官方原始", "清单")):
        place = re.split(r"[；。]", note, maxsplit=1)[0]
    else:
        description = beacon.location_description.removeprefix("位于")
        place = re.split(r"[，。；]", description, maxsplit=1)[0]
    place = place.removeprefix(beacon.region)
    return f"{beacon.region}·{place or beacon.area_l3 or beacon.category}"


class MapSeedAdapter:
    """新地图版本共用的投影规则，允许注入安全点及剧情地点字段。"""

    def __init__(
        self, *, safehouse_ids: Collection[str] = (DEFAULT_LOCATION_ID,),
        location_overrides: Mapping[str, Mapping[str, object]] | None = None,
    ) -> None:
        self.safehouse_ids = frozenset(safehouse_ids)
        self.location_overrides = {
            key: dict(fields) for key, fields in (location_overrides or {}).items()
        }
        editable = {"name", "subtitle", "atmosphere", "danger_level", "current_weather", "tacet_anomaly"}
        if any(fields.keys() - editable for fields in self.location_overrides.values()):
            raise ValueError("地图地点覆盖仅支持显示和场景字段")

    def project(self, catalog: MapCatalog) -> WorldMapProjection:
        routes = RouteService(catalog)
        regions = {
            region.unit: RegionPack(
                id=region.unit, name=region.unit, description="、".join(region.area_names),
            )
            for region in catalog.list_regions()
        }
        beacons = catalog.list_nodes()
        names = {
            beacon.kuro_id: self.location_overrides.get(beacon.kuro_id, {}).get("name", _display_name(beacon))
            for beacon in beacons
        }
        if any(not isinstance(name, str) or not name.strip() for name in names.values()):
            raise ValueError("信标显示名须为非空文本")
        counts = Counter(names.values())
        locations = {}
        for beacon in beacons:
            key = beacon.kuro_id
            name = names[key]
            fields = {
                "id": key, "region_id": beacon.unit, "subtitle": beacon.layer,
                "x": beacon.pct_x, "y": beacon.pct_y,
                "node_type": "safehouse" if key in self.safehouse_ids else "hub" if beacon.is_hub else "beacon",
                "atmosphere": beacon.location_description,
                "neighbors": [step.to_id for step in routes.get_neighbors(key)],
            }
            fields.update(self.location_overrides.get(key, {}))
            fields["name"] = f"{name}（{beacon.id}）" if counts[name] > 1 else name
            locations[key] = LocationNode.model_validate(fields)
        # 只对世界库投影计算摘要。路径耗时变化由地图版本管理。
        projection = [
            {key: item.model_dump(mode="json") for key, item in entities.items()}
            for entities in (regions, locations)
        ]
        encoded = json.dumps(projection, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return WorldMapProjection(regions, locations, sha256(encoded.encode("utf-8")).hexdigest())
