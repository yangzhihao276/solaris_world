"""M4 世界导演离线回归，覆盖实际推演入口、SQLite 结算和控制台路由。"""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio

from kernel.assets import AssetStore
from kernel.clock import WorldClock
from kernel.console_service import ConsoleService
from kernel.contracts import EventNames, PAYLOAD_MODELS, PLAYER_ID, WorldBootedPayload
from kernel.database import DatabaseError, WorldDatabase
from kernel.event_bus import EventBus
from kernel.llm_router import LlmProviderResponse, LlmRouter
from kernel.logger import StructuredLogger
from kernel.models import (
    ChannelBinding, CharacterProfile, LocationNode, PlayerTodo, RegionPack, SecretDiary,
    StoryArc, VisualProfile, WorldEvent,
)
from kernel.registry import Registry
from modules import mod_director
from modules.mod_director import DirectorModule


pytestmark = pytest.mark.asyncio

WALL_TIME = datetime(2026, 1, 15, 12, tzinfo=timezone.utc)
WORLD_TIME = datetime.fromisoformat("2040-03-08T23:00:00+08:00")
WEST, EAST = "fixture_west", "fixture_east"
HUB, PIER, BEACON, EAST_HUB, ISLAND = ("hub", "pier", "beacon", "east_hub", "island")
ADA, LIN, REN, SLEEPER = ("fixture_ada", "fixture_lin", "fixture_ren", "fixture_sleeper")
DROP = {"title": "漂流信", "description": "有一封信抵达码头"}
PHASES = [
    EventNames.WORLD_TICK_BEFORE, EventNames.WORLD_SCENE_FRAMED,
    EventNames.WORLD_SCENE_PLAYED, EventNames.WORLD_EVENT_COMMITTED,
]
DIALOGUE_KEYS = {"speaker_id", "speaker_name", "dialogue", "action"}


class OfflineProvider:
    """只替换上游响应，真实路由仍处理校验、修复、计量和取消。"""

    provider_id = "fixture_provider"

    def __init__(self):
        self.calls = []
        self.replies = {}

    async def resolve(self, provider_id, *, session_umo):
        return self

    async def generate(self, prompt, *, system_prompt, session_umo, on_dispatch):
        context, end = json.JSONDecoder().raw_decode(prompt)
        step = "play" if "character_knowledge_scope" in context else "settle" if "scene" in context else "frame"
        self.calls.append((step, context, prompt[end:]))
        on_dispatch()
        if step in self.replies:
            value = self.replies[step]
            if callable(value):
                value = await value(context)
        elif step == "frame":
            drop = context["god_drop"]
            location = drop["location_id"] if drop else HUB
            value = frame(theme=f"主题 {len(self.calls)}", location=location)
        elif step == "play":
            value = {"dialogue": "你愿意先听听我的提议吗？", "action": "轻声开口"}
        else:
            value = settlement()
        return LlmProviderResponse(
            text=json.dumps(value, ensure_ascii=False), model="fixture_model",
            usage={"prompt_tokens": 4, "completion_tokens": 3, "total_tokens": 7},
        )

    def contexts(self, step):
        return [context for name, context, _ in self.calls if name == step]


def frame(*, theme="测试题材", location=HUB, participants=(ADA,), mode="in_person", moves=()):
    return {
        "theme": theme, "region_id": EAST if location == EAST_HUB else WEST, "location_id": location,
        "participants": list(participants), "scene_mode": mode, "planned_moves": list(moves),
    }


def settlement(**changes):
    return {"title": "灯塔值守", "summary": "角色商议值守安排。", "category": "daily", **changes}


def move(character_id, origin, destination, **options):
    return {"character_id": character_id, "from_location_id": origin, "to_location_id": destination, **options}


def fixture_event(event_id, *, location=HUB, participants=(), when=WORLD_TIME, tick=0, **fields):
    return WorldEvent(
        id=event_id, tick_id=tick, world_time_iso=when.isoformat(),
        region_id=EAST if location == EAST_HUB else WEST, location_id=location,
        scene_mode="remote", participants=list(participants),
        **({"category": "daily", "title": event_id, "summary": event_id} | fields),
    )


def diary(role, age):
    return SecretDiary(
        id=f"{role}-diary-{age}", character_id=role,
        world_date=(WORLD_TIME.date() - timedelta(days=age)).isoformat(),
        title=f"{role} 日记 {age}", content=f"{role} 私密正文 {age}", created_at=WALL_TIME.isoformat(),
    )


@pytest_asyncio.fixture
async def world(tmp_path):
    """在独立目录装配真实内核，墙钟只由测试推进。"""
    wall = SimpleNamespace(value=WALL_TIME)

    def now():
        return wall.value

    logger = StructuredLogger(tmp_path, log_level="DEBUG", now=now)
    bus = EventBus(logger)
    registry = Registry(logger)
    db = WorldDatabase(tmp_path, bus, now=now)
    provider = OfflineProvider()
    gateway = SimpleNamespace(resolve_provider=provider.resolve)
    router = LlmRouter(db, gateway, logger=logger, now=now)
    clock = WorldClock(now)
    director = DirectorModule(db, bus, router, registry=registry, logger=logger, clock=clock)
    console = ConsoleService(db, registry, logger, AssetStore(tmp_path), llm_router=router, now=now)

    try:
        await db.initialize()
        for region in (WEST, EAST):
            await db.save_region(RegionPack(id=region, name=region))
        await db.save_locations([
            LocationNode(id=key, region_id=region, name=key, atmosphere=f"{key} 环境",
                         node_type=node_type, neighbors=neighbors)
            for key, region, node_type, neighbors in (
                (HUB, WEST, "hub", [PIER]), (PIER, WEST, "landmark", [HUB, BEACON]),
                (BEACON, WEST, "beacon", [PIER, EAST_HUB]), (EAST_HUB, EAST, "hub", [BEACON]),
                (ISLAND, WEST, "landmark", []),
            )
        ])
        await db.update_world_state({"world_time_iso": WORLD_TIME.isoformat(), "player_location_id": HUB})
        for role, location, tier in (
            (ADA, HUB, "main"), (LIN, EAST_HUB, "main"), (REN, ISLAND, "resident"), (SLEEPER, HUB, "dormant"),
        ):
            bindings = [ChannelBinding(channel_type="fixture_dm", target_id=role)] if role == ADA else []
            await db.save_character(CharacterProfile(
                id=role, name=role, current_location_id=location, active_tier=tier, personality="谨慎",
                visual=VisualProfile(danbooru_name_hint=role), channel_bindings=bindings,
                origin_type="visitor" if role == LIN else "native", origin_world=f"{role} 的故乡",
                world_knowledge=[f"{role} 已获知的事实"], short_term_goal=f"{role} 的目标",
                aftermath_hook=f"{role} 的余波", inner_monologue=f"{role} 独有心声",
                stage_guidelines={"bonded": "先询问对方意见"},
            ))
        await director.setup()
        yield SimpleNamespace(
            db=db, director=director, console=console, provider=provider, router=router, registry=registry,
            bus=bus, logger=logger, clock=clock, wall=wall, directory=tmp_path,
        )
    finally:
        await director.teardown()
        try:
            await db.close()
        finally:
            await logger.aclose()


