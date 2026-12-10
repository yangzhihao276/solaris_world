"""通过打包数据、损坏副本和真实插件生命周期验收地图核心层。"""

from hashlib import sha256
import json
from pathlib import Path
import shutil
from unittest.mock import AsyncMock

from pydantic import ValidationError
import pytest

import main as assembly
from kernel.map import (
    InstantAdvanceTimePolicy, JourneyStatus, MapIntegrityError, MapVersionError,
    RouteNotFoundError, RouteOptions, RouteService, TravelHooks, TravelResult,
    TravelService, UnknownBeaconError, load_map_catalog, normalize_map_version,
)
from kernel.models import WorldState


ROOT = Path(__file__).resolve().parents[1]
MAPS = ROOT / "maps"
CORE_FILES = ("V1.0/master.json", "V1.0/travel_config.json", "shared/places.json", "shared/placement.json")
DEPARTED = "2040-04-01T23:50:00+08:00"


@pytest.fixture(scope="module")
def catalogs():
    return {version: load_map_catalog(version, verify_assets=True) for version in ("V1.0", "V2.0")}


@pytest.fixture
def maps_copy(tmp_path):
    root = tmp_path / "maps"
    for relative in ("manifest.json", *CORE_FILES, "V2.0/master.json", "V2.0/travel_config.json"):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(MAPS / relative, target)
    return root


def test_both_maps_and_read_only_catalog(catalogs):
    for version, scale in (("V1.0", 100 / 3), ("V2.0", 100)):
        catalog = catalogs[version]
        assert catalog.version == version
        assert catalog.schema_version == "v3"
        assert catalog.world_units_per_meter == pytest.approx(scale)
        assert catalog.node_count == len(catalog.list_nodes()) == 321
        assert catalog.edge_count == len(catalog.list_edges()) == 411
        assert len(catalog.list_hub_nodes()) == 52
        assert sum(edge.one_way for edge in catalog.list_edges()) == 5
        assert sum(not edge.verified for edge in catalog.list_edges()) == 98
        assert sum(bool(edge.unlock_condition) for edge in catalog.list_edges()) == 35

        regions = catalog.list_regions()
        assert len(regions) == 12
        assert sum(region.node_count for region in regions) == 321
        assert sum(region.hub_count for region in regions) == 52
        assert sum(region.cross_unit_edge_count for region in regions) == 48
        assert all(node.unit == regions[0].unit for node in catalog.list_nodes(region=regions[0].unit))

        edge = catalog.get_edge("CE-026")
        origin = catalog.get_node(edge.from_id)
        assert origin.id == "DSLHJ-ZS-01"
        assert origin.is_hub and origin.level == "0"
        assert catalog.find_nodes_by_text("  dslhj-zs-01 ") == (origin,)
        assert origin in catalog.list_nodes(region=origin.region)
        assert len(catalog.places) == 264
        assert catalog.placement.meta.canvas_px == (15872, 16384)
        assert len(catalog.placement.scenes) == 9
        assert catalog.placement.model_dump(mode="json")["counts"]["hub_teleport_pairs"] == 1166
        with pytest.raises(ValidationError, match="frozen_instance"):
            origin.level = "改层"
        with pytest.raises(TypeError):
            catalog.placement.meta.pyramid["counts"]["0"] = 0


@pytest.mark.parametrize(("value", "expected"), [
    (None, "V1.0"), ("", "V1.0"), (" \t", "V1.0"), (" v1.0 ", "V1.0"),
    ("v2.0", "V2.0"), ("  v3.0 ", "V3.0"), (0, 0),
])
def test_normalize_map_version(value, expected):
    assert normalize_map_version(value) == expected


def test_loader_rejects_unsupported_version():
    with pytest.raises(MapVersionError, match=r"V3\.0"):
        load_map_catalog("V3.0")


@pytest.mark.parametrize("relative", CORE_FILES)
@pytest.mark.parametrize(
    ("damage", "error"), [("missing", "缺少"), ("size", "大小校验"), ("hash", "SHA-256")],
)
def test_core_json_integrity(maps_copy, relative, damage, error):
    target = maps_copy / relative
    if damage == "missing":
        target.unlink()
    else:
        original = target.read_bytes()
        target.write_bytes(original + b" " if damage == "size" else b"[" + original[1:])
    with pytest.raises(MapIntegrityError, match=error) as caught:
        load_map_catalog("V1.0", maps_copy)
    assert relative in str(caught.value)


