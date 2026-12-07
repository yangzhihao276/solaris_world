"""P4 地图服务经插件启动、控制台、导演和正式结算的回归。"""

import json
import shutil
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kernel.contracts import PLAYER_ID, WorldMediaRequestedPayload
from kernel.database import DatabaseError
from kernel.map import JourneyStatus, load_map_catalog
from kernel.models import ChannelBinding, NpcMovementFeedback, WorldEvent
from main import SolarisWorldPlugin
from tools import export_map


MAPS = Path(__file__).resolve().parents[1] / "maps"
STAMP = "2040-04-01T23:50:00+08:00"
HUB = "1255665588491788288"
WATERFRONT = "1253813533603057664"
SESSION = "fixture:FriendMessage:p4"
pytestmark = pytest.mark.asyncio


@asynccontextmanager
async def world(path, version="V1.0", **kwargs):
    plugin = SolarisWorldPlugin(
        config={"auto_start_heartbeat": False, "map_version": version}, data_root=path, **kwargs,
    )
    try:
        await plugin.initialize()
        yield plugin
    finally:
        await plugin.terminate()


async def module_route(plugin, namespace, path, body):
    module = plugin.registry.get_module_by_namespace(namespace)
    spec = next(spec for spec in module.web_routes() if spec.path == path)
    return await plugin.console.dispatch_module_route(namespace, spec, body=body)


async def move_player(plugin, destination):
    return await plugin.console.dispatch("POST", "console/player/move", body={"location_id": destination})


@pytest.mark.parametrize(("version", "minutes"), [("V1.0", 37), ("V2.0", 15)])
async def test_player_move_previews_and_persists_versioned_shortest_route(tmp_path, version, minutes):
    async with world(tmp_path, version) as plugin:
        db = plugin.db
        assert db.route_service is plugin.route_service
        assert db.travel_service is plugin.travel_service
        assert db.map_catalog is plugin.map_catalog and db.map_status is plugin.map_status
        edge = plugin.map_catalog.get_edge("CE-026")
        await db.update_world_state({"world_time_iso": STAMP, "player_location_id": edge.from_id})
        calls = []

        async def observe(journey):
            assert await db.get_journey(journey.journey_id) is not None
            calls.append(journey.status)

        plugin.travel_service.hooks.on_depart(observe)
        plugin.travel_service.hooks.on_arrive(observe)
        for endpoint in ("bootstrap", "status", "map/catalog"):
            code, dto = await plugin.console.dispatch("GET", f"console/{endpoint}")
            assert code == 200
            assert dto["map_status"] == plugin.map_status.model_dump(mode="json")
            assert dto["supported_versions"] == ["V1.0", "V2.0"]
        assert len(dto["beacons"]) == 321 and dto["places"] and dto["placement"]["scenes"]
        code, route = await plugin.console.dispatch("GET", "console/map/route", query={
            "origin_id": edge.from_id, "destination_id": edge.to_id,
        })
        assert code == 200 and route["total_minutes"] == minutes
        assert route["uses_hub_teleport"] is (version == "V1.0")
        assert route["cross_region"] and route["steps"]
        code, result = await move_player(plugin, edge.to_id)
        assert code == 200, result
        arrival = (datetime.fromisoformat(STAMP) + timedelta(minutes=minutes)).isoformat()
        assert result["world_state"]["player_location_id"] == edge.to_id
        assert result["world_time"] == result["world_state"]["world_time_iso"] == arrival
        assert (result["total_minutes"], result["map_version"], result["steps"]) == (minutes, version, route["steps"])

        def read(conn):
            return dict(conn.execute("SELECT * FROM journeys WHERE journey_id=?", (result["journey_id"],)).fetchone())

        stored = await db._run(read)
        assert stored["map_version"] == version and stored["total_minutes"] == minutes
        assert stored["status"] == JourneyStatus.COMPLETED
        assert (stored["departed_at"], stored["eta_at"], stored["arrived_at"]) == (STAMP, arrival, arrival)
        assert json.loads(stored["route_json"])["steps"] == route["steps"]
        assert calls == [JourneyStatus.IN_TRANSIT, JourneyStatus.COMPLETED]
        code, same = await move_player(plugin, edge.to_id)
        assert (code, same["total_minutes"], same["steps"], same["journey_id"], same["world_time"]) == (
            200, 0, [], None, arrival,
        )
        assert len(await db.query_journeys(PLAYER_ID)) == 1 and len(calls) == 2