async def route(world, path, **request):
    spec = next(spec for spec in world.director.web_routes() if spec.path == path)
    return await world.console.dispatch_module_route("director", spec, **request)


async def route_ok(world, path, **request):
    status, data = await route(world, path, **request)
    assert status == 200, data
    return data


def assert_error(response, status, code):
    assert (response[0], response[1]["code"]) == (status, code)


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("terminal", [False, True])
async def test_tick_validation_diagnostics_persist_only_for_formal_runs(world, dry_run, terminal):
    world.logger.set_level("INFO")
    if dry_run:
        await world.db.update_world_state({"debug_mode": True})
    before = world.logger.log_path.read_bytes() if world.logger.log_path.exists() else b""
    if terminal:
        world.provider.replies["frame"] = frame(mode="private scene value")
    else:
        replies = iter((settlement(character_updates=["private patch value"]), settlement()))

        async def settle(_context):
            return next(replies)

        world.provider.replies["settle"] = settle

    status, data = await route(world, "tick", body={"dry_run": dry_run})
    if terminal:
        assert (status, data["code"]) == (502, "LLM_INVALID_OUTPUT")
    else:
        assert status == 200 and data["dry_run"] is dry_run
    after = world.logger.log_path.read_bytes() if world.logger.log_path.exists() else b""
    assert len(await world.db.query_recent_events(limit=-1)) == int(not dry_run and not terminal)
    if dry_run:
        assert after == before
        return

    appended = after[len(before):].decode("utf-8")
    assert "private scene value" not in appended and "private patch value" not in appended
    records = [row for row in map(json.loads, appended.splitlines()) if row["module"] == "llm_router"]
    log, = records
    detail = log["detail"]
    assert detail["phase"] == ("frame" if terminal else "settle")
    assert log["level"] == ("ERROR" if terminal else "INFO")
    assert detail["error_code"] == ("LLM_INVALID_OUTPUT" if terminal else "")
    attempts = detail["attempts"]
    assert [item["attempt"] for item in attempts] == [1, 2]
    if terminal:
        expected = [{"field_path": "scene_mode", "rule_type": "literal_error"}]
        assert [item["validation_errors"] for item in attempts] == [expected, expected]
    else:
        assert log["trace_id"] == data["trace_id"]
        assert attempts[0]["validation_errors"] == [{"field_path": "character_updates", "rule_type": "dict_type"}]
        assert attempts[1]["error_code"] == "" and "validation_errors" not in attempts[1]


def capture(bus, names):
    """从真实订阅回调采集通知，保留顺序和载荷以供事务边界断言。"""
    captured = []

    def subscribe(name):
        async def receive(payload):
            captured.append((name, payload))
        bus.on(name, receive)

    for name in names:
        subscribe(name)
    return captured


async def persisted(world):
    """快照化持久文件内容和修改时间，同时捕捉数据库、WAL、日志及新文件。"""
    # 等已完成的内核读取退出连接锁，避免误把上一步 I/O 计入在测区间。
    await world.db.get_world_state()
    return {
        path.relative_to(world.directory).as_posix(): (path.stat().st_mtime_ns, sha256(path.read_bytes()).digest())
        for path in world.directory.rglob("*") if path.is_file() and not path.name.endswith("-shm")
    }


async def test_director_memory_budget_rank_and_due_todos(world, monkeypatch):
    """饱和一份导演记忆并查验结构化期限，角色私密日记不得混入。"""
    for index in range(10):
        await world.db.commit_event_with_moves(fixture_event(
            f"recent-{index}", when=WORLD_TIME - timedelta(minutes=10 - index), tick=index + 1,
            location=EAST_HUB, is_public=index % 2 == 0,
            title="景" * 80, summary="事" * 200,
        ))
    for event_id, age, location, participants in (
        ("old-local-firsthand", 80, HUB, (ADA,)),
        ("old-local-unrelated", 50, HUB, (SLEEPER,)),
        ("old-remote-firsthand", 30, EAST_HUB, (LIN,)),
    ):
        await world.db.commit_event_with_moves(fixture_event(
            event_id, location=location, participants=participants,
            when=WORLD_TIME - timedelta(days=age), is_milestone=True,
        ))
    for index in range(12):
        await world.db.commit_event_with_moves(fixture_event(
            f"unrelated-milestone-{index}", location=EAST_HUB, participants=(SLEEPER,),
            when=WORLD_TIME - timedelta(days=15, minutes=index), is_milestone=True,
            title="远" * 80, summary="远" * 200,
        ))
    for age in range(-1, 8):
        day = (WORLD_TIME.date() - timedelta(days=age)).isoformat()
        await world.db.save_daily_summary(day, f"公开日结 {age} " + "闻" * 220)
    private = diary(ADA, 0)
    await world.db.save_secret_diary(private)
    for todo_id, offset, status in (
        ("overdue", timedelta(minutes=-1), "pending"), ("now", timedelta(), "pending"),
        ("boundary", timedelta(hours=24), "pending"),
        ("later", timedelta(hours=24, seconds=1), "pending"),
        ("done", timedelta(hours=-1), "completed"), ("hint-only", None, "pending"),
    ):
        await world.db.save_todo(PlayerTodo(
            id=todo_id, character_id=ADA, content=todo_id, status=status,
            due_time_iso=(WORLD_TIME + offset).isoformat() if offset is not None else None,
            due_hint="明天", created_at=WALL_TIME.isoformat(),
        ))
    real_random = mod_director.Random
    draws = Mock(wraps=real_random(f"{WORLD_TIME.isoformat()}:11"))
    monkeypatch.setattr(mod_director, "Random", Mock(return_value=draws))

    result = await world.director.run_tick()
    assert result.tick_count == 11
    context, = world.provider.contexts("frame")
    draws.choices.assert_called_once_with(("continuity", "social", "surprise"), weights=(70, 20, 10))
    assert context["preference"] == real_random(f"{WORLD_TIME.isoformat()}:11").choices(
        ("continuity", "social", "surprise"), weights=(70, 20, 10),
    )[0]
    memory = context["memory"]
    assert [fact["id"] for fact in memory["L1"]] == [f"recent-{i}" for i in range(9, 1, -1)]
    assert memory["L1"][0]["id"] == "recent-9"  # 该条在远区且未公开。
    assert [row["world_date"] for row in memory["L2"]] == [
        (WORLD_TIME.date() - timedelta(days=age)).isoformat() for age in range(7)
    ]
    assert [row["summary"].split()[1] for row in memory["L2"]] == list(map(str, range(7)))
    ids = [fact["id"] for fact in memory["L3"]]
    assert ids[:3] == ["old-local-firsthand", "old-local-unrelated", "old-remote-firsthand"]
    assert 3 < len(ids) < 15
    encoded = json.dumps(memory, ensure_ascii=False, separators=(",", ":"))
    assert 4000 <= len(encoded) <= 8000
    assert private.title not in encoded and private.content not in encoded
    cast = {role["id"]: role for role in context["characters"]}
    assert set(cast) == {ADA, LIN, REN}
    assert (cast[ADA]["short_term_goal"], cast[ADA]["aftermath_hook"]) == (f"{ADA} 的目标", f"{ADA} 的余波")
    assert {todo["id"]: todo["timing"] for todo in context["due_todos"]} == {
        "overdue": "overdue", "now": "due_soon", "boundary": "due_soon",
    }
    assert next(todo for todo in context["due_todos"] if todo["id"] == "boundary")["due_time_iso"] == (
        WORLD_TIME + timedelta(hours=24)
    ).isoformat()