@pytest.mark.parametrize(("field", "message"), [
    ("schema", "schema_version"), ("duplicate", "重复的信标 kuro_id"),
    ("endpoint", "未知信标端点"), ("zero", "world_minutes"), ("infinite", "world_minutes"),
])
def test_corrupt_graph_rejected_even_when_manifest_hash_matches(maps_copy, field, message):
    target = maps_copy / "V1.0/master.json"
    master = json.loads(target.read_bytes())
    if field == "schema":
        master["metadata"]["schema_version"] = "v4"
    elif field == "duplicate":
        master["nodes"][1]["kuro_id"] = master["nodes"][0]["kuro_id"]
    elif field == "endpoint":
        master["edges"][0]["to"] = "not-a-beacon"
    else:
        master["edges"][0]["world_minutes"] = 0 if field == "zero" else float("inf")
    contents = json.dumps(master, ensure_ascii=False).encode("utf-8")
    target.write_bytes(contents)
    manifest_path = maps_copy / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["versions"]["V1.0"]["files"]["master.json"].update(
        size=len(contents), sha256=sha256(contents).hexdigest(),
    )
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(MapIntegrityError, match=message):
        load_map_catalog("V1.0", maps_copy)


def test_invalid_manifest_rejected(maps_copy):
    (maps_copy / "manifest.json").write_bytes(b"{")
    with pytest.raises(MapIntegrityError, match=r"manifest\.json.*JSON"):
        load_map_catalog("V1.0", maps_copy)


@pytest.mark.parametrize(("asset_dir", "damage", "message"), [
    ("tiles", "hash", "聚合 SHA-256"),
    ("overlays", "hash", "聚合 SHA-256"),
    ("tiles", "size", "总字节数"),
    ("overlays", "missing", "文件数"),
])
def test_optional_assets_integrity(maps_copy, asset_dir, damage, message):
    for name in ("tiles", "overlays"):
        shutil.copytree(MAPS / "shared" / name, maps_copy / "shared" / name)
    directory = maps_copy / "shared" / asset_dir
    asset = next(path for path in directory.rglob("*") if path.is_file())
    if damage == "missing":
        asset.unlink()
    else:
        data = asset.read_bytes()
        asset.write_bytes(data + b"x" if damage == "size" else bytes([data[0] ^ 1]) + data[1:])
    assert load_map_catalog("V1.0", maps_copy).version == "V1.0"
    with pytest.raises(MapIntegrityError, match=f"shared/{asset_dir}.*{message}"):
        load_map_catalog("V1.0", maps_copy, verify_assets=True)


@pytest.mark.parametrize(("version", "minutes"), [("V1.0", 43), ("V2.0", 15)])
def test_sample_edge_and_shortest_route(catalogs, version, minutes):
    catalog = catalogs[version]
    route = RouteService(catalog)
    sample = catalog.get_edge("CE-026")
    assert sample.world_minutes == minutes
    unrestricted = route.find_route(sample.from_id, sample.to_id)
    assert unrestricted.total_minutes == (37 if version == "V1.0" else 15)
    assert unrestricted == route.find_route(sample.from_id, sample.to_id)
    plan = route.find_route(sample.from_id, sample.to_id, RouteOptions(allow_hub_teleport=False))
    assert plan.map_version == version
    assert plan.total_minutes == minutes
    assert [step.edge_id for step in plan.steps] == ["CE-026"]
    assert plan.node_ids == (sample.from_id, sample.to_id)


