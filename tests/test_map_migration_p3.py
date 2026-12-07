"""信标地图的启动、旧档重建、行程和后续版本同步。"""

import json
import shutil
import zlib
from hashlib import sha256
from pathlib import Path

import pytest
import pytest_asyncio

import main as assembly
from kernel.database import DatabaseError, DatabaseStorageError, WorldDatabase
from kernel.map import JourneyStatus, load_map_catalog
from kernel.models import (
    DEFAULT_LOCATION_ID, PLAYER_ID, ChannelBinding, CharacterProfile, LocationNode,
    PlayerProfile, PlayerTodo, RegionPack, SecretDiary, StoryArc, VisualProfile, WorldEvent,
)


ROOT = Path(__file__).resolve().parents[1]
HUB = "1255665588491788288"
WATERFRONT = "1253813533603057664"
HOME = "1253813533678555136"
BLACK_SHORES_HUB = "1440316870" "595473408"
OLD_REGION = "jinzhou"
OLD_HOME = "jinzhou" "_safehouse"
OLD_BEACON = "jinzhou" "_beacon"
OLD_MEMORY = "legacy-worldline-memory"
OLD_SESSION = "fixture:FriendMessage:legacy-session"
STAMP = "2040-01-01T08:00:00+08:00"


def plugin_at(path, **config):
    return assembly.SolarisWorldPlugin(
        data_root=path, config={"auto_start_heartbeat": False, **config},
    )


@pytest_asyncio.fixture
async def plugin(tmp_path):
    instance = plugin_at(tmp_path)
    try:
        await instance.initialize()
        yield instance
    finally:
        await instance.terminate()


@pytest.mark.asyncio
async def test_starter_world_matches_catalog_and_story_anchors(plugin):
    catalog = plugin.map_catalog
    world = await plugin.db.read_console_state()
    regions = {region.id for region in world["regions"]}
    locations = {node.id: node for node in world["locations"]}
    beacons = {beacon.kuro_id: beacon for beacon in catalog.list_nodes()}
    assert len(regions) == 12 and regions == {region.unit for region in catalog.list_regions()}
    assert len(locations) == 321 and locations.keys() == beacons.keys()
    assert len({node.name for node in locations.values()}) == len(locations)
    for key, node in locations.items():
        assert node.region_id == beacons[key].unit
        assert node.neighbors == [step.to_id for step in plugin.route_service.get_neighbors(key)]
        if beacons[key].is_hub:
            assert node.node_type == "hub"

    characters = {row.id: row.current_location_id for row in world["characters"]}
    assert characters == {
        "rio": HUB, "sanhua": HUB, "jinhsi": WATERFRONT, "changli": "1253812273782231040",
        "yangyang": "1253821077" "007216640", "yinlin": HOME,
    }
    assert locations.keys() >= set(characters.values())
    assert world["world_state"].player_location_id == world["player_profile"].home_location_id == DEFAULT_LOCATION_ID == HOME
    for key in (HUB, WATERFRONT, HOME):
        assert beacons[key].layer == "今州城（城区）"
    assert locations[HOME].node_type == "safehouse" and locations[HOME].danger_level == 0
    assert beacons[BLACK_SHORES_HUB].unit == "黑海岸" and beacons[BLACK_SHORES_HUB].region == "时隙废都"
    assert beacons[BLACK_SHORES_HUB].is_hub
    arc, = world["active_arcs"]
    assert arc.ext["world_map"]["location_ids"] == {
        "signal_origin": HUB, "player_receiver": HOME,
        "patrol_observation": characters["yangyang"], "clock_reference": BLACK_SHORES_HUB,
    }
    assert "时隙废都中枢信标" in arc.next_foreshadowing
    metadata = await plugin.db.get_module_value("world_map", "catalog")
    assert (metadata["map_format"], metadata["map_version"]) == ("beacon_v3", "V1.0")