async def test_recent_five_fingerprints_reject_repeats_then_accept_sixth(world):
    """兼容旧标题指纹，并验证新场主题会进入后续定场的避重窗口。"""
    for tick in range(1, 7):
        event = fixture_event(f"prior-{tick}", tick=tick, title=f"Theme {tick}")
        await world.db.commit_event_with_moves(event)
    world.provider.replies["frame"] = frame(theme="ＴＨＥＭＥ—２")
    with pytest.raises(DatabaseError) as rejected:
        await world.director.run_tick()
    assert (rejected.value.status_code, rejected.value.code) == (502, "REPEATED_SCENE")
    assert len(world.provider.calls) == 1
    context, = world.provider.contexts("frame")
    assert context["recent_scenes"] == [
        {"location_id": HUB, "category": "daily", "theme_fingerprint": sha256(f"theme{i}".encode()).hexdigest()[:16]}
        for i in range(6, 1, -1)
    ]
    world.provider.replies["frame"] = frame(theme="ＴＨＥＭＥ—１")
    accepted = await world.director.run_tick()
    assert accepted.tick_count == 7
    world.provider.replies["frame"] = frame(theme="theme1")
    with pytest.raises(DatabaseError, match="近期事件重复"):
        await world.director.run_tick()
    assert (await world.db.get_world_state()).tick_count == 7


@pytest.mark.parametrize("turns", [4, 5, 6])
async def test_actor_turns_keep_bidirectional_knowledge_and_relation_boundaries(world, turns):
    await world.db.update_world_state({"module_settings": {"mod_director": {"max_scene_turns": turns}}})
    await world.db.save_daily_summary(WORLD_TIME.date().isoformat(), "今日公开纪要")
    await world.db.save_story_arc(StoryArc(
        id="active-arc", title="未揭暗线", premise="合成剧情", status="active",
        current_beat="导演独见的节拍", next_foreshadowing="导演独见的伏笔",
    ))
    for role in (ADA, LIN):
        for age in range(4):
            await world.db.save_secret_diary(diary(role, age))

    for role, location in ((ADA, HUB), (LIN, EAST_HUB)):
        for event in (
            fixture_event(f"{role}-recent", participants=[role], location=location),
            fixture_event(f"{role}-public", is_public=True, location=location),
            fixture_event(f"{role}-milestone", participants=[role], location=location, is_milestone=True,
                          when=WORLD_TIME - timedelta(days=62)),
        ):
            await world.db.commit_event_with_moves(event)
    for event in (
        fixture_event("director-global-only", participants=[SLEEPER]),
        fixture_event("public-permanent", is_public=True, is_milestone=True,
                      when=WORLD_TIME - timedelta(days=75)),
    ):
        await world.db.commit_event_with_moves(event)

    for source, target, stage in (
        (ADA, LIN, "acquaintance"), (ADA, REN, "trusted"), (LIN, ADA, "close"), (LIN, PLAYER_ID, "bonded"),
    ):
        await world.db.save_relation_manual(source, target, stage=stage)

    world.provider.replies["frame"] = frame(participants=(ADA, LIN, REN), mode="remote")
    result = await world.director.run_tick()
    actors = world.provider.contexts("play")
    speakers = [ADA, LIN, REN, ADA, LIN, REN][:turns]
    assert [context["character"]["id"] for context in actors] == speakers
    assert [context["turn"] for context in actors] == list(range(1, turns + 1))
    assert {context["turn_count"] for context in actors} == {turns}
    assert [turn["speaker_id"] for turn in result.event.mini_scene] == speakers
    assert all(set(turn) == DIALOGUE_KEYS for turn in result.event.mini_scene)
    assert all(turn["dialogue"] == "你愿意先听听我的提议吗？" for turn in result.event.mini_scene)
    director_context, = world.provider.contexts("frame")
    assert "director-global-only" in {fact["id"] for fact in director_context["memory"]["L1"]}
    assert director_context["active_arcs"][0]["next_foreshadowing"] == "导演独见的伏笔"

    for context in actors:
        role = context["character"]["id"]
        scope = context["character_knowledge_scope"]
        facts = scope["known_facts"]
        assert "远程" in "".join(scope["blind_spots"])
        assert facts["world_knowledge"] == [f"{role} 已获知的事实"]
        assert facts["L2"]["public_daily"] == [{"world_date": "2040-03-08", "summary": "今日公开纪要"}]
        assert len(context["spoken_dialogue"]) == context["turn"] - 1
        serialized = json.dumps(context, ensure_ascii=False)
        assert "director-global-only" not in serialized and "导演独见" not in serialized
        if role == REN:
            assert facts["L2"]["personal_diaries"] == []
            continue
        other = LIN if role == ADA else ADA
        expected_l1 = {f"{role}-recent", f"{role}-public", f"{role}-milestone"}
        if role == ADA:
            expected_l1.add("public-permanent")
        assert {fact["id"] for fact in facts["L1"]} == expected_l1
        assert {fact["id"] for fact in facts["L3"]} == {f"{role}-milestone", "public-permanent"}
        assert [row["content"] for row in facts["L2"]["personal_diaries"]] == [
            diary(role, age).content for age in range(3)
        ]
        for marker in (f"{other}-recent", f"{other}-public", f"{other}-milestone", diary(other, 0).content,
                       diary(role, 3).content, f"{other} 已获知的事实", f"{other} 的故乡"):
            assert marker not in serialized
        assert facts["observed_location"]["id"] == (HUB if role == ADA else EAST_HUB)

    by_stage = {edge["stage"]: edge["boundary"] for ctx in actors for edge in ctx["relations"].values()}
    assert set(by_stage) == {"stranger", "acquaintance", "trusted", "close", "bonded"}
    assert len(set(by_stage.values())) == 5
    assert "明确同意" in by_stage["close"] and "选择与边界" in by_stage["bonded"]
    assert actors[1]["relations"][PLAYER_ID]["character_guideline"] == "先询问对方意见"

@pytest.mark.parametrize(
    ("step", "reply"), [
        ("play", {"dialogue": "玩家：我答应", "action": "轻声开口"}),
        ("play", {"dialogue": "玩家点头同意。"}),
        ("play", {"dialogue": "你愿意参加吗？", "action": "替玩家签字"}),
        ("settle", settlement(summary="你随后答应守夜。")),
        ("settle", settlement(summary="玩家承诺留下。")),
        ("frame", frame(participants=(PLAYER_ID,))),
    ],
    ids=["player-speech", "player-action", "actor-action", "summary-second-person",
         "summary-player-action", "player-in-cast"],
)
async def test_model_output_cannot_take_over_player(world, step, reply):
    world.provider.replies[step] = reply
    before = await world.db.get_world_state()
    committed = capture(world.bus, [EventNames.WORLD_EVENT_COMMITTED])
    with pytest.raises(DatabaseError) as rejected:
        await world.director.run_tick()
    assert (rejected.value.status_code, rejected.value.code) == (502, "LLM_INVALID_OUTPUT")
    attempts = [feedback for name, _, feedback in world.provider.calls if name == step]
    assert len(attempts) == 2 and not attempts[0] and attempts[1]
    assert await world.db.get_world_state() == before
    assert not await world.db.query_recent_events() and committed == []