async def test_failed_player_moves_leave_position_clock_history_and_hooks_intact(tmp_path):
    async with world(tmp_path) as plugin:
        db = plugin.db
        locked = plugin.map_catalog.get_edge("HHA-E-018")
        await db.update_world_state({"world_time_iso": STAMP, "player_location_id": locked.to_id})
        depart = AsyncMock()
        plugin.travel_service.hooks.on_depart(depart)
        unchanged = await db.get_world_state()
        code, error = await move_player(plugin, locked.from_id)
        assert (code, error["code"]) == (409, "ROUTE_UNREACHABLE")
        code, error = await move_player(plugin, "unknown")
        assert (code, error["code"]) == (404, "LOCATION_NOT_FOUND")
        assert await db.get_world_state() == unchanged
        assert not await db.query_journeys(PLAYER_ID)

        await db.update_world_state({"player_location_id": HUB})
        unchanged = await db.get_world_state()
        await db._run(lambda conn: conn.execute(
            "CREATE TEMP TRIGGER reject_journey BEFORE INSERT ON journeys "
            "BEGIN SELECT RAISE(ABORT, 'fixture journey failure'); END"
        ))
        code, error = await move_player(plugin, WATERFRONT)
        assert (code, error["code"]) == (500, "INTERNAL_ERROR")
        assert await db.get_world_state() == unchanged
        assert not await db.query_journeys(PLAYER_ID)
        depart.assert_not_awaited()


@pytest.mark.parametrize("damage", [False, True])
async def test_unavailable_map_refuses_routes_on_a_previously_seeded_world(tmp_path, damage):
    async with world(tmp_path / "data") as plugin:
        initial = await plugin.db.get_world_state()
        await plugin.db.save_channel_bindings("rio", [ChannelBinding(bound_session_umo=SESSION)])

    maps_root = MAPS
    if damage:
        maps_root = tmp_path / "maps"
        shutil.copytree(MAPS, maps_root, ignore=shutil.ignore_patterns("tiles", "overlays"))
        (maps_root / "V2.0/master.json").write_text("damaged", encoding="utf-8")
    version = "V2.0" if damage else "V99.0"
    async with world(tmp_path / "data", version, maps_root=maps_root) as plugin:
        assert plugin.route_service is plugin.travel_service is None
        for endpoint in ("bootstrap", "status"):
            code, dto = await plugin.console.dispatch("GET", f"console/{endpoint}")
            assert code == 200 and dto["supported_versions"] == ["V1.0", "V2.0"]
            assert not dto["map_status"]["ready"] and dto["map_status"]["active_version"] is None
            assert dto["map_status"]["requested_version"] == version and dto["map_status"]["error_message"]
        code, error = await plugin.console.dispatch("GET", "console/map/route", query={
            "origin_id": HUB, "destination_id": WATERFRONT,
        })
        assert (code, error["code"]) == (503, "MAP_UNAVAILABLE")
        code, error = await move_player(plugin, HUB)
        assert (code, error["code"]) == (503, "MAP_UNAVAILABLE")
        code, error = await module_route(plugin, "director", "tick", {})
        assert (code, error["code"]) == (503, "MAP_UNAVAILABLE")
        code, error = await plugin.console.dispatch("GET", "console/map/catalog")
        assert (code, error["code"]) == (503, "MAP_UNAVAILABLE")
        chat = plugin.registry.get_module_by_namespace("chat_bridge")
        role = await plugin.db.get_character("rio")
        reply = await chat.ground_location_reply("rio", role.channel_bindings[0], "你现在在哪里？", "", final=True)
        assert "地图暂不可用" in reply
        assert await plugin.db.get_world_state() == initial
        assert not await plugin.db.query_journeys(PLAYER_ID)