def test_hub_rules_and_overlapping_story_edge(catalogs):
    catalog = catalogs["V1.0"]
    route = RouteService(catalog)
    steps = [step for hub in catalog.list_hub_nodes() for step in route.get_neighbors(hub.kuro_id)
             if step.kind == "hub_teleport"]
    assert route.hub_teleport_pair_count() == 1166
    assert len(steps) == 2332
    assert len({step.edge_id for step in steps}) == 1166
    assert all(catalog.get_node(step.from_id).unit != catalog.get_node(step.to_id).unit for step in steps)
    hop = steps[0]
    assert route.find_route(hop.from_id, hop.to_id).steps == (hop,)
    assert route.find_route(hop.to_id, hop.from_id).total_minutes == 5

    story = catalog.get_edge("X-1451198716768890880-1466136160783990784-01")

    def direct(origin, destination, options=None):
        return [step for step in route.get_neighbors(origin, options) if step.to_id == destination]

    assert [step.kind for step in direct(story.from_id, story.to_id)] == ["hub_teleport"]
    unlocked = RouteOptions(unlocked_conditions=frozenset({story.unlock_condition}))
    assert [step.edge_id for step in direct(story.from_id, story.to_id, unlocked)] == [story.edge_id]
    assert [step.kind for step in direct(story.to_id, story.from_id, unlocked)] == ["hub_teleport"]
    assert direct(story.to_id, story.from_id, RouteOptions(
        allow_hub_teleport=False, ignore_unlock_requirements=True,
    )) == []


def test_same_unit_isolated_subregion_uses_intra_unit_hub_fallback(catalogs):
    catalog = catalogs["V1.0"]
    route = RouteService(catalog)
    origin, destination = "1380612319711637504", "1407757647303757824"
    plan = route.find_route(origin, destination)
    assert sum(step.kind == "hub_teleport" for step in plan.steps) == 1
    assert plan.total_minutes >= 5
    assert sum(step.kind == "hub_teleport" for step in plan.steps) == 1
    assert any(step.edge_id.startswith("HUB-INTRA-") and step.world_minutes == 5 for step in plan.steps)
    assert all(catalog.get_node(node_id).unit == "黎那汐塔-七丘" for node_id in plan.node_ids)
    assert not route.can_reach(origin, destination, RouteOptions(allow_hub_teleport=False))


def test_same_unit_fallback_ignores_external_hub_even_with_explicit_cross_unit_edge(catalogs):
    catalog = catalogs["V1.0"]
    route = RouteService(catalog)
    local_hubs = [n.kuro_id for n in catalog.list_hub_nodes() if n.unit == "黎那汐塔-七丘"]
    outside_hub = next(n.kuro_id for n in catalog.list_hub_nodes() if n.unit != "黎那汐塔-七丘")
    origin, destination = local_hubs[:2]
    from kernel.map.models import RouteStep

    route._adjacency = {
        origin: (RouteStep(edge_id="EXPLICIT-CROSS", from_id=origin, to_id=outside_hub,
                           world_minutes=1, kind="explicit", mode=("步行",)),),
        outside_hub: (RouteStep(edge_id="CROSS-HUB", from_id=outside_hub, to_id=destination,
                                world_minutes=5, kind="hub_teleport", mode=("传送",)),),
    }
    plan = route.find_route(origin, destination)
    assert [step.edge_id for step in plan.steps] == [f"HUB-INTRA-{origin}-{destination}"]
    assert plan.total_minutes == 5
    assert all(catalog.get_node(node_id).unit == "黎那汐塔-七丘" for node_id in plan.node_ids)
    assert not route.can_reach(origin, destination, RouteOptions(allow_hub_teleport=False))


@pytest.mark.parametrize(("version", "unit", "origin_id", "destination_id"), [
    ("V1.0", "黎那汐塔-七丘", "1380612319711637504", "1407757647303757824"),
    ("V1.0", "瑝珑-今州", "1255665588491788288", "1255665588403707904"),
    ("V2.0", "瑝珑-今州", "1255665588491788288", "1255665588403707904"),
])
def test_same_unit_routes_do_not_fold_back_via_external_hub(catalogs, version, unit, origin_id, destination_id):
    catalog = catalogs[version]
    route = RouteService(catalog)
    origin, destination = catalog.get_node(origin_id), catalog.get_node(destination_id)
    assert origin is not None and destination is not None
    assert origin.unit == destination.unit == unit
    opts = RouteOptions(allow_hub_teleport=False)
    plan = route.find_route(origin_id, destination_id, opts) if route.can_reach(origin_id, destination_id, opts) else route.find_route(origin_id, destination_id)
    assert not any(step.kind == "hub_teleport" and
                   catalog.get_node(step.from_id).unit != catalog.get_node(step.to_id).unit
                   for step in plan.steps)
    assert all(catalog.get_node(node_id).unit == unit for node_id in plan.node_ids)