@pytest.mark.parametrize(
    ("candidate", "expected_error"), [
        (frame(location=ISLAND), "UNREACHABLE_SCENE"),
        (frame(location=EAST_HUB), "UNREACHABLE_SCENE"),
        (frame(location=EAST_HUB, moves=[move(ADA, HUB, EAST_HUB, via_beacon_id=PIER)]), "UNREACHABLE_SCENE"),
        (frame(participants=(SLEEPER,)), "INVALID_SCENE"),
        (frame(mode="remote", moves=[move(ADA, HUB, PIER)]), "LLM_INVALID_OUTPUT"),
    ],
    ids=["disconnected", "missing-beacon", "false-beacon", "dormant", "remote-with-plan"],
)
async def test_invalid_scene_stops_before_actor_or_commit(world, candidate, expected_error):
    world.provider.replies["frame"] = candidate
    commit = AsyncMock(wraps=world.db.commit_event_with_moves)
    world.db.commit_event_with_moves = commit
    with pytest.raises(DatabaseError) as rejected:
        await world.director.run_tick()
    assert (rejected.value.status_code, rejected.value.code) == (502, expected_error)
    assert not world.provider.contexts("play")
    commit.assert_not_awaited()


async def test_scene_frame_prompt_lists_both_allowed_modes(world, monkeypatch):
    generate = AsyncMock(wraps=world.provider.generate)
    monkeypatch.setattr(world.provider, "generate", generate)
    result = await world.director.run_tick()
    prompt = generate.await_args_list[0].kwargs["system_prompt"]
    assert "现场使用 in_person" in prompt and "远程使用 remote" in prompt
    assert result.event.scene_mode == "in_person"


@pytest.mark.parametrize("mode", ["walk", "cross-region", "remote", "cancel-plan", "unplanned-move"])
async def test_scene_plan_and_actual_moves(world, monkeypatch, mode):
    if mode == "cross-region":
        destination = EAST_HUB
        plans = [move(ADA, HUB, destination, via_beacon_id=BEACON)]
    elif mode in {"walk", "cancel-plan"}:
        destination = PIER
        plans = [move(ADA, HUB, destination)]
    else:
        destination = EAST_HUB if mode == "remote" else PIER
        plans = []

    remote = mode == "remote"
    world.provider.replies["frame"] = frame(location=destination, moves=plans, mode="remote" if remote else "in_person")
    if mode in {"cancel-plan", "unplanned-move"}:
        world.provider.replies["settle"] = settlement(execute_move_character_ids=[] if plans else [ADA])
    commit = AsyncMock(wraps=world.db.commit_event_with_moves)
    monkeypatch.setattr(world.db, "commit_event_with_moves", commit)
    notices = capture(world.bus, [EventNames.CHARACTER_MOVED])

    if mode == "unplanned-move":
        with pytest.raises(DatabaseError) as error:
            await world.director.run_tick()
        assert error.value.code == "INVALID_SETTLEMENT"
        commit.assert_not_awaited()
        assert not await world.db.query_recent_events() and not notices
        return

    result = await world.director.run_tick()
    commit.assert_awaited_once()
    expected = [] if mode == "cancel-plan" else plans
    proposed, actual = commit.await_args.args
    assert world.provider.contexts("settle")[0]["scene"]["planned_moves"] == [
        {"via_beacon_id": None, **plan} for plan in plans
    ]
    assert proposed.planned_moves == plans
    assert actual == result.event.planned_moves == expected
    assert (await world.db.get_character(ADA)).current_location_id == (destination if expected else HUB)
    assert len(notices) == len(expected)
    if remote:
        assert result.event.scene_mode == "remote"
        with pytest.raises(ValueError, match="远程连线场景不能移动"):
            await world.db.commit_event_with_moves(result.event, [move(ADA, HUB, PIER)])
        assert (await world.db.query_recent_events()) == [result.event]


async def settlement_rows(db):
    """从 SQLite 核对参与索引以及角色位置列与 JSON 是否同步。"""
    queries = (
        "SELECT id, data_json FROM events ORDER BY id",
        "SELECT event_id, character_id FROM event_participants ORDER BY event_id, character_id",
        "SELECT id, current_location_id, data_json FROM characters ORDER BY id",
        "SELECT source_id, target_id, data_json FROM relations ORDER BY source_id, target_id",
        "SELECT data_json FROM world_state",
    )
    return await db._run(lambda connection: [
        [tuple(row) for row in connection.execute(query)] for query in queries
    ])


