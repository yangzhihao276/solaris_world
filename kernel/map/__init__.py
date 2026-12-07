"""地图核心层的公共入口。"""

from .catalog import (
    DEFAULT_MAP_VERSION, MapCatalog, MapIntegrityError, MapLoadError, MapVersionError,
    list_map_versions, load_map_catalog, normalize_map_version,
)
from .models import (
    BeaconNode, EdgeKind, Journey, JourneyStatus, MapEdge, MapLoadStatus, MapPlacement,
    MapRegion, MapTravelConfig, PlaceLabel, RoutePlan, RouteStep, TravelResult,
)
from .routing import RouteError, RouteNotFoundError, RouteOptions, RouteService, UnknownBeaconError
from .travel import AdvanceClock, InstantAdvanceTimePolicy, TravelCallback, TravelHooks, TravelPolicy, TravelService

from .world_sync import MapSeedAdapter, WorldMapProjection

__all__ = [
    "DEFAULT_MAP_VERSION", "AdvanceClock", "BeaconNode", "EdgeKind",
    "InstantAdvanceTimePolicy", "Journey", "JourneyStatus", "MapCatalog", "MapEdge",
    "MapIntegrityError", "MapLoadError", "MapLoadStatus", "MapPlacement", "MapRegion",
    "MapSeedAdapter", "MapTravelConfig", "MapVersionError", "PlaceLabel", "RouteError", "RouteNotFoundError",
    "RouteOptions", "RoutePlan", "RouteService", "RouteStep", "TravelCallback", "TravelHooks",
    "TravelPolicy", "TravelResult", "TravelService", "UnknownBeaconError",
    "WorldMapProjection", "list_map_versions", "load_map_catalog", "normalize_map_version",
]