@pytest.mark.asyncio
async def test_journey_records_and_snapshot_rollback(plugin):
    db = plugin.db
    completed = (await plugin.travel_service.travel(PLAYER_ID, HOME, HUB, STAMP)).journey
    pending = completed.model_copy(update={
        "journey_id": "pending-trip", "arrived_at": None, "status": JourneyStatus.IN_TRANSIT,
    })
    assert await db.record_journey(completed) == completed
    assert await db.record_journey(pending) == pending
    assert await db.get_journey(completed.journey_id) == completed
    assert await db.query_journeys(PLAYER_ID, status=JourneyStatus.IN_TRANSIT) == [pending]
    assert await db.query_journeys(PLAYER_ID, status=JourneyStatus.COMPLETED) == [completed]
    snapshot = await db.create_snapshot("出发后")
    arrived = pending.model_copy(update={"status": JourneyStatus.COMPLETED, "arrived_at": pending.eta_at})
    await db.record_journey(arrived)
    assert await db.get_journey(pending.journey_id) == arrived
    await db.rollback_snapshot(snapshot["id"])
    assert await db.get_journey(pending.journey_id) == pending


async def build_legacy_world(root, migrations):
    migrations.mkdir()
    for path in (ROOT / "kernel/migrations").glob("00[12]_*.sql"):
        shutil.copyfile(path, migrations / path.name)
    db = WorldDatabase(root, migrations_dir=migrations)
    try:
        await db.initialize()
        await db.save_region(RegionPack(id=OLD_REGION, name="旧样例", locations=[
            LocationNode(id=key, region_id=OLD_REGION, name=key, atmosphere="测试", node_type="beacon")
            for key in (OLD_HOME, OLD_BEACON)
        ]))
        await db.save_player_profile(PlayerProfile(name=OLD_MEMORY, home_location_id=OLD_HOME))
        await db.update_world_state({"tick_count": 89, "player_location_id": OLD_BEACON})
        await db.save_character(CharacterProfile(
            id="jinhsi", name="今汐", personality="测试", visual=VisualProfile(danbooru_name_hint="今汐"),
            current_location_id=OLD_BEACON, world_knowledge=[OLD_MEMORY],
            channel_bindings=[ChannelBinding(bound_session_umo=OLD_SESSION)],
            locked_fields=["world_knowledge"],
        ))
        await db.save_relation_manual("jinhsi", PLAYER_ID, latest_impression=OLD_MEMORY)
        await db.commit_event_with_moves(WorldEvent(
            id="legacy-event", tick_id=89, world_time_iso=STAMP, region_id=OLD_REGION,
            location_id=OLD_BEACON, category="prologue", title="旧事件", summary=OLD_MEMORY,
            participants=["jinhsi"], mini_scene=[{
                "speaker_id": "jinhsi", "speaker_name": "今汐", "action": "回忆", "dialogue": OLD_MEMORY,
            }],
        ))
        world_date = STAMP[:10]
        await db.save_daily_summary(world_date, OLD_MEMORY)
        await db.save_secret_diary(SecretDiary(
            id="legacy-diary", character_id="jinhsi", world_date=world_date,
            title="旧日记", content=OLD_MEMORY, created_at=STAMP,
        ))
        await db.save_story_arc(StoryArc(
            id="legacy-arc", title="旧暗线", premise=OLD_MEMORY, status="active",
            next_foreshadowing=OLD_MEMORY, ext={"facts": [OLD_MEMORY]},
        ))
        await db.save_todo(PlayerTodo(
            id="legacy-todo", character_id="jinhsi", content=OLD_MEMORY, created_at=STAMP,
        ))
        await db.save_compiler_draft({
            "id": "legacy-draft", "draft_type": "character", "source_type": "text",
            "status": "pending", "target_id": "jinhsi", "payload": {"world_knowledge": [OLD_MEMORY]},
            "source_summary": OLD_MEMORY, "warnings": [], "created_at_iso": STAMP, "updated_at_iso": STAMP,
        })
        await db.record_proactive_log("jinhsi", event_id="legacy-event", summary=OLD_MEMORY)
        await db.set_module_value("mod_chat_bridge", f"idle_watermark:jinhsi:{OLD_SESSION}", {
            "last_message_count": 2, "last_message_hash": sha256(OLD_MEMORY.encode()).hexdigest(),
            "last_summarized_at_iso": STAMP,
        })

        def insert_legacy_rows(conn, _):
            conn.execute(
                "INSERT INTO npc_movement_intents (character_id, destination_location_id, "
                "source_session_hash, source_message_hash, created_at, status) VALUES (?, ?, ?, ?, ?, 'pending')",
                ("jinhsi", OLD_HOME, sha256(OLD_SESSION.encode()).hexdigest(),
                 sha256(OLD_MEMORY.encode()).hexdigest(), STAMP),
            )
            conn.execute("INSERT INTO snapshots VALUES (?, ?, 0, ?, ?, 89, 'zlib', 1, ?)", (
                "legacy", "旧快照", STAMP, STAMP, zlib.compress(json.dumps({"memory": OLD_MEMORY}).encode()),
            ))

        await db._write(insert_legacy_rows)
    finally:
        await db.close()