@pytest.mark.parametrize("fail", [False, True], ids=["commit", "rollback"])
async def test_composite_settlement_once_replaces_index_and_rolls_back_on_late_failure(world, monkeypatch, fail):
    event_id = "event-fixture-overwrite"
    await world.db.commit_event_with_moves(fixture_event(event_id, participants=(SLEEPER,)))
    await world.db.save_relation_manual(ADA, PLAYER_ID, affection=23, trust=24)
    await world.db.save_relation_manual(ADA, LIN, affection=80, trust=75, stage="bonded")
    await world.db.save_relation_manual(LIN, ADA, affection=31, trust=29, stage="acquaintance")
    saved = await settlement_rows(world.db)
    monkeypatch.setattr(mod_director, "uuid4", lambda: SimpleNamespace(hex="fixture-overwrite"))
    from_east = move(LIN, EAST_HUB, PIER, via_beacon_id=BEACON)
    from_west = move(ADA, HUB, PIER)
    world.provider.replies["frame"] = frame(location=PIER, participants=(ADA, LIN), moves=[from_west, from_east])
    world.provider.replies["settle"] = settlement(
        is_public=True, character_updates={ADA: {
            "mood": "alert", "current_activity": "按表巡查", "short_term_goal": "核对潮位",
            "aftermath_hook": "夜间再听一次钟声", "inner_monologue": "个人判断",
        }},
        relation_deltas=[
            {"source_id": ADA, "target_id": PLAYER_ID, "delta_affection": 92, "delta_trust": 91},
            {"source_id": ADA, "target_id": LIN, "delta_affection": -50, "delta_trust": -60},
        ],
    )
    if fail:
        # 最后一条关系已经写入时触发真实 SQLite 错误，事务前半段不能留下任何残余。
        await world.db._run(lambda connection: connection.execute(f"""
            CREATE TEMP TRIGGER reject_final_relation AFTER UPDATE ON relations
            WHEN NEW.source_id = '{ADA}' AND NEW.target_id = '{LIN}'
            BEGIN SELECT RAISE(ABORT, 'fixture settlement rollback'); END
        """))
    movement, relation = EventNames.CHARACTER_MOVED, EventNames.RELATION_CHANGED
    notices = capture(world.bus, [*PHASES, movement, relation, EventNames.WORLD_PROACTIVE_REQUESTED])
    snapshots_at_commit = []

    async def read_on_commit(payload):
        snapshots_at_commit.append((payload.event_id, await settlement_rows(world.db)))

    world.bus.on(EventNames.WORLD_EVENT_COMMITTED, read_on_commit)
    commit = AsyncMock(wraps=world.db.commit_event_with_moves)
    relation_write = AsyncMock(wraps=world.db.apply_relation_delta)
    monkeypatch.setattr(world.db, "commit_event_with_moves", commit)
    monkeypatch.setattr(world.db, "apply_relation_delta", relation_write)

    if fail:
        with pytest.raises(DatabaseError) as error:
            await world.director.run_tick()
        assert (error.value.status_code, error.value.trace["step"], error.value.trace["committed"]) == (
            500, "commit", False,
        )
        assert await settlement_rows(world.db) == saved
        assert [name for name, _ in notices] == PHASES[:3]
        assert snapshots_at_commit == []
    else:
        result = await world.director.run_tick()
        event = result.event
        assert event.id == event_id and event.participants == [ADA, LIN]
        assert event.planned_moves == [from_west, from_east]
        assert result.tick_count == 1 and (await world.db.get_world_state()).tick_count == 1
        rows = await settlement_rows(world.db)
        assert [WorldEvent.model_validate_json(raw) for _, raw in rows[0]] == [event]
        assert rows[1] == [(event_id, ADA), (event_id, LIN)]
        characters = {key: (location, json.loads(data)) for key, location, data in rows[2]}
        for role in (ADA, LIN):
            column, data = characters[role]
            assert column == data["current_location_id"] == PIER
        data = characters[ADA][1]
        assert (data["short_term_goal"], data["aftermath_hook"], data["inner_monologue"]) == (
            "核对潮位", "夜间再听一次钟声", "个人判断",
        )
        assert event.state_changes == {"characters": {ADA: {"mood": "alert", "current_activity": "按表巡查"}}}
        edges = {(source, target): json.loads(data) for source, target, data in rows[3]}
        assert set(edges) == {(ADA, PLAYER_ID), (ADA, LIN), (LIN, ADA)}
        assert [(edges[edge]["affection"], edges[edge]["trust"], edges[edge]["stage"])
                for edge in ((ADA, PLAYER_ID), (ADA, LIN), (LIN, ADA))] == [
            (35, 36, "acquaintance"), (68, 63, "close"), (31, 29, "acquaintance"),
        ]
        assert [name for name, _ in notices] == [*PHASES[:3], movement, movement, relation, relation, PHASES[3]]
        assert {payload.trace_id for _, payload in notices} == {result.trace_id}
        assert [(payload.character_id, payload.from_location_id, payload.to_location_id, payload.event_id)
                for name, payload in notices if name == movement] == [
            (ADA, HUB, PIER, event_id), (LIN, EAST_HUB, PIER, event_id),
        ]
        assert [(payload.source_id, payload.target_id, payload.affection_delta, payload.trust_delta,
                 payload.source_module) for name, payload in notices if name == relation] == [
            (ADA, PLAYER_ID, 12, 12, "mod_director"), (ADA, LIN, -12, -12, "mod_director"),
        ]
        assert snapshots_at_commit == [(event_id, rows)]

    commit.assert_awaited_once()
    relation_write.assert_not_awaited()
    assert commit.await_args.args[1] == [from_west, from_east]
    assert commit.await_args.kwargs["relation_deltas"][0]["affection_delta"] == 92

async def test_tick_before_is_notification_only(world):
    async def offer_patch(_payload):
        return {"global_weather": "fixture-rain", "player_location_id": ISLAND, "tick_count": 800}

    callback = AsyncMock(side_effect=offer_patch)
    world.bus.on(EventNames.WORLD_TICK_BEFORE, callback)
    result = await world.director.run_tick()
    callback.assert_awaited_once()
    payload = callback.await_args.args[0]
    assert (payload.tick_id, payload.world_time_iso, payload.trace_id) == (1, WORLD_TIME.isoformat(), result.trace_id)
    context, = world.provider.contexts("frame")
    state = await world.db.get_world_state()
    assert context["player_location_id"] == state.player_location_id == HUB
    assert {row["weather"] for row in context["locations"]} == {state.global_weather} == {"clear"}
    assert state.tick_count == result.tick_count == 1


@pytest.mark.parametrize("owner", ["heartbeat", "manual", "god-drop", "restore"])
async def test_director_and_snapshot_restore_share_immediate_conflict_lock(world, monkeypatch, owner):
    snapshot = await world.db.create_snapshot("互斥测试原点")
    entered = asyncio.Event()
    release = asyncio.Event()
    release_restore = Event()
    loop = asyncio.get_running_loop()

    async def blocked_frame(_context):
        entered.set()
        await release.wait()
        return frame()

    if owner == "restore":
        rollback = world.db._rollback

        def blocked_restore(*args):
            loop.call_soon_threadsafe(entered.set)
            if not release_restore.wait(3):
                raise RuntimeError("测试未及时结束读档阻塞")
            return rollback(*args)

        monkeypatch.setattr(world.db, "_rollback", blocked_restore)
        operation = world.db.rollback_snapshot(snapshot["id"])
    else:
        world.provider.replies["frame"] = blocked_frame
        if owner == "heartbeat":
            operation = world.director.run_heartbeat()
        elif owner == "manual":
            operation = world.director.run_tick()
        else:
            operation = route_ok(world, "god_drop", body=DROP | {"trigger_now": True})
    baseline = asyncio.all_tasks()
    pending = asyncio.create_task(operation)
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert world.director.schedule_lock is world.db.schedule_lock and world.db.tick_running
        for invoke in (world.director.run_heartbeat, world.director.run_tick):
            with pytest.raises(DatabaseError) as conflict:
                await asyncio.wait_for(invoke(), timeout=1)
            assert (conflict.value.status_code, conflict.value.code) == (409, "TICK_IN_PROGRESS")
        assert_error(await asyncio.wait_for(route(world, "god_drop", body=DROP | {"trigger_now": True}), 1),
                     409, "TICK_IN_PROGRESS")
        assert_error(await asyncio.wait_for(route(world, "tick"), 1), 409, "TICK_IN_PROGRESS")
        if owner != "restore":
            conflict = await world.console.dispatch(
                "POST", "console/snapshots/restore", body={"snapshot_id": snapshot["id"]},
            )
            assert_error(conflict, 409, "TICK_IN_PROGRESS")
            assert await world.db.list_snapshots() == [snapshot]
            assert await world.director._read_drop_queue() == []
    finally:
        release.set()
        release_restore.set()
        await asyncio.wait_for(pending, timeout=3)

    assert not world.db.tick_running
    assert asyncio.all_tasks() == baseline
    assert await world.director._read_drop_queue() == []
    if owner == "restore":
        assert len(await world.db.list_snapshots()) == 2