def test_routes_use_at_most_one_hub_teleport(catalogs):

    catalog = catalogs["V1.0"]
    route = RouteService(catalog)
    destination = "1255665588403707904"
    for origin in ("1255665588491788288", "1253813533678555136"):
        plan = route.find_route(origin, destination)
        assert plan.total_minutes == (66 if origin == "1255665588491788288" else 74)
        assert not any(step.kind == "hub_teleport" for step in plan.steps)
        assert all(catalog.get_node(node_id).unit == "瑝珑-今州" for node_id in plan.node_ids)


def test_route_rejects_second_hub_teleport_even_with_short_external_walk(catalogs):
    catalog = catalogs["V1.0"]
    route = RouteService(catalog)
    units = {}
    for node in catalog.list_hub_nodes():
        units.setdefault(node.unit, []).append(node.kuro_id)
    same_unit = next(unit for unit, ids in units.items() if len(ids) >= 2)
    outside = [unit for unit in units if unit != same_unit]
    origin, destination = units[same_unit][:2]
    hub_x, hub_y = units[outside[0]][:1][0], units[outside[1]][:1][0]

    def step(edge_id, source, target, minutes, kind):
        from kernel.map.models import RouteStep
        return RouteStep(edge_id=edge_id, from_id=source, to_id=target, world_minutes=minutes,
                         kind=kind, mode=("传送",) if kind == "hub_teleport" else ("步行",))

    route._adjacency = {
        origin: (step("first-hop", origin, hub_x, 5, "hub_teleport"),
                 step("local-road", origin, destination, 30, "explicit")),
        hub_x: (step("short-walk", hub_x, hub_y, 1, "explicit"),),
        hub_y: (step("second-hop", hub_y, destination, 5, "hub_teleport"),),
    }
    plan = route.find_route(origin, destination)
    assert plan.total_minutes == 30
    assert [edge.kind for edge in plan.steps] == ["explicit"]
    assert plan.node_ids == (origin, destination)


@pytest.mark.parametrize("target_unit", ["黎那汐塔-拉古那西部", "黑海岸"])
def test_cross_unit_routes_still_use_one_hub_teleport(catalogs, target_unit):
    catalog = catalogs["V1.0"]
    route = RouteService(catalog)
    origin = next(node.kuro_id for node in catalog.list_hub_nodes() if node.unit == "瑝珑-今州")
    destination = next(node.kuro_id for node in catalog.list_hub_nodes() if node.unit == target_unit)
    plan = route.find_route(origin, destination)
    assert plan.total_minutes == 5
    assert sum(step.kind == "hub_teleport" for step in plan.steps) == 1


def test_direction_and_unlock_filters(catalogs):
    catalog = catalogs["V1.0"]
    route = RouteService(catalog)
    edge = catalog.get_edge("HHA-E-018")
    assert edge.one_way and edge.unlock_condition
    assert edge.edge_id not in {step.edge_id for step in route.get_neighbors(edge.from_id)}
    unlocked = RouteOptions(unlocked_conditions=frozenset({edge.unlock_condition}))
    assert [step.edge_id for step in route.find_route(edge.from_id, edge.to_id, unlocked).steps] == [edge.edge_id]
    assert not route.can_reach(edge.to_id, edge.from_id, unlocked)
    with pytest.raises(RouteNotFoundError):
        route.find_route(edge.to_id, edge.from_id, unlocked)
    assert route.can_reach(edge.from_id, edge.to_id, RouteOptions(ignore_unlock_requirements=True))


def test_explicit_floor_changes_and_pending_edges(catalogs):
    catalog = catalogs["V1.0"]
    route = RouteService(catalog)
    floor_edges = [edge for edge in catalog.list_edges() if edge.kind == "floor_change"]
    assert len(floor_edges) == 26
    edge = catalog.get_edge("JIN-E-104")
    assert catalog.get_node(edge.from_id).level != catalog.get_node(edge.to_id).level
    plan = route.find_route(edge.from_id, edge.to_id)
    assert plan.total_minutes == 3
    assert [(step.kind, step.edge_id) for step in plan.steps] == [("floor_change", edge.edge_id)]
    assert all(step.edge_id != edge.edge_id for step in route.get_neighbors(
        edge.from_id, RouteOptions(allow_floor_change=False),
    ))

    pending = catalog.get_edge("MZDB-E-001")
    for origin, destination in ((pending.from_id, pending.to_id), (pending.to_id, pending.from_id)):
        plan = route.find_route(origin, destination, RouteOptions())
        step, = plan.steps
        assert step.edge_id == pending.edge_id and step.to_id == destination
        assert step.world_minutes == 3 and not step.verified
        assert not route.can_reach(origin, destination, RouteOptions(include_unverified=False))