async def read_sqlite_tables(db):
    def read(conn):
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_schema WHERE type='table'")]
        return {table: {tuple(row) for row in conn.execute(f'SELECT * FROM "{table}"')} for table in tables}

    return await db._run(read)


@pytest.mark.parametrize("fail_first_boot", [False, True])
@pytest.mark.asyncio
async def test_legacy_world_is_rebuilt_within_one_transaction(tmp_path, fail_first_boot):
    first = plugin_at(tmp_path)
    await build_legacy_world(first.data_dir, tmp_path / "legacy-schema")
    db_file = first.data_dir / "world.db"
    inode = db_file.stat().st_ino
    db = WorldDatabase(first.data_dir)
    try:
        await db.initialize()
        # 003 新增行程表。播种前也写入一笔带旧地点的行程，覆盖这张无外键的历史表。
        await db._write(lambda conn, _: conn.execute(
            "INSERT INTO journeys (journey_id, actor_id, origin_id, destination_id, map_version, "
            "route_json, total_minutes, departed_at, eta_at, status, created_at) "
            "VALUES (?, ?, ?, ?, 'legacy', '[]', 5, ?, ?, 'in_transit', ?)",
            ("legacy-journey", PLAYER_ID, OLD_HOME, OLD_BEACON, STAMP, "2040-01-01T08:05:00+08:00", STAMP),
        ))
        legacy_rows = await read_sqlite_tables(db)
        assert not {table for table, rows in legacy_rows.items() if not rows}
        assert legacy_rows["sqlite_sequence"] == {("proactive_logs", 1)}
        if fail_first_boot:
            await db._write(lambda conn, _: conn.execute(
                "CREATE TRIGGER fail_seed BEFORE INSERT ON relations BEGIN SELECT RAISE(ABORT,'fixture'); END"
            ))
    finally:
        await db.close()

    if fail_first_boot:
        with pytest.raises(DatabaseStorageError):
            await first.initialize()
        db = WorldDatabase(first.data_dir)
        try:
            await db.initialize()
            assert await read_sqlite_tables(db) == legacy_rows
            await db._write(lambda conn, _: conn.execute("DROP TRIGGER fail_seed"))
        finally:
            await db.close()
        first = plugin_at(tmp_path)

    try:
        await first.initialize()
        db = first.db
        state = await db.read_console_state()
        assert db_file.stat().st_ino == inode
        assert state["world_state"].tick_count == 0 and state["world_state"].player_location_id == HOME
        assert not state["world_state"].prologue_completed
        assert state["player_profile"].home_location_id == HOME
        assert len(state["locations"]) == 321 and {OLD_HOME, OLD_BEACON}.isdisjoint(node.id for node in state["locations"])

        rebuilt_rows = await read_sqlite_tables(db)
        reseeded_tables = {
            "world_state", "player_profile", "regions", "locations",
            "characters", "relations", "story_arcs", "module_kv",
        }
        assert rebuilt_rows.keys() == legacy_rows.keys()
        assert rebuilt_rows["schema_migrations"] == legacy_rows["schema_migrations"]
        assert {table for table, rows in rebuilt_rows.items() if rows} == reseeded_tables | {"schema_migrations"}
        for table in reseeded_tables:
            assert legacy_rows[table].isdisjoint(rebuilt_rows[table]), table
            assert all(
                OLD_MEMORY not in value and OLD_SESSION not in value
                for row in rebuilt_rows[table] for value in row if isinstance(value, str)
            ), table
        assert await db.get_module_value("mod_chat_bridge", f"idle_watermark:jinhsi:{OLD_SESSION}") is None
        logs = first.world_logger.query_logs(level="WARNING")["items"]
        assert [row["event"] for row in logs].count("world_packs.legacy_map_reset") == 1
    finally:
        await first.terminate()