@pytest.mark.parametrize("end", ["total-timeout", "step-timeout", "cancel", "provider-error"])
async def test_failed_tick_cancels_provider_unlocks_and_leaves_no_tasks(world, monkeypatch, end):
    entered = asyncio.Event()
    finished = asyncio.Event()

    async def blocked_frame(_context):
        entered.set()
        try:
            if end == "provider-error":
                raise RuntimeError("合成上游失败")
            await asyncio.Event().wait()
        finally:
            finished.set()

    assert world.director.tick_timeout_seconds == 180
    if end == "total-timeout":
        monkeypatch.setattr(world.director, "tick_timeout_seconds", 0.08)
    if end == "step-timeout":
        monkeypatch.setattr(world.router, "_timeout_seconds", 0.035)
    world.provider.replies["frame"] = blocked_frame
    notices = capture(world.bus, [EventNames.WORLD_EVENT_COMMITTED])
    baseline = asyncio.all_tasks()
    task = asyncio.create_task(world.director.run_tick())
    try:
        await asyncio.wait_for(entered.wait(), timeout=1)
        if end == "cancel":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, timeout=1)
        else:
            expected = {
                "total-timeout": (504, "TICK_TIMEOUT"), "step-timeout": (504, "LLM_TIMEOUT"),
                "provider-error": (502, "LLM_PROVIDER_FAILED"),
            }
            with pytest.raises(DatabaseError) as failure:
                await asyncio.wait_for(task, timeout=1)
            assert (failure.value.status_code, failure.value.code) == expected[end]
            assert failure.value.trace["step"] == "frame"
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    assert finished.is_set()
    assert asyncio.all_tasks() == baseline and not world.db.tick_running
    assert await world.db.query_recent_events() == [] and notices == []
    del world.provider.replies["frame"]
    monkeypatch.setattr(world.router, "_timeout_seconds", 60)
    monkeypatch.setattr(world.director, "tick_timeout_seconds", 180)
    assert (await world.director.run_tick()).tick_count == 1


@pytest.mark.parametrize("entry", ["tick", "prologue"])
async def test_director_uses_hot_llm_timeout_from_console_settings(world, monkeypatch, entry):
    # 模拟尚未保存该字段的世界状态。
    await world.db._run(lambda conn: conn.execute(
        "UPDATE world_state SET data_json=json_remove(data_json, '$.llm_timeout_seconds')",
    ))
    status, response = await world.console.dispatch("GET", "console/settings")
    assert (status, response["world_state"]["llm_timeout_seconds"]) == (200, 120)

    loop = asyncio.get_running_loop()
    monotonic = loop.time
    elapsed = 0

    async def slow_frame(_context):
        nonlocal elapsed
        elapsed = 130
        return frame()

    world.provider.replies["frame"] = slow_frame
    with monkeypatch.context() as patch:
        patch.setattr(loop, "time", lambda: monotonic() + elapsed)
        assert_error(await route(world, entry), 504, "LLM_TIMEOUT")
    assert not world.db.tick_running

    for invalid in (0, -1, 9999, 120.5, "180", True):
        status, response = await world.console.dispatch("POST", "console/settings/save", body={
            "world_settings": {"llm_timeout_seconds": invalid},
        })
        assert (status, response["code"]) == (400, "INVALID_SETTINGS")
    assert (await world.db.get_world_state()).llm_timeout_seconds == 120

    status, response = await world.console.dispatch("POST", "console/settings/save", body={
        "world_settings": {"llm_timeout_seconds": 180},
    })
    assert (status, response["world_state"]["llm_timeout_seconds"]) == (200, 180)
    elapsed = 0
    with monkeypatch.context() as patch:
        patch.setattr(loop, "time", lambda: monotonic() + elapsed)
        result = await route_ok(world, entry)
    assert result["event"]["title"]


@pytest.mark.parametrize("scenario", ["explicit", "global", "prologue", "god-drop", "cross-day-heartbeat"])
async def test_dry_run_executes_three_steps_without_persisting_or_publishing(world, monkeypatch, scenario):
    await world.db.update_world_state({
        "debug_mode": True, "dry_run_mode": scenario != "explicit",
        "clock_mode": "accelerated", "speed_multiplier": 48.0,
    })
    if scenario in {"prologue", "god-drop", "cross-day-heartbeat"}:
        await route_ok(world, "god_drop", body=DROP)
    world.wall.value += timedelta(hours=2)
    world.logger.info("fixture", "baseline", "观察已存在的日志文件")
    original = await world.db.get_world_state()
    queue = await world.director._read_drop_queue()
    files = await persisted(world)
    assert {"world.db", "world.db-wal", "logs/solaris.log.jsonl"} <= files.keys()

    world.provider.replies["settle"] = settlement(
        character_updates={ADA: {"mood": "alert"}}, diary_fragments=[
            {"character_id": ADA, "title": "拟日记", "content": "本人的内心记录"},
        ],
        proactive_suggestion={"character_id": ADA, "reason": "发送意图", "suggest_image": True},
    )
    notices = capture(world.bus, PAYLOAD_MODELS)
    write = AsyncMock(wraps=world.db._write)
    log = Mock(wraps=world.logger.log)
    monkeypatch.setattr(world.db, "_write", write)
    monkeypatch.setattr(world.logger, "log", log)

    if scenario == "prologue":
        data = await route_ok(world, "prologue")
        assert data["delivery_status"] == "dry_run" and not data["prologue_completed"]
        event = data["event"]
        assert event["category"] == "prologue"
    elif scenario == "cross-day-heartbeat":
        heartbeat = await world.director.run_heartbeat(last_aligned_at=WALL_TIME)
        assert heartbeat.alignment.advance.skipped_days == 3
        result = heartbeat.tick_result
        assert result.dry_run and result.preview_only and result.tick_count == original.tick_count
        event = result.event.model_dump()
    else:
        if scenario == "god-drop":
            response = await route_ok(world, "god_drop", body=DROP | {"trigger_now": True})
            assert response["triggered"] and response["queued_id"] != queue[0]["id"]
            data = response["tick_result"]
        else:
            data = await route_ok(world, "tick", body={"dry_run": scenario == "explicit"})
        assert data["dry_run"] and data["preview_only"] and data["tick_count"] == original.tick_count
        event = data["event"]
        assert event["category"] == ("god_drop" if scenario == "god-drop" else "daily")

    assert event["id"].startswith("preview-") and event["trace"]["trace_id"]
    phases = ["frame", *["play"] * 4, "settle"]
    assert [name for name, _, _ in world.provider.calls] == phases
    assert [step["step"] for step in event["trace"]["steps"]] == phases
    if scenario == "god-drop":
        assert world.provider.contexts("frame")[0]["god_drop"]["id"] == response["queued_id"]
    assert await world.db.get_world_state() == original
    assert await world.director._read_drop_queue() == queue
    assert await world.db.query_recent_events() == []
    assert await world.db.query_daily_summaries() == []
    assert await world.db.query_character_diaries(ADA) == []
    assert await world.db.list_snapshots() == []
    assert (await world.db.query_proactive_logs())["total"] == 0
    assert await persisted(world) == files
    assert notices == []
    write.assert_not_awaited()
    log.assert_not_called()