@pytest.mark.parametrize(("case", "minutes"), [
    ("locked", None), ("one_way", 5), ("reverse", None), ("hub", 5), ("floor", 3),
])
async def test_director_candidate_and_event_settlement_use_same_routes(tmp_path, monkeypatch, case, minutes):
    async with world(tmp_path) as plugin:
        catalog, db = plugin.map_catalog, plugin.db
        if case == "hub":
            origin = HUB
            destination = next(hub.kuro_id for hub in catalog.list_hub_nodes() if hub.unit != catalog.get_node(HUB).unit)
        else:
            edge = catalog.get_edge("JIN-E-104" if case == "floor" else "HHA-E-018")
            origin, destination = (edge.to_id, edge.from_id) if case == "reverse" else (edge.from_id, edge.to_id)
            if case in {"one_way", "reverse"}:
                await db.update_world_state({"ext": {"world_map": {"story": {
                    "unlocked_conditions": [edge.unlock_condition],
                }}}})

        actor = await db.save_character({"id": "rio", "current_location_id": origin})
        await db.save_channel_bindings(actor.id, [ChannelBinding(bound_session_umo=SESSION)])
        assert await db.commit_idle_feedback(actor.id, SESSION, {
            "last_message_count": 2, "last_message_hash": "fixture", "last_summarized_at_iso": STAMP,
        }, npc_movement=NpcMovementFeedback(
            kind="accept", destination_location_id=destination, source_message_hash="a" * 64,
        ))
        scene = catalog.get_node(destination)
        move = {"character_id": actor.id, "from_location_id": origin, "to_location_id": destination}
        state = await db.get_world_state()
        frames = []

        async def model(_purpose, prompt, schema, *, phase, **_options):
            context = json.JSONDecoder().raw_decode(prompt)[0]
            if phase == "frame":
                frames.append(context)
                value = {
                    "theme": "检查路径", "region_id": scene.unit, "location_id": destination,
                    "participants": [actor.id], "planned_moves": [move],
                }
            elif phase == "play":
                value = {"dialogue": "等我检查这条道路。"}
            else:
                value = {"title": "巡查", "summary": "角色检查道路。", "category": "daily"}
            return SimpleNamespace(value=schema.model_validate(value, strict=True), trace={"latency_ms": 0, "attempts": []})

        monkeypatch.setattr(plugin.llm_router, "call_json", model)
        director = plugin.registry.get_module_by_namespace("director")
        if minutes is None:
            with pytest.raises(DatabaseError, match="角色移动") as error:
                await director.run_tick()
            assert error.value.code == "UNREACHABLE_SCENE"
            event = WorldEvent(
                id="rejected", tick_id=state.tick_count + 1, world_time_iso=state.world_time_iso, region_id=scene.unit,
                location_id=destination, title="巡查", summary="角色准备巡查。", category="daily", participants=[actor.id],
            )
            with pytest.raises(DatabaseError) as rejected:
                await db.commit_event_with_moves(event, [move])
            assert rejected.value.code == "ROUTE_UNREACHABLE"
            assert not await db.query_recent_events()
            assert not await db.query_journeys(actor.id)
        else:
            result = await director.run_tick()
            assert result.event.planned_moves == [move]
            journey, = await db.query_journeys(actor.id)
            assert journey.route.total_minutes == minutes and journey.status == JourneyStatus.COMPLETED
            assert (journey.origin_id, journey.destination_id) == (origin, destination)
            assert datetime.fromisoformat(journey.arrived_at) == datetime.fromisoformat(state.world_time_iso)
            assert datetime.fromisoformat(journey.eta_at) - datetime.fromisoformat(journey.departed_at) == timedelta(minutes=minutes)
            assert (await db.get_character(actor.id)).current_location_id == destination
            assert frames[0]["pending_npc_route_minutes"] == {actor.id: minutes}
        assert frames[0].get("pending_npc_moves", []) == ([move] if minutes is not None else [])
        assert (await db.get_world_state()).world_time_iso == state.world_time_iso