def test_pending_edges_extend_black_shores_routes_after_story_unlocks(catalogs):
    catalog = catalogs["V1.0"]
    route = RouteService(catalog)
    origin = catalog.find_nodes_by_text("JZC-ZS-01")[0].kuro_id
    targets = [node.kuro_id for node in catalog.list_nodes(region="黑海岸") if not node.is_hub]
    assert len(targets) == 16
    assert not any(route.can_reach(origin, target) for target in targets)

    conditions = frozenset(catalog.get_edge(edge_id).unlock_condition for edge_id in (
        "X-1253820547887378432-1289960196455604224-01", "HHA-E-018", "HHA-E-015",
    ))
    unlocked = RouteOptions(unlocked_conditions=conditions)
    verified_only = RouteOptions(unlocked_conditions=conditions, include_unverified=False)
    assert all(route.can_reach(origin, target, unlocked) for target in targets)
    assert sum(route.can_reach(origin, target, verified_only) for target in targets) == 6


def test_same_beacon_and_unknown_beacon(catalogs):
    catalog = catalogs["V1.0"]
    route = RouteService(catalog)
    node_id = catalog.list_nodes()[0].kuro_id
    plan = route.find_route(node_id, node_id)
    assert plan.total_minutes == 0 and plan.steps == () and plan.node_ids == (node_id,)
    with pytest.raises(UnknownBeaconError, match="unknown-id"):
        route.find_route("unknown-id", "unknown-id")
    with pytest.raises(UnknownBeaconError, match="unknown-id"):
        route.can_reach(node_id, "unknown-id")
    with pytest.raises(UnknownBeaconError, match="unknown-id"):
        route.get_neighbors("unknown-id")


@pytest.mark.asyncio
@pytest.mark.parametrize(("version", "minutes", "eta"), [
    ("V1.0", 43, "2040-04-02T00:33:00+08:00"), ("V2.0", 15, "2040-04-02T00:05:00+08:00"),
])
async def test_instant_travel_hooks_and_clock(catalogs, version, minutes, eta):
    catalog = catalogs[version]
    edge = catalog.get_edge("CE-026")
    hooks = TravelHooks()
    calls = []

    def depart(journey):
        assert journey.status == JourneyStatus.IN_TRANSIT and journey.arrived_at is None
        calls.append("depart")

    async def advance(amount):
        calls.append(amount)

    async def arrive(journey):
        assert journey.status == JourneyStatus.COMPLETED and journey.arrived_at == eta
        calls.append("arrive")

    hooks.on_depart(depart)
    hooks.on_arrive(arrive)
    service = TravelService(RouteService(catalog), hooks=hooks)
    assert isinstance(service.policy, InstantAdvanceTimePolicy)
    result = await service.travel(
        "fixture-actor", edge.from_id, edge.to_id, DEPARTED,
        route_options=RouteOptions(allow_hub_teleport=False), advance_clock=advance,
    )
    journey = result.journey
    assert journey.departed_at == DEPARTED
    assert journey.eta_at == journey.arrived_at == eta
    assert WorldState(world_time_iso=journey.arrived_at).world_time_iso == eta
    assert journey.map_version == journey.route.map_version == version
    assert calls == ["depart", minutes, "arrive"]


@pytest.mark.asyncio
async def test_custom_policy_keeps_journey_in_transit(catalogs):
    catalog = catalogs["V2.0"]
    edge = catalog.get_edge("CE-026")
    hooks = TravelHooks()
    depart, arrive, advance = AsyncMock(), AsyncMock(), AsyncMock()
    hooks.on_depart(depart)
    hooks.on_arrive(arrive)

    class TransitPolicy:
        async def execute(self, journey, *, advance_clock, hooks):
            assert journey.status == JourneyStatus.PENDING
            departing = journey.model_copy(update={"status": JourneyStatus.IN_TRANSIT})
            await hooks.emit_depart(departing)
            return TravelResult(journey=departing)

    service = TravelService(RouteService(catalog), policy=TransitPolicy(), hooks=hooks)
    result = await service.travel("fixture-actor", edge.from_id, edge.to_id, DEPARTED, advance_clock=advance)
    assert result.journey.status == JourneyStatus.IN_TRANSIT
    assert result.journey.arrived_at is None
    assert result.journey.map_version == "V2.0"
    depart.assert_awaited_once_with(result.journey)
    arrive.assert_not_called()
    advance.assert_not_called()