async def test_prologue_atomic_with_failed_delivery_followed_by_three_ticks(world):
    await world.db.save_story_arc(StoryArc(
        id="prologue_arrival", title="抵达", premise="来客抵达渡口", status="active",
        involved_characters=[ADA],
    ))
    observed_delivery = []

    async def fail_delivery(payload):
        observed_delivery.append((payload, await world.db.get_world_state(), await world.db.query_recent_events()))
        await world.db.record_proactive_log(
            payload.character_id, event_id=payload.event_id, trace_id=payload.trace_id, status="failed",
        )

    world.bus.on(EventNames.WORLD_PROACTIVE_REQUESTED, fail_delivery)
    # 标记写入最后才失败，之前暂存的序幕事件与参与索引必须一起回滚。
    await world.db._run(lambda connection: connection.execute("""
        CREATE TEMP TRIGGER reject_prologue AFTER UPDATE ON world_state
        WHEN json_extract(NEW.data_json, '$.prologue_completed') = 1
        BEGIN SELECT RAISE(ABORT, 'fixture prologue rollback'); END
    """))
    before = await settlement_rows(world.db)
    committed = capture(world.bus, [EventNames.WORLD_EVENT_COMMITTED])
    assert_error(await route(world, "prologue"), 500, "DIRECTOR_FAILED")
    assert await settlement_rows(world.db) == before
    assert observed_delivery == [] and committed == []
    await world.db._run(lambda connection: connection.execute("DROP TRIGGER reject_prologue"))

    data = await route_ok(world, "prologue", body={"action": "trigger"})
    assert (data["action"], data["prologue_completed"], data["delivery_status"]) == ("trigger", True, "failed")
    assert (data["event"]["category"], data["event"]["tick_id"]) == ("prologue", 1)
    frames = world.provider.contexts("frame")
    assert frames[-1]["prologue_arc"] == {"premise": "来客抵达渡口", "involved_characters": [ADA]}
    (payload, state, saved), = observed_delivery
    assert (payload.character_id, payload.event_id, payload.trace_id) == (ADA, saved[0].id, committed[0][1].trace_id)
    assert state.prologue_completed and state.tick_count == saved[0].tick_id == 1
    assert (await world.db.query_proactive_logs())["items"][0]["status"] == "failed"
    previous_calls = len(world.provider.calls)
    assert_error(await route(world, "prologue"), 409, "PROLOGUE_ALREADY_COMPLETED")
    assert_error(await route(world, "prologue", body={"action": "reset"}), 403, "DEBUG_MODE_REQUIRED")
    assert len(world.provider.calls) == previous_calls and len(observed_delivery) == 1

    for tick in (2, 3, 4):
        data = await route_ok(world, "tick")
        assert data["tick_count"] == data["event"]["tick_id"] == tick
        assert data["event"]["category"] == "daily"
    assert (await world.db.get_world_state()).prologue_completed
    previous_events = await world.db.query_recent_events()
    await world.db.update_world_state({"debug_mode": True})
    assert await route_ok(world, "prologue", body={"action": "reset"}) == {
        "action": "reset", "prologue_completed": False,
    }
    assert not (await world.db.get_world_state()).prologue_completed
    assert await world.db.query_recent_events() == previous_events and len(observed_delivery) == 1


async def test_cruise_and_paused_heartbeat_on_fake_wall_clock(world):
    await world.bus.publish(EventNames.WORLD_BOOTED, WorldBootedPayload(
        world_time_iso=WORLD_TIME.isoformat(), tick_count=0,
    ))
    world.wall.value += timedelta(hours=48, seconds=-1)
    before = await world.director.heartbeat_schedule()
    assert (before.low_power_mode, before.effective_tick_interval_minutes) == (False, 90)
    world.wall.value += timedelta(seconds=1)
    idle = await world.director.heartbeat_schedule()
    assert (idle.low_power_mode, idle.effective_tick_interval_minutes) == (True, 270)
    status, data = await world.console.dispatch("GET", "console/status")
    assert (status, data["low_power_mode"], data["effective_tick_interval_minutes"]) == (200, True, 270)
    assert (await world.db.get_world_state()).last_player_activity_at_iso == ""
    await world.db.update_world_state({"low_power_multiplier": 48.0})
    assert (await world.director.heartbeat_schedule()).effective_tick_interval_minutes == 1440
    await world.console.record_player_activity()
    active = await world.director.heartbeat_schedule()
    assert (active.low_power_mode, active.effective_tick_interval_minutes) == (False, 90)
    assert (await world.db.get_world_state()).last_player_activity_at_iso == world.clock.wall_time().isoformat()

    await world.db.update_world_state({"clock_mode": "paused"})
    for restart in (True, False):
        # 暂停同时拦截重启补跑与宿主发起的常规心跳。
        paused = await world.director.run_heartbeat(last_aligned_at=WALL_TIME, restart=restart)
        assert not paused.alignment.schedule.regular_heartbeat_enabled
        assert not paused.alignment.should_run_catch_up_tick and paused.tick_result is None
        assert paused.alignment.advance.world_time_iso == WORLD_TIME.isoformat()
    assert (await world.db.get_world_state()).tick_count == 0 and world.provider.calls == []


async def test_restart_coalesces_world_days_keeps_snapshot_retention_and_catches_up_once(world):
    await world.db.update_world_state({"clock_mode": "accelerated", "speed_multiplier": 48.0})
    for role in (ADA, LIN, REN, SLEEPER):
        await world.db.commit_event_with_moves(fixture_event(f"{role} 亲历秘事", participants=[role]))
    await world.db.commit_event_with_moves(fixture_event("世界公开事件", is_public=True))
    previous_diary = diary(ADA, 1)
    await world.db.save_secret_diary(previous_diary)
    manual = await world.db.create_snapshot("手动保留")
    auto = []
    for index in range(14):
        world.wall.value += timedelta(seconds=1)
        auto.append(await world.db.create_snapshot(f"自动 {index}", is_auto=True))
    world.wall.value = WALL_TIME + timedelta(hours=2)
    notices = capture(world.bus, [EventNames.WORLD_DAY_ENDED, EventNames.WORLD_EVENT_COMMITTED])
    result = await world.director.run_heartbeat(last_aligned_at=WALL_TIME, restart=True)

    assert result.alignment.should_run_catch_up_tick and result.tick_result.tick_count == 1
    assert [name for name, _ in notices] == [EventNames.WORLD_DAY_ENDED, EventNames.WORLD_EVENT_COMMITTED]
    assert notices[0][1].model_dump() == {
        "ended_world_date": "2040-03-08", "new_world_date": "2040-03-12",
        "skipped_days": 3, "trace_id": result.tick_result.trace_id, "dry_run": False,
    }
    assert (await world.db.get_world_state()).world_time_iso == "2040-03-12T23:00:00+08:00"
    assert await world.db.query_daily_summaries() == [
        {"world_date": "2040-03-08", "summary": "世界公开事件：世界公开事件"},
    ]
    for role in (ADA, LIN):
        diaries = await world.db.query_character_diaries(role)
        current, *previous = diaries
        assert (current.character_id, current.world_date, current.content, current.hidden_emotion) == (
            role, "2040-03-08", f"{role} 亲历秘事", f"{role} 独有心声",
        )
        assert previous == ([previous_diary] if role == ADA else [])
    assert await world.db.query_character_diaries(REN) == []
    assert await world.db.query_character_diaries(SLEEPER) == []
    snapshots = await world.db.list_snapshots()
    new, *older = snapshots
    assert new["is_auto"] and new["label"] == "2040-03-08 世界日结"
    assert new["world_time_iso"] == "2040-03-12T23:00:00+08:00"
    assert older == [*reversed(auto[1:]), manual]

    # 用新实例重放同一个过时的宿主锚点，验证持久对齐基准已经消费补跑。
    restarted = DirectorModule(world.db, world.bus, world.router, clock=WorldClock(lambda: world.wall.value))
    try:
        repeat = await restarted.run_heartbeat(last_aligned_at=WALL_TIME, restart=True)
    finally:
        await restarted.teardown()
    assert repeat.tick_result is None and not repeat.alignment.should_run_catch_up_tick
    assert len(world.provider.contexts("frame")) == 1 and len(notices) == 2
    assert await world.db.list_snapshots() == snapshots