async def test_chat_resolves_beacons_and_visual_prompt_uses_source_geography(tmp_path):
    async with world(tmp_path) as plugin:
        chat = plugin.registry.get_module_by_namespace("chat_bridge")
        visual = plugin.registry.get_module_by_namespace("visual_nai")
        beacon = plugin.map_catalog.get_node(WATERFRONT)
        binding = ChannelBinding(bound_session_umo=SESSION)
        await plugin.db.save_channel_bindings("rio", [binding])
        for alias in (WATERFRONT, beacon.id.lower(), "今州城·东北水岸平台", "东北水岸平台"):
            matches = (await chat.lookup_places(alias))["beacons"]
            assert [node["kuro_id"] for node in matches] == [WATERFRONT]
            corrected = await chat.ground_location_reply(
                "rio", binding, f"你到{alias}了吗？", f"我已经到{alias}了。", final=True,
            )
            assert "城区主中枢" in corrected and alias not in corrected
        assert (await chat.lookup_places(beacon.unit))["beacons"]
        assert (await chat.lookup_places("今州城"))["places"]
        assert await chat.travel_minutes(HUB, WATERFRONT) == plugin.route_service.find_route(HUB, WATERFRONT).total_minutes
        prompt = await visual.preview_prompt(WorldMediaRequestedPayload(
            character_id="jinhsi", event_id="fixture-picture", media_type="image", scene_hint="", trace_id="p4",
            dry_run=True,
        ))
        for value in (beacon.unit, beacon.layer, beacon.location_description, f"类型 {beacon.gravity_type}"):
            assert value in prompt


async def test_pack_edits_and_compiler_approval_protect_map_source(tmp_path):
    async with world(tmp_path) as plugin:
        db = plugin.db
        view = await db.read_console_state()
        node = next(node for node in view["locations"] if node.id not in {
            view["world_state"].player_location_id, view["player_profile"].home_location_id,
            *(role.current_location_id for role in view["characters"]),
        })
        for path, body in (
            ("location/delete", {"location_id": node.id}),
            ("location/save", {"id": node.id, "kuro_id": "altered"}),
            ("location/save", {"id": node.id, "x": (node.x + 1) % 100}),
            ("location/save", {"id": node.id, "region_id": "elsewhere"}),
            ("location/save", {"id": node.id, "ext": {"base_map": "elsewhere"}}),
            ("region/save", {"id": node.region_id, "background_image_url": "https://example.invalid/map.png"}),
        ):
            code, error = await module_route(plugin, "world_packs", path, body)
            assert (code, error["code"]) == (409, "MAP_SOURCE_READ_ONLY"), error

        assert (await module_route(plugin, "world_packs", "location/save", {
            "id": node.id, "ext": {"aliases": ["剧情中的别名"]},
        }))[0] == 200
        await db.save_compiler_draft({
            "id": "geo-source", "draft_type": "region", "source_type": "video_text", "status": "pending",
            "target_id": node.region_id, "payload": {"id": node.region_id, "name": node.region_id},
            "source_summary": "核对地图", "warnings": [], "created_at_iso": STAMP, "updated_at_iso": STAMP,
        })
        for changes in ({"x": (node.x + 1) % 100}, {"region_id": "elsewhere"}, {"kuro_id": "altered"}, {"base_map": "new"}):
            code, error = await module_route(plugin, "content_compiler", "commit", {
                "draft_id": "geo-source", "patched_payload": {"locations": [{"id": node.id, **changes}]},
            })
            assert (code, error["code"]) == (409, "MAP_SOURCE_READ_ONLY"), error
        code, error = await module_route(plugin, "content_compiler", "commit", {
            "draft_id": "geo-source", "patched_payload": {"locations": []},
        })
        assert (code, error["code"]) == (409, "MAP_SOURCE_READ_ONLY")
        assert (await module_route(plugin, "content_compiler", "commit", {
            "draft_id": "geo-source", "patched_payload": {"locations": [{"id": node.id, "atmosphere": "剧情氛围"}]},
        }))[0] == 200
        updated = next(item for item in (await db.read_console_state())["locations"] if item.id == node.id)
        assert updated.model_dump() == node.model_dump() | {
            "atmosphere": "剧情氛围", "ext": {"aliases": ["剧情中的别名"]}, "locked_fields": ["ext"],
        }