@pytest.mark.asyncio
async def test_failed_clock_prevents_arrival(catalogs):
    catalog = catalogs["V1.0"]
    edge = catalog.get_edge("CE-026")
    hooks = TravelHooks()
    arrive = AsyncMock()
    hooks.on_arrive(arrive)

    def fail(_):
        raise RuntimeError("fixture clock failed")

    service = TravelService(RouteService(catalog), hooks=hooks)
    with pytest.raises(RuntimeError, match="fixture clock failed"):
        await service.travel("fixture-actor", edge.from_id, edge.to_id, DEPARTED, advance_clock=fail)
    arrive.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(("config", "requested", "ready"), [
    ({}, "V1.0", True), ({"map_version": None}, "V1.0", True),
    ({"map_version": "  "}, "V1.0", True), ({"map_version": "V1.0"}, "V1.0", True),
    ({"map_version": "V2.0"}, "V2.0", True), ({"map_version": " v2.0 "}, "V2.0", True),
    ({"map_version": "V9.9"}, "V9.9", False), ({"map_version": " v9.9 "}, "V9.9", False),
])
async def test_plugin_loads_configured_version(config, requested, ready, tmp_path):
    plugin = assembly.SolarisWorldPlugin(config={"auto_start_heartbeat": False, **config}, data_root=tmp_path)
    assert plugin.map_version == requested
    assert plugin.map_status.ready is False
    try:
        await plugin.initialize()
        assert plugin._ready and plugin.db is not None
        assert plugin.map_status.requested_version == requested
        assert plugin.map_status.ready is ready
        if ready:
            assert plugin.map_status.active_version == requested
            assert plugin.map_status.error_message is None
            assert plugin.map_status.schema_version == "v3"
            assert (plugin.map_status.node_count, plugin.map_status.edge_count) == (321, 411)
            assert plugin.map_catalog.version == plugin.route_service.map_version == requested
            assert plugin.travel_service.route_service is plugin.route_service
        else:
            assert requested in plugin.map_status.error_message
            assert plugin.map_status.active_version is None
            assert plugin.map_catalog is plugin.route_service is plugin.travel_service is None
            record, = plugin.world_logger.query_logs(level="ERROR", module="plugin_shell")["items"]
            assert record["event"] == "map.load.failed"
            assert record["detail"]["error_message"] == plugin.map_status.error_message
    finally:
        await plugin.terminate()

    assert not plugin.map_status.ready and plugin.map_status.active_version is None
    assert plugin.map_catalog is plugin.route_service is plugin.travel_service is None


@pytest.mark.asyncio
async def test_plugin_with_damaged_map_keeps_other_services_available(tmp_path, maps_copy, monkeypatch):
    path = maps_copy / "V2.0/master.json"
    data = path.read_bytes()
    path.write_bytes(b"[" + data[1:])

    def use_copy(version, _):
        return load_map_catalog(version, maps_copy)

    monkeypatch.setattr(assembly, "load_map_catalog", use_copy)
    plugin = assembly.SolarisWorldPlugin(
        config={"map_version": "V2.0", "auto_start_heartbeat": False}, data_root=tmp_path / "data",
    )
    try:
        await plugin.initialize()
        assert plugin._ready and (await plugin.db.get_world_state()).world_time_iso
        assert not plugin.map_status.ready and plugin.map_status.active_version is None
        assert plugin.map_status.requested_version == "V2.0"
        assert "V2.0/master.json SHA-256" in plugin.map_status.error_message
        assert plugin.map_catalog is plugin.route_service is plugin.travel_service is None
        assert plugin.registry.get_modules()
        record, = plugin.world_logger.query_logs(level="ERROR", module="plugin_shell")["items"]
        assert record["event"] == "map.load.failed"
        assert record["detail"]["error_message"] == plugin.map_status.error_message
    finally:
        await plugin.terminate()