async def test_console_routes_and_chronicle_projection(world):
    assert {(spec.method, spec.path) for spec in world.director.web_routes()} == {
        ("POST", "tick"), ("POST", "god_drop"), ("POST", "prologue"),
        ("GET", "events"), ("GET", "diaries"),
    }
    status, manifest = await world.console.dispatch("GET", "console/manifest")
    assert status == 200
    panel, = [panel for panel in manifest["panels"] if panel["id"] == "chronicle"]
    assert panel["module_js"] == "js/panels/chronicle.js"
    assert (Path(__file__).resolve().parents[1] / "views/world_console" / panel["module_js"]).is_file()

    assert_error(await route(world, "tick", body={"dry_run": True}), 403, "DEBUG_MODE_REQUIRED")
    assert_error(await route(world, "tick", body={"force_proactive": True}), 403, "DEBUG_MODE_REQUIRED")
    assert_error(await route(world, "tick", body={"dry_run": "true"}), 400, "INVALID_REQUEST")
    assert_error(await route(world, "god_drop", body=DROP | {"location_id": "missing"}),
                 404, "LOCATION_NOT_FOUND")
    assert_error(await route(world, "god_drop", body=DROP | {"title": " "}), 400, "INVALID_REQUEST")
    assert_error(await route(world, "prologue", body={"action": "unknown"}), 400, "INVALID_REQUEST")

    queued = await route_ok(world, "god_drop", body=DROP)
    assert queued["triggered"] is False and set(queued) == {"queued_id", "triggered"}
    queue = await world.director._read_drop_queue()
    assert queue == [{"id": queued["queued_id"], "location_id": HUB, **DROP}]
    assert world.provider.calls == []
    await world.db.update_world_state({"debug_mode": True})
    world.provider.replies["settle"] = settlement(is_milestone=True)
    immediate = await route_ok(world, "god_drop", body=DROP | {"trigger_now": True, "location_id": PIER})
    assert immediate["triggered"] and immediate["queued_id"] != queued["queued_id"]
    now = immediate["tick_result"]
    assert set(now) == {"tick_count", "event", "trace_id", "dry_run", "preview_only"}
    assert now["event"]["location_id"] == PIER and now["event"]["category"] == "god_drop"
    assert now["event"]["trace"]["trace_id"] == now["trace_id"]
    assert await world.director._read_drop_queue() == queue

    later = await route_ok(world, "tick")
    assert later["tick_count"] == 2 and later["event"]["category"] == "god_drop"
    assert not later["dry_run"] and not later["preview_only"]
    assert later["event"]["ext"]["mod_director"]["god_drop_id"] == queued["queued_id"]
    assert await world.director._read_drop_queue() == []
    await world.db.commit_event_with_moves(fixture_event("other-role", location=EAST_HUB, participants=(LIN,)))
    filters = {"character_id": ADA, "region_id": WEST, "category": "god_drop", "milestone_only": "true"}
    debug_page = await route_ok(world, "events", query=filters | {"page_size": "1"})
    assert debug_page == {"items": [later["event"]], "total": 2, "page": 1, "page_size": 1}
    await world.db.update_world_state({"debug_mode": False})
    page = await route_ok(world, "events", query=filters | {"page": "2", "page_size": "1"})
    projected, = page["items"]
    assert (page["total"], page["page"], page["page_size"], projected["id"]) == (2, 2, 1, now["event"]["id"])
    assert set(projected) == {
        "id", "tick_id", "world_time_iso", "region_id", "location_id", "scene_mode", "category",
        "title", "summary", "participants", "dialogues", "planned_moves", "state_changes",
        "is_milestone", "is_public", "ext",
    }
    assert projected == {key: value for key, value in now["event"].items() if key != "trace"}
    assert len(projected["dialogues"]) == 4 and all(set(turn) == DIALOGUE_KEYS for turn in projected["dialogues"])
    assert (await route_ok(world, "events", query=filters | {"page": 3, "page_size": 1}))["items"] == []
    assert_error(await route(world, "events", query={"page_size": 101}), 400, "INVALID_REQUEST")

    for entry in (diary(ADA, 2), diary(LIN, 0), diary(ADA, 0), diary(ADA, 1)):
        await world.db.save_secret_diary(entry)
    second = await route_ok(world, "diaries", query={"character_id": ADA, "page": 2, "page_size": 1})
    assert second == {"items": [diary(ADA, 1).model_dump()], "total": 3, "page": 2, "page_size": 1}
    assert (await route_ok(world, "diaries", query={"character_id": REN}))["items"] == []
    assert_error(await route(world, "diaries", query={"character_id": "unknown"}), 404, "CHARACTER_NOT_FOUND")
    assert_error(await route(world, "diaries"), 400, "INVALID_REQUEST")


@pytest.mark.parametrize("fail_setup", [False, True], ids=["normal", "partial"])
async def test_director_setup_and_teardown_leave_no_owned_heartbeat_or_registration(world, monkeypatch, fail_setup):
    await world.director.teardown()
    observed_tasks = asyncio.all_tasks()
    created = Mock(wraps=asyncio.create_task)
    monkeypatch.setattr(asyncio, "create_task", created)
    director = DirectorModule(
        world.db, world.bus, world.router, registry=world.registry, logger=world.logger, clock=world.clock,
    )
    subscribe = world.bus.on

    def subscribe_then_fail(*args, **kwargs):
        subscribe(*args, **kwargs)
        raise RuntimeError("订阅后模拟装配失败")

    if fail_setup:
        monkeypatch.setattr(world.bus, "on", subscribe_then_fail)
        with pytest.raises(RuntimeError, match="订阅后模拟装配失败"):
            await director.setup()
        assert world.registry.get_module("mod_director") is None
        assert world.bus._subscriptions[EventNames.WORLD_BOOTED] == []
    else:
        await director.setup()
        await director.setup()
        assert world.registry.get_module_by_namespace("director") is director
        assert len(world.bus._subscriptions[EventNames.WORLD_BOOTED]) == 1
        assert world.registry.get_ui_panel("chronicle") is not None
        created.assert_not_called()
        assert asyncio.all_tasks() == observed_tasks

    await asyncio.gather(director.teardown(), director.teardown())
    await director.teardown()
    assert created.call_count == 1  # 只有基类清理任务，导演未创建额外定时器。
    assert asyncio.all_tasks() == observed_tasks
    assert world.bus._subscriptions[EventNames.WORLD_BOOTED] == []
    assert world.registry.get_module("mod_director") is None
    assert world.registry.get_ui_panel("chronicle") is None
    assert_error(await route(world, "events"), 404, "ROUTE_NOT_FOUND")
    assert (await world.db.get_world_state()).tick_count == 0
    world.logger.info("fixture", "teardown_checked", "共享服务仍可使用")