def future_source(root):
    shared = root / "拼接定稿"
    shutil.copytree(MAPS / "shared", shared)
    (shared / "places.json").rename(shared / "地名.json")
    for version in ("V1.0", "V2.0", "V3.0"):
        source = MAPS / (version if version != "V3.0" else "V2.0")
        directory = root / version
        directory.mkdir()
        master = json.loads((source / "master.json").read_bytes())
        config = json.loads((source / "travel_config.json").read_bytes())
        config["version"] = version
        if version == "V3.0":
            original = next(node for node in master["nodes"] if node["kuro_id"] == WATERFRONT)
            new_unit = "测试新分区"
            new_node = original | {
                "id": "V3-P4-01", "kuro_id": "p4-new-beacon", "region": new_unit, "unit": new_unit,
                "note": "新渡口", "location_description": "位于新分区的渡口旁。",
            }
            master["nodes"].append(new_node)
            edge = master["edges"][0] | {
                "id": "V3-P4-E01", "from": original["id"], "to": new_node["id"], "direction": "双向",
                "units": [original["unit"], new_unit], "cross_unit": True, "cross_region": True,
                "mode": ["步行"], "unlock_condition": "", "world_minutes": 9,
            }
            master["edges"].append(edge)
            master["metadata"]["units"].append(new_unit)
            master["metadata"]["regions"].append(new_unit)
            master["metadata"]["total_nodes"] += 1
            master["metadata"]["total_cs02"] += 1
            master["metadata"]["total_edges"] += 1
        for name, payload in (("总表.json", master), (f"travel_config_{version}.json", config)):
            (directory / name).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


async def test_exporter_discovers_extended_v3_and_plugin_loads_it(tmp_path):
    source, output = tmp_path / "source", tmp_path / "maps"
    future_source(source)
    assert export_map.main(["--source", str(source), "--output", str(output)]) == 0
    metadata = json.loads((output / "manifest.json").read_bytes())
    assert metadata["supported_versions"] == ["V1.0", "V2.0", "V3.0"]
    assert [(row["node_count"], row["edge_count"], row["region_count"])
            for row in metadata["versions"].values()] == [(321, 411, 12), (321, 411, 12), (322, 412, 13)]
    with pytest.raises(export_map.ExportError, match="different kuro_id sets"):
        export_map.export_map(source, tmp_path / "strict", check_only=True, strict_same_topology=True)
    export_map.export_map(source, tmp_path / "selected", check_only=True,
                          versions=["v2.0", "V1.0"], strict_same_topology=True)
    assert load_map_catalog(" v3.0 ", output).get_node("p4-new-beacon").unit == "测试新分区"
    async with world(tmp_path / "data", " v3.0 ", maps_root=output) as plugin:
        assert plugin.map_status.ready and plugin.map_status.active_version == "V3.0"
        assert plugin.supported_versions == ("V1.0", "V2.0", "V3.0")
        assert plugin.map_catalog.node_count == 322
        assert (await plugin.console.preview_route(WATERFRONT, "p4-new-beacon"))["total_minutes"] == 9
        assert "p4-new-beacon" in {node.id for node in (await plugin.db.read_console_state())["locations"]}