@pytest.mark.parametrize("fault", ["old_format", "missing_identity", "invalid_location"])
@pytest.mark.asyncio
async def test_incompatible_snapshot_is_rejected_before_backup(plugin, fault):
    db = plugin.db
    snapshot = await db.create_snapshot("故障快照")
    key = snapshot["id"]

    def damage(conn, _):
        row = conn.execute("SELECT payload_blob FROM snapshots WHERE id=?", (key,)).fetchone()
        payload = json.loads(zlib.decompress(row[0]))
        version = 2
        if fault == "old_format":
            version = 1
            payload = payload["tables"]
        elif fault == "missing_identity":
            payload["map"] = None
        else:
            payload["tables"]["world_state"][0]["data_json"]["player_location_id"] = "missing-beacon"
        conn.execute("UPDATE snapshots SET payload_format_version=?, payload_blob=? WHERE id=?",
                     (version, zlib.compress(json.dumps(payload).encode("utf-8")), key))

    await db._write(damage)
    with pytest.raises(DatabaseError) as caught:
        await db.rollback_snapshot(key)
    assert caught.value.status_code == 400
    assert await db.list_snapshots() == [snapshot]
    assert (await db.get_world_state()).player_location_id == HOME


def write_future_map(root):
    """从正式导出构造清单认可的未来版本，增加分区并替换一个信标。"""
    source = ROOT / "maps"
    shutil.copytree(source / "shared", root / "shared", ignore=shutil.ignore_patterns("tiles", "overlays"))
    manifest = json.loads((source / "manifest.json").read_bytes())
    master = json.loads((source / "V1.0/master.json").read_bytes())
    config = json.loads((source / "V1.0/travel_config.json").read_bytes())
    version, region, beacon_id = "V3.0", "测试新分区", "1800000000" "000000001"
    retired = next(node for node in master["nodes"] if node["kuro_id"] == WATERFRONT)
    new_node = retired | {
        "id": "NEW-XX-01", "kuro_id": beacon_id, "region": region, "unit": region,
        "note": "新分区渡口", "location_description": "位于新分区的渡口旁。",
    }
    hub = next(node for node in master["nodes"] if node["kuro_id"] == HUB)
    hub["pct_x"] += 1
    extra = new_node | {
        "id": "NEW-XX-02", "kuro_id": "1800000000" "000000002", "note": "新分区桥头",
    }
    master["nodes"] = [node for node in master["nodes"] if node != retired] + [new_node, extra]
    master["edges"] = [edge for edge in master["edges"] if retired["id"] not in (edge["from"], edge["to"])]
    master["metadata"]["units"].append(region)
    master["metadata"]["regions"].append(region)
    master["metadata"]["total_nodes"] = len(master["nodes"])
    master["metadata"]["total_cs02"] += 1
    master["metadata"]["total_edges"] = len(master["edges"])
    config["version"] = version
    manifest["supported_versions"].append(version)
    info = dict(
        manifest["versions"]["V1.0"], node_count=len(master["nodes"]), edge_count=len(master["edges"]), files={},
    )
    manifest["versions"][version] = info
    (root / version).mkdir()
    for name, data in (("master.json", master), ("travel_config.json", config)):
        path = f"{version}/{name}"
        contents = json.dumps(data, ensure_ascii=False).encode()
        (root / path).write_bytes(contents)
        info["files"][name] = {"path": path, "size": len(contents), "sha256": sha256(contents).hexdigest()}
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return region, beacon_id


@pytest.mark.asyncio
async def test_future_catalog_sync_retires_locations_without_losing_story(plugin, tmp_path):
    db = plugin.db
    packs = plugin.registry.get_module_by_namespace("world_packs")
    await db.update_world_state({"tick_count": 19, "prologue_completed": True, "player_location_id": WATERFRONT})
    await db.save_player_profile(PlayerProfile(name="续档玩家", home_location_id=WATERFRONT))
    role = await db.get_character("jinhsi")
    await db.save_character(role.model_copy(update={"mood": "重启前的心情"}))
    await db.save_channel_bindings(role.id, [ChannelBinding(bound_session_umo="fixture:FriendMessage:one")])
    await db.save_daily_summary("2040-01-01", "已发生的剧情")
    custom = LocationNode(id="fixture-custom", region_id="瑝珑-今州", name="自建地点",
                          atmosphere="测试", neighbors=[WATERFRONT])
    await db.save_locations([custom])
    previous = await db.create_snapshot("更新前的剧情")
    root = tmp_path / "future-map"
    region, beacon_id = write_future_map(root)
    updated = load_map_catalog(" v3.0 ", root)
    await packs.sync_map_catalog_to_db(updated)
    world = await db.read_console_state()
    assert len(world["regions"]) == 13 and region in {row.id for row in world["regions"]}
    assert updated.node_count == 322
    locations = {node.id: node for node in world["locations"]}
    assert locations[beacon_id].region_id == region and WATERFRONT not in locations
    assert locations[HUB].x == updated.get_node(HUB).pct_x and WATERFRONT not in locations[HUB].neighbors
    assert locations[custom.id].neighbors == []
    assert world["world_state"].tick_count == 19 and world["world_state"].prologue_completed
    assert world["world_state"].player_location_id == world["player_profile"].home_location_id == HOME
    assert world["player_profile"].name == "续档玩家"
    actor = await db.get_character(role.id)
    assert actor.current_location_id == HOME and actor.mood == "重启前的心情" and actor.channel_bindings
    assert (await db.query_daily_summaries(through="2040-01-01"))[0]["summary"] == "已发生的剧情"
    assert await db.list_snapshots() == [previous]
    with pytest.raises(DatabaseError) as caught:
        await db.rollback_snapshot(previous["id"])
    assert caught.value.code == "SNAPSHOT_MAP_INCOMPATIBLE"
    assert (await db.get_module_value("world_map", "catalog"))["map_version"] == "V3.0"


def test_old_map_labels_are_absent_from_business_code_and_packs():
    legacy_ids = {
        f"jinzhou_{suffix}" for suffix in ("hub", "city_hall", "panhua", "safehouse", "beacon", "watchridge", "tacet_hollow")
    } | {
        f"black_shores_{suffix}" for suffix in ("beacon", "greenhouse", "relay", "watchtower", "silent_reef")
    }
    legacy_names = {
        "临水" "安全屋", "攀花" "饭馆", "北岭" "巡道", "断鸣" "涧", "岸线" "联络站", "令尹" "府",
        "星花" "温室", "回声" "观测塔", "失声" "礁滩", "今州" "中枢信标", "黑海岸" "中枢信标",
    }
    for directory in ("kernel", "modules", "world_packs", "tests"):
        for path in (ROOT / directory).rglob("*"):
            if path.suffix in {".py", ".json", ".sql", ".mjs"}:
                source = path.read_text(encoding="utf-8")
                assert all(term not in source for term in legacy_ids | legacy_names), path
    assert all(term not in (ROOT / "main.py").read_text(encoding="utf-8") for term in legacy_ids | legacy_names)
    assert not list((ROOT / "world_packs/regions").glob("*.json"))
