"""M5 离线回归。使用真实 SQLite、注册表、总线和控制台分发。

宿主会话、actor、发送通道和 NAI 都在进程内替换。墙钟可控，
分段间隔由不等待的异步替身记录。
"""

import asyncio
import hashlib
import json
from contextlib import AsyncExitStack
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from sqlite3 import IntegrityError
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, call
from uuid import uuid4

import pytest
import pytest_asyncio
from pydantic import ValidationError

from kernel.assets import AssetStore
from kernel.channels import VoceChatDMChannel
from kernel.clock import WorldClock
from kernel.console_service import ConsoleService
from kernel.contracts import (
    PLAYER_ID, ChatIdleSummaryPayload, EventNames, PromptInterceptContext, PromptInterceptor, TargetBindingRef,
    WorldMediaRequestedPayload,
)
from kernel.database import DatabaseError, WorldDatabase
from kernel.event_bus import EventBus
from kernel.logger import REDACTED, StructuredLogger
from kernel.models import (
    ChannelBinding, CharacterProfile, LocationNode, PlayerProfile, RegionPack,
    SecretDiary, VisualProfile, WorldEvent,
)
from kernel.registry import Registry
from modules.mod_chat_bridge import ChatBridgeModule
from modules.mod_proactive import ProactiveModule
from modules.mod_visual_nai import VisualNaiModule


ROLE, OTHER = "fixture_m5_role", "fixture_m5_other"
REGION, REMOTE = "fixture_m5_region", "fixture_m5_remote"
HUB, PORT = "fixture_m5_hub", "fixture_m5_port"
WORLD_TIME = "2040-03-10T12:00:00+08:00"
WALL_TIME = datetime(2026, 1, 15, 15, 59, 30, tzinfo=timezone.utc)
SEGMENTS = ("码头已经亮灯了。", "今晚记得看看灯塔。", "我会在这里等你。")
IMAGE = b"fixture-image-bytes"
PROMISE = "我明天一定带上地图"
DELIVERY_FIELDS = {
    "id", "character_id", "event_id", "kind", "status", "reason", "summary",
    "sent_at_iso", "wall_date", "is_dry_run", "answered", "trace_id",
}
TODO_FIELDS = {
    "id", "character_id", "content", "due_hint", "due_time_iso", "status",
    "source_summary", "created_at", "ext",
}


def binding(number, **changes):
    return ChannelBinding(**({
        "bot_uid": number + 100, "target_id": str(number), "bound_session_umo": f"fixture:dm:{number}",
        "api_key": uuid4().hex,
    } | changes))


class Conversations:
    """只实现成对回写接口，并保留宿主可见的原始消息序列。"""

    def __init__(self):
        self.sessions = {}
        self.history = {}
        self.get_curr_conversation_id = AsyncMock(side_effect=self.sessions.get)
        self.new_conversation = AsyncMock(side_effect=self._new)
        self.add_message_pair = AsyncMock(side_effect=self._write)

    async def _new(self, umo):
        cid = f"conversation:{umo}"
        self.sessions[umo] = cid
        self.history[cid] = []
        return cid

    async def _write(self, cid, user_message, assistant_message):
        self.history[cid].extend((user_message, assistant_message))


async def actor_result(purpose, prompt, schema, **options):
    """以调用方指定的真实模型校验离线回复。"""
    assert purpose == "actor"
    data = {"segments": list(SEGMENTS[:2])} if "segments" in schema.model_fields else {}
    return SimpleNamespace(value=schema.model_validate(data, strict=True))


@pytest_asyncio.fixture
async def world(tmp_path):
    """用两个非首发角色装配可读档的世界，按测试选择启动的卡带。"""
    path = tmp_path / "plugin_data" / "solaris_fixture"
    wall = SimpleNamespace(value=WALL_TIME)

    def now():
        return wall.value

    logger = StructuredLogger(path, log_level="DEBUG", now=now)
    bus = EventBus(logger)
    db = WorldDatabase(path, bus, now=now)
    registry = Registry(logger)
    clock = WorldClock(now)
    console = ConsoleService(db, registry, logger, AssetStore(path), now=now)
    actor = AsyncMock(side_effect=actor_result)
    router = SimpleNamespace(call_json=actor)
    manager = Conversations()
    channel = SimpleNamespace(
        channel_type="vocechat_dm", label="离线通道", desc="测试图文发送", supports_image=True,
        send_text=AsyncMock(return_value=True), send_image=AsyncMock(return_value=True),
    )
    registry.register_channel(channel)
    no_wait, reschedule = AsyncMock(return_value=None), AsyncMock(return_value=None)

    async with AsyncExitStack() as cleanup:
        cleanup.push_async_callback(logger.aclose)
        cleanup.push_async_callback(db.close)

        def chat():
            return ChatBridgeModule(db, bus, registry, router, clock=clock)

        def proactive():
            return ProactiveModule(
                db, registry, bus, router, clock=clock, logger=logger, sleep=no_wait,
                conversation_mgr=manager, reschedule_heartbeat=reschedule,
            )

        def visual(nai=None, **options):
            return VisualNaiModule(
                db, registry, bus, nai_generator=nai, conversation_mgr=manager,
                logger=logger, now=now, **options,
            )

        async def start(module):
            cleanup.push_async_callback(module.teardown)
            await module.setup()
            return module

        await db.initialize()
        for region_id, location_id, name in ((REGION, HUB, "观测站"), (REMOTE, PORT, "远方码头")):
            await db.save_region(RegionPack(id=region_id, name=name, locations=[
                LocationNode(id=location_id, region_id=region_id, name=name, atmosphere="寂静", node_type="hub"),
            ]))
        await db.update_world_state({
            "world_time_iso": WORLD_TIME, "player_location_id": HUB,
            "quiet_hours_start": "01:00", "quiet_hours_end": "01:00", "proactive_cooldown_minutes": 5,
        })
        await db.save_player_profile(PlayerProfile(name="测试玩家", home_location_id=HUB))
        first, second = binding(41), binding(42)
        for key, name, location, target in (
            (ROLE, "测试观测员", HUB, first), (OTHER, "测试领航员", PORT, second),
        ):
            await db.save_character(CharacterProfile(
                id=key, name=name, personality="谨慎而有耐心", active_tier="main", current_location_id=location,
                visual=VisualProfile(danbooru_name_hint="测试检索名", signature_traits="silver hair"),
                channel_bindings=[target],
            ))
        yield SimpleNamespace(
            db=db, bus=bus, registry=registry, logger=logger, clock=clock, console=console,
            now=now, wall=wall, actor=actor, manager=manager, channel=channel, no_wait=no_wait,
            reschedule=reschedule, chat=chat, proactive=proactive, visual=visual, start=start,
            first=first, second=second,
        )


async def route(world, module, method, path, **request):
    spec, = [item for item in module.web_routes() if (item.method, item.path) == (method, path)]
    return await world.console.dispatch_module_route(module.route_namespace, spec, **request)


async def route_ok(world, module, method, path, **request):
    status, data = await route(world, module, method, path, **request)
    assert status == 200, data
    return data


async def change_bindings(world, character_id, *bindings):
    character = await world.db.get_character(character_id)
    return await world.db.save_character(character.model_copy(update={"channel_bindings": list(bindings)}))


def prompt_context(character_id, target, location, face_to_face):
    return PromptInterceptContext(
        character_id, target.bound_session_umo, target.persona_mode, face_to_face, location, "fixture-chat",
    )


async def host_before_llm(world, request, character_id, umo):
    """模拟 M7 命中启用绑定后写回请求，再发送不含 Prompt 的通知。"""
    character = await world.db.get_character(character_id)
    target = next((item for item in character.channel_bindings if item.enabled and item.bound_session_umo == umo), None)
    if target is None:
        return
    state = await world.db.get_world_state()
    location = character.current_location_id
    context = prompt_context(character_id, target, location, location == state.player_location_id)
    request.system_prompt = await world.registry.apply_prompt_interceptors(context, request.system_prompt)
    await world.bus.publish(EventNames.CHAT_BEFORE_LLM, asdict(context))


async def seed_event(world, title, *, minutes=0, public=False, milestone=False, remote=False,
                     participant=None, summary="摘要"):
    await world.db.commit_event_with_moves(WorldEvent(
        id=title, title=title, summary=summary, tick_id=0, category="fixture",
        world_time_iso=(datetime.fromisoformat(WORLD_TIME) + timedelta(minutes=minutes)).isoformat(),
        region_id=REMOTE if remote else REGION, location_id=PORT if remote else HUB,
        scene_mode="remote", participants=[participant] if participant else [],
        is_public=public, is_milestone=milestone, trace={"debug": "私有调试内容"},
    ))


def memory_section(prompt, heading):
    section = prompt.split(heading + "\n", 1)[1]
    return [line for line in section.split("\n【", 1)[0].splitlines() if line.startswith("- ")]


def titles(lines):
    return [line.removeprefix("- ").split("：", 1)[0] for line in lines]


@pytest.mark.asyncio
async def test_chat_priority_takeover_and_pure_notice(world):
    """用高优先级、同优先级和低优先级替身夹住真实卡带；通知时请求已经写回。"""
    default_persona = "<persona_instructions>\n你是宿主默认助手。\n</persona_instructions>"
    memory = "<RAG-Faiss-Memory>\n上次见面时玩家带来一份地图。\n</RAG-Faiss-Memory>"
    old = f"{default_persona}\n{memory}"
    req = SimpleNamespace(system_prompt=old)
    order = []
    notices = []

    def add_interceptor(name, priority):
        async def intercept(context, prompt):
            order.append(name)
            assert context.character_id == ROLE
            if name == "higher":
                assert prompt == old
            else:
                assert prompt.startswith("严格扮演当前角色")
            return f"{prompt}\n<{name}>"

        world.registry.register_prompt_interceptor(SimpleNamespace(
            id=name, priority=priority, intercept_system_prompt=intercept,
        ))

    chat = await world.start(world.chat())
    assert isinstance(chat, PromptInterceptor) and chat.priority == 100
    add_interceptor("higher", 200)
    add_interceptor("same", 100)
    add_interceptor("lower", 0)
    assert world.registry.get_prompt_interceptors()[1] is chat

    async def tamper(payload):
        payload.trace_id = "不应回填"

    async def observe(payload):
        order.append("notice")
        notices.append((payload.model_dump(), req.system_prompt))

    world.bus.on(EventNames.CHAT_BEFORE_LLM, tamper, priority=1)
    world.bus.on(EventNames.CHAT_BEFORE_LLM, observe)
    await host_before_llm(world, req, ROLE, world.first.bound_session_umo)
    assert order == ["higher", "same", "lower", "notice"]
    (notice, prompt_at_notification), = notices
    assert prompt_at_notification == req.system_prompt
    assert notice == {
        "character_id": ROLE, "session_umo": world.first.bound_session_umo, "persona_mode": "takeover",
        "is_face_to_face": True, "location_id": HUB, "trace_id": "fixture-chat",
    }
    injected, retained = req.system_prompt.split("\n\n", 1)
    assert retained == memory + "\n<higher>\n<same>\n<lower>"
    assert "宿主默认助手" not in req.system_prompt
    assert "长期记忆插件" in injected
    assert "正面对面待在【观测站】" in injected
    assert "关系发言尺度" in injected
    with pytest.raises(ValidationError):
        await world.bus.publish(EventNames.CHAT_BEFORE_LLM, notice | {"system_prompt": old})


@pytest.mark.asyncio
async def test_chat_append_disabled_and_unbound_sessions(world):
    await world.start(world.chat())
    append = world.second.model_copy(update={"persona_mode": "append"})
    await change_bindings(world, OTHER, append)
    req = SimpleNamespace(system_prompt="宿主原文及长期记忆")
    await host_before_llm(world, req, OTHER, append.bound_session_umo)
    original, card = req.system_prompt.split("\n\n")
    assert original == "宿主原文及长期记忆"
    assert card.startswith("【索拉里斯世界状态卡】")
    assert "索拉里斯加密终端远程联络" in card and "远方码头" in card
    assert "【L" not in card and "严格扮演" not in card and "关系发言尺度" not in card

    notice = AsyncMock()
    world.bus.on(EventNames.CHAT_BEFORE_LLM, notice)
    disabled = world.first.model_copy(update={"enabled": False})
    await change_bindings(world, ROLE, disabled)
    req.system_prompt = original
    for umo in (disabled.bound_session_umo, "fixture:unbound", ""):
        await host_before_llm(world, req, ROLE, umo)
        context = PromptInterceptContext(ROLE, umo, "takeover", True)
        assert await world.registry.apply_prompt_interceptors(context, original) == original
    assert req.system_prompt == original
    notice.assert_not_called()


@pytest.mark.asyncio
async def test_chat_two_roles_receive_only_visible_events_daily_summaries_and_diaries(world):
    await world.start(world.chat())
    for pk, near, remote in ((ROLE, "甲", False), (OTHER, "乙", True)):
        for i in range(7):
            await seed_event(world, f"{near}亲历{i}", minutes=i, remote=remote, participant=pk)
        await seed_event(world, f"{near}地区公报", public=True, remote=remote)
        for i in range(4):
            await world.db.save_secret_diary(SecretDiary(
                id=f"{pk}-diary-{i}", character_id=pk, world_date=f"2040-03-{i + 1:02d}",
                title=f"{near}私记{i}", content=f"{near}专属内容{i}", created_at=WORLD_TIME,
            ))
        # 用较早的里程碑验证其可进入 L3，即使已经不在近六条亲历内。
        await seed_event(world, f"{near}私密里程碑", minutes=-1, milestone=True, remote=remote, participant=pk)
    await seed_event(world, "跨区公开里程碑", minutes=-2, milestone=True, public=True, remote=True)
    for day in range(2, 12):
        await world.db.save_daily_summary(f"2040-03-{day:02d}", f"公开日结{day:02d}")

    for pk, target, location, near, far in (
        (ROLE, world.first, HUB, "甲", "乙"), (OTHER, world.second, PORT, "乙", "甲"),
    ):
        ctx = prompt_context(pk, target, location, location == HUB)
        prompt = await world.registry.apply_prompt_interceptors(ctx, "原文")
        own = {f"{near}亲历{i}" for i in range(1, 7)}
        public = {f"{near}地区公报"} | ({"跨区公开里程碑"} if location == PORT else set())
        assert set(titles(memory_section(prompt, "【L1 近期亲历与同区公开事件】"))) == own | public
        assert titles(memory_section(prompt, "【L2 近七天公开日结】")) == [
            f"2040-03-{i:02d}" for i in range(10, 3, -1)
        ]
        diaries = memory_section(prompt, "【L2 本人私密日记】")
        assert len(diaries) == 3 and all(f"{near}私记{i}" in line for i, line in zip((3, 2, 1), diaries))
        assert titles(memory_section(prompt, "【L3 永久里程碑】")) == [f"{near}私密里程碑", "跨区公开里程碑"]
        for forbidden in (
            f"{far}亲历", f"{far}私记", f"{far}专属内容", f"{far}私密里程碑", f"{far}地区公报",
            f"{near}私记0", "公开日结03", "公开日结11", "私有调试内容", target.api_key,
        ):
            assert forbidden not in prompt


@pytest.mark.parametrize(("summary_length", "expected"), [(2, 15), (92, 14)])
@pytest.mark.asyncio
async def test_chat_l3_stops_at_first_soft_budget(world, summary_length, expected):
    await world.start(world.chat())
    for i in range(18):
        await seed_event(world, f"长久记录{i:02d}", minutes=i, milestone=True, public=True, summary="字" * summary_length)
    ctx = prompt_context(ROLE, world.first, HUB, True)
    prompt = await world.registry.apply_prompt_interceptors(ctx, "原文")
    lines = memory_section(prompt, "【L3 永久里程碑】")
    assert len(lines) == expected
    assert titles(lines) == [f"长久记录{i:02d}" for i in range(17, 17 - expected, -1)]
    assert len("\n".join(lines)) <= 1500
    if expected < 15:
        assert len("\n".join(lines)) + 1 + len(lines[0]) > 1500


def pair(user, assistant):
    return [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]


async def idle(world, messages, *, character_id=ROLE, target=None, trace="fixture-idle"):
    target = target or world.first
    await world.bus.publish(EventNames.CHAT_IDLE_SUMMARY, {
        "character_id": character_id, "session_umo": target.bound_session_umo,
        "messages": messages, "trace_id": trace,
    })


async def watermark(world, *, character_id=ROLE, target=None):
    target = target or world.first
    return await world.db.get_module_value(
        "mod_chat_bridge", f"idle_watermark:{character_id}:{target.bound_session_umo}",
    )


def feedback(**data):
    async def reply(purpose, prompt, schema, **options):
        assert purpose == "actor"
        return SimpleNamespace(value=schema.model_validate(data, strict=True))

    return reply


@pytest.mark.asyncio
async def test_idle_only_consumes_new_complete_pairs_and_ignores_anchors(world):
    await world.start(world.chat())
    anchor = pair("[系统情境：离线主动文字]", "角色独白不属于玩家")
    photo = pair("[系统情境:离线图片]", "这个图注也不得进反哺")
    pending = {"role": "user", "content": [{"type": "text", "text": PROMISE}]}
    history = pair("你好呀！", "你好") + anchor + pair("好呢", "知道了") + [pending] + photo
    await idle(world, history)
    world.actor.assert_not_called()
    complete = history[5]
    encoded = json.dumps(complete, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    assert await watermark(world) == {
        "last_message_count": 6, "last_message_hash": hashlib.sha256(encoded.encode("ascii")).hexdigest(),
        "last_summarized_at_iso": world.clock.wall_time().isoformat(),
    }
    history += [{"role": "assistant", "content": "好的，明天见。"}]
    await asyncio.gather(idle(world, history), idle(world, history))
    world.actor.assert_awaited_once()
    assert json.loads(world.actor.await_args.args[1]) == [{"user": PROMISE, "assistant": "好的，明天见。"}]
    assert (await watermark(world))["last_message_count"] == 10


@pytest.mark.asyncio
async def test_idle_watermark_is_retained_across_restore_truncation_and_umo_reassignment(world):
    await world.start(world.chat())
    snapshot = await world.db.create_snapshot("反哺之前")
    history = pair(PROMISE, "明天见。")
    await idle(world, history)
    first = await watermark(world)
    await world.db.rollback_snapshot(snapshot["id"])
    assert await watermark(world) == first
    await idle(world, history)
    await idle(world, history[:1])
    await idle(world, pair("我一定交还旧会话的资料", "已收到") + history)
    world.actor.assert_awaited_once()
    assert await watermark(world) == first

    await change_bindings(world, ROLE)
    await change_bindings(world, OTHER, world.first)
    world.wall.value += timedelta(minutes=1)
    await idle(world, history, character_id=OTHER)
    assert (await watermark(world, character_id=OTHER))["last_message_count"] == len(history)
    world.actor.assert_awaited_once()

    new = pair("我今晚负责记录灯塔的风速", "新的约定已记下。")
    await idle(world, history + new, character_id=OTHER)
    assert world.actor.await_count == 2
    assert json.loads(world.actor.await_args.args[1]) == [{"user": new[0]["content"], "assistant": new[1]["content"]}]
    assert await watermark(world) == first


@pytest.mark.asyncio
@pytest.mark.parametrize("question,commitment", [
    pytest.param("", "我会在明天中午前把修好的收音机交给你", id="direct"),
    pytest.param("", "修好的收音机我来交，明天中午前送给你", id="topic-first"),
    pytest.param("", "修好的收音机我明天中午前会按时送给你", id="topic-first-timed"),
    pytest.param("", "我郑重承诺明天中午前把修好的收音机交给你", id="qualified-commitment"),
    pytest.param("", "好，明天中午前亲自把修好的收音机交给你", id="implicit-subject"),
    pytest.param("需要我带备用电池吗？", "修好的收音机由我负责，明天中午前交给你", id="after-question"),
])
async def test_idle_records_equivalent_player_commitments(world, question, commitment):
    chat = await world.start(world.chat())
    history = pair(f"{question}{commitment}。", "好的，我等你明天中午前送来收音机。")
    world.actor.side_effect = feedback(todos=[
        {"content": commitment, "due_hint": "明天中午前"},
        {"content": commitment + "。"},
    ])

    await idle(world, history)
    await idle(world, history)

    world.actor.assert_awaited_once()
    assert json.loads(world.actor.await_args.args[1]) == [{"user": history[0]["content"], "assistant": history[1]["content"]}]
    assert (await watermark(world))["last_message_count"] == len(history)
    todo, = (await route_ok(world, chat, "GET", "todos"))["items"]
    assert (todo["character_id"], todo["content"], todo["due_hint"]) == (ROLE, commitment, "明天中午前")


@pytest.mark.asyncio
async def test_idle_model_and_transaction_failures_retry_without_advancing(world, monkeypatch):
    chat = await world.start(world.chat())
    await world.db.save_relation_manual(ROLE, PLAYER_ID, stage="stranger", affection=85, trust=99)
    other_relation = await world.db.save_relation_manual(OTHER, PLAYER_ID, affection=60, trust=60)
    old_mood = (await world.db.get_character(ROLE)).mood
    await idle(world, pair("嗨", "早！"))
    previous = await watermark(world)
    notices = AsyncMock()
    world.bus.on(EventNames.RELATION_CHANGED, notices)

    conditional = "我一定会带雨伞"
    question = "我会取备用电池"
    invented = "我今晚保证带来备用灯"
    quoted = "我明早亲自交报告"
    reported = "明晚之前我把收音机还给你"
    third_party = "小明最晚明天把地图带给我"
    second_report = "这项任务由我负责，明天提交报告"
    request = "请把旧地图交给我"
    uncertain = "我今晚把清单发给你"
    conditional_followup = "地图我来送，明天送到入口"
    attributed = "明天由我负责记录天气"
    indirect_report = "巡检记录我来整理，明天递交"
    requested = "我明天负责校对地图"
    implicit_third_party = "明天给你"
    denied = "我负责校对海图"
    proposal = "明天由我负责收集样本"
    denied_ownership = "这事不该由我负责，明早提交报告"
    qualified_report = "我郑重承诺明天中午前把修好的收音机交给你"
    multiline_report = "我郑重承诺明天中午前把备用电池交给你"
    masked_hypothetical = "明天中午前亲自把备用收音机交给你"
    player = (
        f"{PROMISE}。如果下雨，{conditional}。{question}吗？"
        f"示例是‘{quoted}’。小明转述，{reported}。{third_party}。小明说{second_report}。"
        f"{request}。也许{uncertain}。要是能借到船？{conditional_followup}。"
        f"{attributed}——小明说。小明承诺{indirect_report}。你希望{requested}。"
        f"小明负责送地图，{implicit_third_party}。不是{denied}。{denied_ownership}。"
        f"要不{proposal}？以下是小明的原话：『{qualified_report}。』"
        f"小明说：\n{multiline_report}。要是能修好备用收音机，{masked_hypothetical}。"
    )
    history = pair("嗨", "早！") + pair(player, invented)
    world.actor.side_effect = RuntimeError("离线模型不可用")
    await idle(world, history)
    assert await watermark(world) == previous
    notices.assert_not_called()

    world.actor.side_effect = feedback(
        mood="雀跃", affection_delta=90, trust_delta=-99,
        todos=[
            {"content": PROMISE, "due_hint": "明天", "due_time_iso": WORLD_TIME},
            {"content": PROMISE}, {"content": PROMISE + "。"},
            {"content": conditional}, {"content": question}, {"content": quoted},
            {"content": reported}, {"content": third_party}, {"content": second_report},
            {"content": request}, {"content": uncertain}, {"content": conditional_followup},
            {"content": attributed}, {"content": indirect_report}, {"content": requested},
            {"content": implicit_third_party}, {"content": denied}, {"content": denied_ownership},
            {"content": proposal}, {"content": qualified_report}, {"content": multiline_report},
            {"content": masked_hypothetical},
            {"content": invented}, {"content": "我保证完成没有说过的事情"},
        ],
    )

    write_attempts = []

    def fail_final_write(conn, namespace, key, value):
        # 水位在事务尾部写入。此处抛错时，待办、心情和关系已执行 SQL。
        write_attempts.append((namespace, key, value["last_message_count"]))
        raise IntegrityError("离线水位写入故障")

    with monkeypatch.context() as patch:
        patch.setattr(world.db, "_put_module_value", fail_final_write)
        await idle(world, history)

    assert await watermark(world) == previous
    assert write_attempts == [("mod_chat_bridge", f"idle_watermark:{ROLE}:{world.first.bound_session_umo}", 4)]
    assert (await world.db.get_character(ROLE)).mood == old_mood
    assert await route_ok(world, chat, "GET", "todos") == {"items": [], "total": 0}
    assert {(edge.source_id, edge.affection, edge.trust) for edge in (await world.db.read_console_state())["relations"]} == {
        (ROLE, 85, 99), (OTHER, other_relation.affection, other_relation.trust),
    }
    notices.assert_not_called()

    await idle(world, history)
    await idle(world, history)
    assert world.actor.await_count == 3
    assert (await watermark(world))["last_message_count"] == len(history)
    assert (await world.db.get_character(ROLE)).mood == "雀跃"
    notices.assert_awaited_once()
    assert notices.await_args.args[0].model_dump() == {
        "source_id": ROLE, "target_id": PLAYER_ID, "old_stage": "stranger", "new_stage": "acquaintance",
        "affection": 93, "trust": 91, "affection_delta": 8, "trust_delta": -8,
        "source_module": "mod_chat_bridge", "trace_id": "fixture-idle",
    }
    data = await route_ok(world, chat, "GET", "todos")
    assert [item["content"] for item in data["items"]] == [PROMISE]
    todo, = data["items"]
    assert data["total"] == 1
    assert (todo["character_id"], todo["content"], todo["due_hint"], todo["due_time_iso"]) == (
        ROLE, PROMISE, "明天", None,
    )


@pytest.mark.asyncio
async def test_idle_default_wall_clock_debounce_uses_latest_player_message(world):
    state = await world.db.update_world_state({"clock_mode": "paused", "speed_multiplier": 48.0})
    assert state.chat_idle_summary_minutes == 10
    last_message = world.now()
    world.wall.value += timedelta(minutes=9, seconds=59)
    assert not world.clock.idle_summary_due(state, last_message)
    world.wall.value += timedelta(seconds=1)
    assert world.clock.idle_summary_due(state, last_message)
    assert not world.clock.idle_summary_due(state, last_message + timedelta(seconds=1))


@pytest.mark.asyncio
async def test_todo_routes_lifecycle_projection_sort_and_errors(world):
    chat = await world.start(world.chat())

    async def save(**body):
        response = await route_ok(world, chat, "POST", "todo/save", body=body)
        assert set(response) == {"todo"}
        assert set(response["todo"]) == TODO_FIELDS
        return response["todo"]

    created = await save(action="create", character_id=ROLE, content="借用设备")
    key = created["id"]
    assert key and created == {
        "id": key, "character_id": ROLE, "content": "借用设备", "due_hint": "", "due_time_iso": None,
        "status": "pending", "source_summary": "", "created_at": world.clock.wall_time().isoformat(), "ext": {},
    }
    revised = await save(action="update", id=key, content="借用望远镜", due_hint="明天", due_time_iso=WORLD_TIME)
    assert revised == created | {"content": "借用望远镜", "due_hint": "明天", "due_time_iso": WORLD_TIME}
    completed = await save(action="complete", id=key)
    assert completed == revised | {"status": "completed"} == await save(action="complete", id=key)
    reopened = await save(action="update", id=key, status="pending", due_time_iso=None)
    assert reopened == revised | {"due_time_iso": None}
    cancelled = await save(action="cancel", id=key)
    assert cancelled == reopened | {"status": "cancelled"} == await save(action="cancel", id=key)
    world.wall.value += timedelta(seconds=1)
    later = await save(action="create", character_id=OTHER, content="校准海图", status="pending")
    assert await route_ok(world, chat, "GET", "todos") == {"items": [later, cancelled], "total": 2}
    assert await route_ok(world, chat, "GET", "todos", query={"character_id": ROLE, "status": "cancelled"}) == {
        "items": [cancelled], "total": 1,
    }
    assert await route_ok(world, chat, "GET", "todos", query={"status": "completed"}) == {"items": [], "total": 0}

    for query in ({"status": "unknown"}, {"character_id": None}, {"character_id": " "}, {"page": 1}):
        status, data = await route(world, chat, "GET", "todos", query=query)
        assert (status, data["code"]) == (400, "INVALID_REQUEST")
    valid_create = {"action": "create", "character_id": ROLE, "content": "校准海图"}
    invalid_cases = [
        ({}, 400, "INVALID_TODO"), ({"action": "delete"}, 400, "INVALID_TODO"),
        (valid_create | {"content": " "}, 400, "INVALID_TODO"),
        (valid_create | {"id": key}, 400, "INVALID_TODO"),
        (valid_create | {"status": "completed"}, 400, "INVALID_TODO"),
        (valid_create | {"due_time_iso": "2040-03-10T12:00:00"}, 400, "INVALID_TODO"),
        (valid_create | {"source_summary": "客户端不应写入"}, 400, "INVALID_TODO"),
        ({"action": "update", "id": key}, 400, "INVALID_TODO"),
        ({"action": "update", "id": key, "due_hint": None}, 400, "INVALID_TODO"),
        ({"action": "complete", "id": key, "status": "pending"}, 400, "INVALID_TODO"),
        ({"action": "cancel"}, 400, "INVALID_TODO"),
        ({"action": "update", "id": "missing", "content": "修改"}, 404, "TODO_NOT_FOUND"),
        (valid_create | {"character_id": "missing"}, 404, "CHARACTER_NOT_FOUND"),
        ({"action": "update", "id": key, "character_id": "missing"}, 404, "CHARACTER_NOT_FOUND"),
    ]
    for body, expected_status, code in invalid_cases:
        status, data = await route(world, chat, "POST", "todo/save", body=body)
        assert (status, data["code"]) == (expected_status, code)
        assert set(data) == {"code", "message"} and data["message"]
    assert await route_ok(world, chat, "GET", "todos") == {"items": [later, cancelled], "total": 2}
    world.registry.set_module_enabled(chat.id, False)
    status, data = await route(world, chat, "GET", "todos")
    assert (status, data["code"]) == (409, "MODULE_DISABLED")


async def request_contact(world, character_id=ROLE, **overrides):
    await world.bus.publish(EventNames.WORLD_PROACTIVE_REQUESTED, {
        "character_id": character_id, "event_id": "fixture-event", "reason": "码头约见",
        "urgency": "normal", "trace_id": "fixture-contact", "dry_run": False,
        "image_scene_hint": "码头灯塔",
    } | overrides)


async def request_image(world, character_id=ROLE, **overrides):
    await world.bus.publish(EventNames.WORLD_MEDIA_REQUESTED, {
        "character_id": character_id, "event_id": "fixture-event", "media_type": "image",
        "scene_hint": "码头灯塔", "dry_run": False, "trace_id": "fixture-image",
    } | overrides)


@pytest.mark.parametrize(
    ("index", "primary_enabled", "selected"),
    [(1, True, 1), (None, True, 2), (None, False, 1), (0, True, None), (9, True, None)],
    ids=["explicit", "primary", "first-eligible", "disabled-index", "out-of-range"],
)
@pytest.mark.asyncio
async def test_proactive_locks_original_binding_index(world, index, primary_enabled, selected):
    proactive = await world.start(world.proactive())
    targets = [binding(50, enabled=False), world.first, binding(51, is_primary=True, enabled=primary_enabled)]
    await change_bindings(world, ROLE, *targets)
    notice = AsyncMock()
    world.bus.on(EventNames.WORLD_MEDIA_REQUESTED, notice)
    await request_contact(world, target_binding_index=index, suggest_image=True)
    row, = (await route_ok(world, proactive, "GET", "logs"))["items"]
    if selected is None:
        world.actor.assert_not_called()
        world.channel.send_text.assert_not_called()
        world.manager.add_message_pair.assert_not_called()
        notice.assert_not_called()
        assert row["status"] == "skipped" and ("停用" in row["reason"] or "索引" in row["reason"])
        return

    target = targets[selected]
    assert world.channel.send_text.await_args_list == [call(target, text) for text in SEGMENTS[:2]]
    world.manager.get_curr_conversation_id.assert_awaited_once_with(target.bound_session_umo)
    world.manager.new_conversation.assert_awaited_once_with(target.bound_session_umo)
    notice.assert_awaited_once()
    payload = notice.await_args.args[0].model_dump()
    assert payload["target_binding_index"] == selected
    assert payload["target_binding_ref"] == {
        "channel_type": target.channel_type, "bot_uid": target.bot_uid, "target_id": target.target_id,
        "bound_session_umo": target.bound_session_umo,
    }
    assert target.api_key not in json.dumps(payload)


@pytest.mark.parametrize("outcomes", [(True, True), (True, False, True), (False, False, False)])
@pytest.mark.asyncio
async def test_proactive_counts_and_writes_only_delivered_segments(world, outcomes):
    proactive = await world.start(world.proactive())
    segments = SEGMENTS[:len(outcomes)]
    world.actor.side_effect = feedback(segments=list(segments))
    world.channel.send_text.side_effect = list(outcomes)
    delivered = [text for text, ok in zip(segments, outcomes, strict=True) if ok]
    notified_history = []

    async def observe_media(payload):
        notified_history.append((payload, world.manager.add_message_pair.await_count))

    world.bus.on(EventNames.WORLD_MEDIA_REQUESTED, observe_media)
    await request_contact(world, suggest_image=True)
    assert world.channel.send_text.await_args_list == [call(world.first, text) for text in segments]
    waits = [entry.args[0] for entry in world.no_wait.await_args_list]
    assert len(waits) == len(outcomes) - 1 and all(1 <= seconds <= 3 for seconds in waits)
    quota = await route_ok(world, proactive, "GET", "quota")
    assert quota["text_used"] == int(bool(delivered))
    row, = (await route_ok(world, proactive, "GET", "logs"))["items"]
    if delivered:
        cid, = world.manager.history
        world.manager.add_message_pair.assert_awaited_once_with(
            cid, {"role": "user", "content": "[系统情境：索拉里斯加密终端收到来自测试观测员的新联络]"},
            {"role": "assistant", "content": "\n".join(delivered)},
        )
        (media, pair_count), = notified_history
        assert pair_count == 1
        assert (media.character_id, media.event_id, media.trace_id, media.scene_hint, media.media_type, media.dry_run) == (
            ROLE, "fixture-event", "fixture-contact", "码头灯塔", "image", False,
        )
        assert row["status"] == "sent" and row["summary"] == "\n".join(delivered)
        assert f"已送达 {len(delivered)}/{len(outcomes)} 段" in row["reason"]
        if not all(outcomes):
            assert "第 2 段未确认送达" in row["reason"]
    else:
        world.manager.get_curr_conversation_id.assert_not_called()
        world.manager.new_conversation.assert_not_called()
        world.manager.add_message_pair.assert_not_called()
        assert notified_history == []
        assert row["status"] == "failed" and "未确认送达" in row["reason"] and row["summary"] == ""


@pytest.mark.parametrize(
    ("quiet_start", "quiet_end", "times", "active"),
    [
        ("23:00", "01:00", ("22:59", "23:00", "00:00", "01:00"), (False, True, True, False)),
        ("08:00", "09:00", ("07:59", "08:00", "08:59", "09:00"), (False, True, True, False)),
    ],
    ids=["cross-midnight", "same-day"],
)
@pytest.mark.asyncio
async def test_proactive_quiet_hours_use_east_eight_wall_clock(world, quiet_start, quiet_end, times, active):
    proactive = await world.start(world.proactive())
    await world.db.update_world_state({
        "quiet_hours_start": quiet_start, "quiet_hours_end": quiet_end,
        "clock_mode": "paused", "speed_multiplier": 48.0,
    })
    day = 15
    for i, (hhmm, expected) in enumerate(zip(times, active, strict=True)):
        if i and hhmm < times[i - 1]:
            day += 1
        local = datetime.fromisoformat(f"2026-01-{day}T{hhmm}:00+08:00")
        world.wall.value = local.astimezone(timezone.utc)
        quota = await route_ok(world, proactive, "GET", "quota")
        assert quota["quiet_hours_active"] is expected
        await request_contact(world, trace_id=f"quiet-{i}")
    rows = (await route_ok(world, proactive, "GET", "logs"))["items"]
    by_trace = {row["trace_id"]: row for row in rows}
    for i, expected in enumerate(active):
        row = by_trace[f"quiet-{i}"]
        assert row["status"] == ("skipped" if expected else "sent")
        assert ("勿扰" in row["reason"]) is expected
        assert datetime.fromisoformat(row["sent_at_iso"]).utcoffset() == timedelta(hours=8)
    assert world.channel.send_text.await_count == 4


@pytest.mark.asyncio
async def test_proactive_concurrent_roles_compete_for_one_slot_and_reset_at_wall_midnight(world):
    proactive = await world.start(world.proactive())
    await world.db.update_world_state({"max_proactive_per_day": 1})
    entered, release = asyncio.Event(), asyncio.Event()

    async def send(target, segment):
        entered.set()
        await release.wait()
        return True

    world.channel.send_text.side_effect = send
    contact = asyncio.create_task(request_contact(world, ROLE))
    contender_started = asyncio.Event()

    async def compete():
        contender_started.set()
        await request_contact(world, OTHER)

    contender = None
    try:
        await asyncio.wait_for(entered.wait(), timeout=3)
        contender = asyncio.create_task(compete())
        await asyncio.wait_for(contender_started.wait(), timeout=3)
        assert not contender.done()
    finally:
        release.set()
        await asyncio.gather(contact, *([contender] if contender is not None else []))
    assert world.channel.send_text.await_args_list == [call(world.first, text) for text in SEGMENTS[:2]]
    assert world.actor.await_count == 1
    rows = (await route_ok(world, proactive, "GET", "logs"))["items"]
    assert [(row["character_id"], row["status"], row["wall_date"]) for row in rows] == [
        (OTHER, "skipped", "2026-01-15"), (ROLE, "sent", "2026-01-15"),
    ]
    assert "配额" in rows[0]["reason"]
    full = await route_ok(world, proactive, "GET", "quota")
    other = next(item for item in full["characters"] if item["character_id"] == OTHER)
    assert full["text_used"] == 1 and other["next_allowed_at_iso"] == "2026-01-16T00:00:00+08:00"

    world.wall.value += timedelta(seconds=30)
    assert (await route_ok(world, proactive, "GET", "quota"))["text_used"] == 0
    await request_contact(world, OTHER)
    assert world.channel.send_text.await_args_list[-2:] == [call(world.second, text) for text in SEGMENTS[:2]]
    assert await world.db.get_proactive_counts(wall_date="2026-01-15") == {"text": 1, "image": 0}
    assert await world.db.get_proactive_counts(wall_date="2026-01-16") == {"text": 1, "image": 0}


@pytest.mark.asyncio
async def test_proactive_independent_cooldown_unreplied_and_activity_while_paused(world):
    proactive = await world.start(world.proactive())
    await world.db.update_world_state({
        "max_unanswered_proactive": 2, "max_proactive_per_day": 8, "clock_mode": "paused",
        "tick_interval_minutes": 15, "low_power_idle_hours": 1, "low_power_multiplier": 3.0,
        "last_player_activity_at_iso": (world.now() - timedelta(hours=2)).isoformat(),
    })
    initial = world.clock.heartbeat_schedule(await world.db.get_world_state())
    assert initial.low_power_mode and initial.effective_tick_interval_minutes == 45
    await request_contact(world, ROLE, trace_id="first")
    world.wall.value += timedelta(seconds=1)
    await request_contact(world, ROLE, trace_id="cooldown")
    await request_contact(world, OTHER, trace_id="other")
    quota = await route_ok(world, proactive, "GET", "quota")
    assert set(quota) == {"quiet_hours_active", "text_used", "text_limit", "image_used", "image_limit", "characters"}
    assert (quota["quiet_hours_active"], quota["text_used"], quota["text_limit"], quota["image_used"]) == (
        False, 2, 8, 0,
    )
    characters = {person["character_id"]: person for person in quota["characters"]}
    assert characters[ROLE] == {
        "character_id": ROLE, "consecutive_unreplied": 1, "unreplied_limit": 2,
        "cooldown_remaining_minutes": 5, "next_allowed_at_iso": "2026-01-16T00:04:30+08:00",
    }
    assert characters[OTHER]["consecutive_unreplied"] == 1

    world.wall.value += timedelta(minutes=5)
    await request_contact(world, ROLE, trace_id="second")
    world.wall.value += timedelta(minutes=5)
    await request_contact(world, ROLE, trace_id="unreplied")
    await request_contact(world, OTHER, trace_id="other-second")
    quota = await route_ok(world, proactive, "GET", "quota")
    assert quota["text_used"] == 2
    # 已过现实午夜，旧日送达仍影响各角色连续未回复次数。
    people = {person["character_id"]: person for person in quota["characters"]}
    assert people[ROLE]["consecutive_unreplied"] == people[OTHER]["consecutive_unreplied"] == 2
    assert people[ROLE]["next_allowed_at_iso"] is None
    assert people[ROLE]["cooldown_remaining_minutes"] == 0
    await world.bus.publish(EventNames.CHAT_BEFORE_LLM, asdict(prompt_context(ROLE, world.first, HUB, True)))
    state = await world.db.get_world_state()
    assert state.last_player_activity_at_iso == world.clock.wall_time().isoformat()
    assert state.clock_mode == "paused"
    world.reschedule.assert_awaited_once()
    scheduled, = world.reschedule.await_args.args
    assert not scheduled.low_power_mode and scheduled.effective_tick_interval_minutes == 15
    assert not scheduled.regular_heartbeat_enabled

    quota = await route_ok(world, proactive, "GET", "quota")
    assert quota["text_used"] == 2
    people = {person["character_id"]: person for person in quota["characters"]}
    assert people[ROLE]["consecutive_unreplied"] == 0
    assert people[ROLE]["next_allowed_at_iso"] == world.clock.wall_time().isoformat()
    assert people[OTHER]["consecutive_unreplied"] == 2
    rows = (await route_ok(world, proactive, "GET", "logs"))["items"]
    by_trace = {row["trace_id"]: row for row in rows}
    assert "冷却期" in by_trace["cooldown"]["reason"]
    assert "连续未回复" in by_trace["unreplied"]["reason"]
    assert all(by_trace[key]["answered"] is True for key in ("first", "second"))
    assert all(by_trace[key]["answered"] is False for key in ("other", "other-second"))
    await change_bindings(world, OTHER, world.second.model_copy(update={"enabled": False}))
    assert [item["character_id"] for item in (await route_ok(world, proactive, "GET", "quota"))["characters"]] == [ROLE]


async def persistence_state(world):
    """连接累计写入数能识别最终值没变却仍执行了 SQL 的回归。"""
    return (
        await world.db._run(lambda conn: conn.total_changes),
        world.logger.log_path.read_bytes() if world.logger.log_path.exists() else None,
    )


@pytest.mark.parametrize("global_mode", [False, True], ids=["request", "global"])
@pytest.mark.asyncio
async def test_m5_dry_run_has_no_persistent_or_external_side_effects(world, global_mode):
    proactive = await world.start(world.proactive())
    generator = AsyncMock(return_value=IMAGE)
    visual = await world.start(world.visual(SimpleNamespace(_generate_one=generator)))
    if global_mode:
        await world.db.update_world_state({"debug_mode": True, "dry_run_mode": True})
    media = AsyncMock()
    world.bus.on(EventNames.WORLD_MEDIA_REQUESTED, media)
    before = await persistence_state(world)
    await request_contact(world, suggest_image=True, dry_run=not global_mode)
    media.assert_not_called()
    world.actor.assert_awaited_once()
    assert world.actor.await_args.kwargs["dry_run"] is True
    await request_image(world, dry_run=not global_mode)
    media.assert_awaited_once()
    world.channel.send_text.assert_not_called()
    world.channel.send_image.assert_not_called()
    world.manager.get_curr_conversation_id.assert_not_called()
    world.manager.add_message_pair.assert_not_called()
    world.no_wait.assert_not_called()
    generator.assert_not_called()
    assert await persistence_state(world) == before
    assert await route_ok(world, proactive, "GET", "logs") == {"items": [], "total": 0}
    assert await route_ok(world, visual, "GET", "logs") == {"items": [], "total": 0}
    quota = await route_ok(world, proactive, "GET", "quota")
    assert quota["text_used"] == quota["image_used"] == 0


@pytest.mark.asyncio
async def test_visual_preview_reads_relative_and_configured_caches_without_mutating_them(world):
    root = world.db.db_path.parent.parent
    default_path = root / "astrbot_plugin_danbooru_lookup" / "cache.json"
    startup_path = root / "fixture-startup.json"
    override_path = root / "fixture-override.json"
    default_path.parent.mkdir()
    for path, tag in ((default_path, "default_fixture_tag"), (startup_path, "startup_fixture_tag"),
                      (override_path, "override_fixture_tag")):
        path.write_text(json.dumps({"测试检索名": tag}, ensure_ascii=False), encoding="utf-8")

    def fingerprint():
        return {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (
            default_path, startup_path, override_path,
        )}

    before = fingerprint()
    generator = AsyncMock(return_value=IMAGE)
    visual = await world.start(world.visual(SimpleNamespace(_generate_one=generator)))
    request = WorldMediaRequestedPayload(
        character_id=ROLE, event_id="fixture", media_type="image",
        scene_hint="塔顶瞭望", dry_run=True, trace_id="fixture-preview",
    )
    first = await visual.preview_prompt(request)
    assert first == "default_fixture_tag, silver hair, no halo, 观测站, 寂静, clear sky, 塔顶瞭望"
    await visual.teardown()
    visual = await world.start(world.visual(
        SimpleNamespace(_generate_one=generator), danbooru_cache_path=startup_path.name,
    ))
    assert (await visual.preview_prompt(request)).startswith("startup_fixture_tag, ")
    await world.db.update_world_state({
        "global_weather": "rain",
        "module_settings": {visual.id: {"danbooru_cache_path": override_path.name}},
    })
    character = await world.db.get_character(ROLE)
    profile = character.visual.model_copy(update={
        "current_outfit": "航行服", "wardrobe": {"航行服": "blue sailing coat"}, "halo_mode": "subtle_reactive",
    })
    await world.db.save_character(character.model_copy(update={"visual": profile, "resonance_stability": 69}))
    assert await visual.preview_prompt(request) == (
        "override_fixture_tag, silver hair, blue sailing coat, thin translucent silver-crimson halo, "
        "观测站, 寂静, rain, wet surroundings, 塔顶瞭望"
    )
    assert fingerprint() == before
    generator.assert_not_called()


@pytest.mark.parametrize("signature", ["current", "reduced", "extended", "variadic"])
@pytest.mark.asyncio
async def test_visual_generator_adapts_supported_signature_arguments(world, signature):
    calls = []

    async def current(*, prompt, style, size, apply_outfit=True):
        calls.append({"prompt": prompt, "style": style, "size": size, "apply_outfit": apply_outfit})
        return IMAGE, ""

    def reduced(prompt):
        calls.append({"prompt": prompt})
        return IMAGE

    async def extended(*, prompt, image_seed="宿主默认", apply_outfit=True):
        calls.append({"prompt": prompt, "image_seed": image_seed, "apply_outfit": apply_outfit})
        return IMAGE

    async def variadic(**kwargs):
        calls.append(kwargs)
        return IMAGE

    adapters = {"current": current, "reduced": reduced, "extended": extended, "variadic": variadic}
    nai = SimpleNamespace(_generate_one=adapters[signature], close=AsyncMock())
    visual = await world.start(world.visual(nai, style="fixture-style", size="832x1216"))
    assert world.registry.get_module(visual.id) is visual
    assert world.registry.get_media_provider("nai_image", enabled_only=True) is visual
    await request_image(world)
    received, = calls
    prompt = received.pop("prompt")
    assert "silver hair" in prompt and "码头灯塔" in prompt
    assert received == {
        "current": {"style": "fixture-style", "size": "832x1216", "apply_outfit": False},
        "reduced": {},
        "extended": {"image_seed": "宿主默认", "apply_outfit": False},
        "variadic": {"style": "fixture-style", "size": "832x1216", "apply_outfit": False},
    }[signature]
    world.channel.send_image.assert_awaited_once()
    await visual.teardown()
    await visual.teardown()
    assert world.registry.get_module(visual.id) is None
    assert world.registry.get_media_provider("nai_image") is None
    nai.close.assert_not_called()


@pytest.mark.parametrize(
    ("failure", "explanation"),
    [
        ("missing", "未启用或未注入"),
        ("opaque", "无法探测"),
        ("positional", "无法传入场景提示词"),
        ("incompatible", "无法提供的必填参数"),
        ("type-error", "发生类型错误"),
        ("runtime-error", "运行异常"),
        ("empty", "未返回图片"),
    ],
)
@pytest.mark.asyncio
async def test_visual_generator_failure_downgrades_to_already_delivered_text(world, failure, explanation):
    await world.start(world.proactive())
    invocation = AsyncMock()
    untrusted = uuid4().hex

    async def positional(prompt, /):
        await invocation()
        return IMAGE

    async def incompatible(*, prompt, unprovided):
        await invocation()
        return IMAGE

    async def failing(*, prompt):
        await invocation()
        if failure == "type-error":
            raise TypeError(untrusted)
        if failure == "runtime-error":
            raise RuntimeError(untrusted)
        return None, untrusted

    def opaque(*, prompt):
        pytest.fail("签名不可探测时不得调用插件")

    opaque.__signature__ = "不可探测的外部签名"
    callbacks = {
        "missing": None, "opaque": opaque, "positional": positional, "incompatible": incompatible,
        "type-error": failing, "runtime-error": failing, "empty": failing,
    }
    callback = callbacks[failure]
    visual = await world.start(world.visual(SimpleNamespace(_generate_one=callback) if callback else None))
    await request_contact(world, suggest_image=True)
    assert invocation.await_count == int(failure in {"type-error", "runtime-error", "empty"})
    world.channel.send_image.assert_not_called()
    world.manager.add_message_pair.assert_awaited_once()
    assert world.manager.add_message_pair.await_args.args[2]["content"] == "\n".join(SEGMENTS[:2])
    row, = (await route_ok(world, visual, "GET", "logs"))["items"]
    assert set(row) == DELIVERY_FIELDS | {"scene_hint_preview", "fallback_reason"}
    assert (row["kind"], row["status"], row["summary"], row["scene_hint_preview"]) == (
        "image", "failed", "", "码头灯塔",
    )
    assert explanation in row["fallback_reason"] == row["reason"]
    raw_log = world.logger.log_path.read_text(encoding="utf-8")
    records = [json.loads(line) for line in raw_log.splitlines()]
    warning, = [item for item in records if item["event"] == "image.fallback"]
    assert explanation in warning["message"] and "已送达的文字照常保留" in warning["message"]
    assert untrusted not in raw_log + json.dumps(row, ensure_ascii=False)
    assert await world.db.get_proactive_counts() == {"text": 1, "image": 0}


@pytest.mark.parametrize(
    ("change", "before_generation", "reason"),
    [
        ("disabled", True, "停用"), ("target", True, "标识"),
        ("disabled", False, "停用"), ("target", False, "标识"),
        ("reordered", False, "索引"), ("removed", False, "索引"), ("channel", False, "通道不可用"),
    ],
)
@pytest.mark.asyncio
async def test_visual_rechecks_index_and_reference_without_retargeting(world, change, before_generation, reason):
    alternate = binding(52, is_primary=True)
    await change_bindings(world, ROLE, alternate, world.first)

    async def revise_targets():
        target = world.first
        if change == "disabled":
            target = target.model_copy(update={"enabled": False})
        elif change == "target":
            target = target.model_copy(update={"target_id": "99"})
        elif change == "channel":
            world.registry.set_channel_enabled(target.channel_type, False)
            return
        order = {
            "reordered": (target, alternate), "removed": (alternate,),
        }.get(change, (alternate, target))
        await change_bindings(world, ROLE, *order)

    generator = AsyncMock()

    async def generate(*, prompt):
        await generator(prompt)
        await revise_targets()
        return IMAGE

    visual = await world.start(world.visual(generate))
    if before_generation:
        await revise_targets()
    await request_image(world, target_binding_index=1, target_binding_ref=TargetBindingRef.from_binding(world.first))
    assert generator.await_count == int(not before_generation)
    world.channel.send_image.assert_not_called()
    world.manager.add_message_pair.assert_not_called()
    row, = (await route_ok(world, visual, "GET", "logs"))["items"]
    assert row["status"] == "skipped" and reason in row["reason"]
    assert await world.db.get_proactive_counts() == {"text": 0, "image": 0}


@pytest.mark.asyncio
async def test_visual_accepts_key_rotation_on_same_locked_target(world):
    backup = binding(53, is_primary=True)
    await change_bindings(world, ROLE, backup, world.first)
    rotated = world.first.model_copy(update={"api_key": uuid4().hex})

    async def generate(*, prompt):
        await change_bindings(world, ROLE, backup, rotated)
        return IMAGE

    await world.start(world.visual(generate))
    await request_image(
        world, target_binding_index=1, target_binding_ref=TargetBindingRef.from_binding(world.first),
        caption_hint="给你看看灯塔。",
    )
    world.channel.send_image.assert_awaited_once_with(rotated, IMAGE, "nai-image.png", "给你看看灯塔。")
    world.manager.get_curr_conversation_id.assert_awaited_once_with(world.first.bound_session_umo)
    assert len(world.manager.history) == 1


@pytest.mark.parametrize("failed_step", ["upload", "send", None], ids=["upload-failed", "send-failed", "delivered"])
@pytest.mark.asyncio
async def test_visual_uses_real_delivery_confirmation_for_history_and_quota(world, monkeypatch, failed_step):
    """真实三步通道协议替换 HTTP 边界，分别模拟上传失败和最终发送未确认。"""
    channel = VoceChatDMChannel()
    world.registry.unregister_channel(channel.channel_type)
    world.registry.register_channel(channel)
    prepare = "/api/bot/file/prepare"
    upload = "/api/bot/file/upload"
    send = f"/api/bot/send_to_user/{world.first.target_id}"
    responses = {
        prepare: ("fixture-file-id", 0),
        upload: ({} if failed_step == "upload" else {"path": "fixture/image.png"}, 0),
        send: (None, 0),
    }
    request_spy = AsyncMock(side_effect=lambda method, path, *args, **kwargs: responses[path])
    if failed_step == "send":
        async def fail_send(method, path, *args, **kwargs):
            if path == send:
                raise OSError("离线通道没有确认送达")
            return responses[path]

        request_spy.side_effect = fail_send
    monkeypatch.setattr(channel, "_request", request_spy)
    await world.db.update_world_state({"max_images_per_day": 1})
    generator = AsyncMock(return_value=IMAGE)
    visual = await world.start(world.visual(SimpleNamespace(_generate_one=generator)))
    try:
        await request_image(world)
        expected_paths = [prepare, upload] if failed_step == "upload" else [prepare, upload, send]
        assert [entry.args[1] for entry in request_spy.await_args_list] == expected_paths
        generator.assert_awaited_once()
        counts = await world.db.get_proactive_counts()
        if failed_step is not None:
            assert counts == {"text": 0, "image": 0}
            world.manager.get_curr_conversation_id.assert_not_called()
            world.manager.add_message_pair.assert_not_called()
            return

        cid, = world.manager.history
        world.manager.new_conversation.assert_awaited_once_with(world.first.bound_session_umo)
        assert world.manager.history[cid] == pair(
            "[系统情境：测试观测员发来一张现场照片：码头灯塔]",
            "这是我拍下的照片，画面里是码头灯塔。",
        )
        world.manager.add_message_pair.assert_awaited_once()
        assert counts == {"text": 0, "image": 1}
        await request_image(world, character_id=OTHER)
        generator.assert_awaited_once()
        skipped, sent = (await route_ok(world, visual, "GET", "logs"))["items"]
        assert (skipped["status"], sent["status"], sent["wall_date"]) == ("skipped", "sent", "2026-01-15")
        assert "配额" in skipped["reason"]
        world.wall.value += timedelta(seconds=30)
        await request_image(world)
        assert generator.await_count == 2 and world.manager.add_message_pair.await_count == 2
        world.manager.new_conversation.assert_awaited_once()
        assert await world.db.get_proactive_counts(wall_date="2026-01-16") == {"text": 0, "image": 1}
    finally:
        await channel.close()


@pytest.mark.asyncio
async def test_delivery_logs_share_pagination_filters_validation_and_redaction(world):
    proactive = await world.start(world.proactive())
    nai = SimpleNamespace(_generate_one=AsyncMock(return_value=IMAGE))
    visual = await world.start(world.visual(nai))
    credential = world.first.api_key
    downstream_value = uuid4().hex
    world.actor.side_effect = feedback(segments=[f"角色正文 {credential}", SEGMENTS[1]])
    await request_contact(world, reason=f"导演摘要 {credential}")
    await request_image(world, scene_hint=f"现场描述 Bearer {downstream_value}", caption_hint=f"说明 Bearer {downstream_value}")
    historical = world.now() - timedelta(days=1)
    await world.db.record_proactive_log(OTHER, kind="image", status="skipped", at=historical, reason="旧记录")

    def insert_legacy(conn, _):
        conn.execute(
            "INSERT INTO proactive_logs "
            "(character_id, kind, status, sent_at_iso, wall_date, is_dry_run) VALUES (?, ?, ?, ?, ?, ?)",
            (OTHER, "text", "dry_run", "2026-01-14T23:59:30+08:00", "2026-01-14", 1),
        )

    await world.db._write(insert_legacy)
    rows = await route_ok(world, proactive, "GET", "logs")
    assert rows["total"] == 4 and set(rows) == {"items", "total"}
    image, message, _, _ = rows["items"]
    assert [item["kind"] for item in rows["items"][:2]] == ["image", "text"]
    assert image["sent_at_iso"] == message["sent_at_iso"] and image["id"] > message["id"]
    assert all(set(item) == DELIVERY_FIELDS for item in rows["items"])
    assert all(type(item["answered"]) is bool and type(item["is_dry_run"]) is bool for item in rows["items"])
    assert (await route_ok(world, proactive, "GET", "logs", query={"page": "2", "page_size": "1"})) == {
        "items": [message], "total": 4,
    }
    combined_filter = {"character_id": ROLE, "status": "sent", "wall_date": "2026-01-15"}
    assert await route_ok(world, proactive, "GET", "logs", query=combined_filter) == {
        "items": [image, message], "total": 2,
    }
    legacy, = (await route_ok(world, proactive, "GET", "logs", query={"status": "dry_run"}))["items"]
    assert legacy["is_dry_run"] is True and legacy["event_id"] == legacy["trace_id"] == ""

    images = await route_ok(world, visual, "GET", "logs")
    current, old = images["items"]
    assert images["total"] == 2
    assert all(set(item) == DELIVERY_FIELDS | {"scene_hint_preview", "fallback_reason"} for item in images["items"])
    assert {key: current[key] for key in DELIVERY_FIELDS} == image
    assert current["scene_hint_preview"] == f"现场描述 Bearer {REDACTED}"
    assert old["scene_hint_preview"] == old["fallback_reason"] == current["fallback_reason"] == ""
    assert await route_ok(world, visual, "GET", "logs", query={"page": 2, "page_size": 1}) == {
        "items": [old], "total": 2,
    }
    assert await route_ok(world, visual, "GET", "logs", query=combined_filter) == {"items": [current], "total": 1}
    assert await route_ok(world, visual, "GET", "logs", query={"page": 3, "page_size": 1}) == {
        "items": [], "total": 2,
    }
    assert credential not in json.dumps(rows) and downstream_value not in json.dumps(images)
    assert REDACTED in message["summary"] and REDACTED in message["reason"]
    assert downstream_value not in image["summary"]
    raw_logs = world.logger.log_path.read_text(encoding="utf-8")
    assert credential not in raw_logs and downstream_value not in raw_logs
    assert IMAGE.decode() not in json.dumps(images)

    for module in (proactive, visual):
        for query in (
            {"status": "missing"}, {"wall_date": "2026-02-30"}, {"page": 0}, {"page": True},
            {"page": "1.5"}, {"page_size": 101}, {"character_id": ""}, {"kind": "image"},
        ):
            status, data = await route(world, module, "GET", "logs", query=query)
            assert (status, data["code"]) == (400, "INVALID_REQUEST")
    quota = await route_ok(world, proactive, "GET", "quota")
    assert (quota["text_used"], quota["image_used"]) == (1, 1)
    status, data = await route(world, proactive, "GET", "quota", query={"wall_date": "2026-01-15"})
    assert (status, data["code"]) == (400, "INVALID_REQUEST")


@pytest.mark.parametrize("kind", ["chat", "proactive", "visual"])
@pytest.mark.parametrize("fail_setup", [False, True], ids=["normal", "partial"])
@pytest.mark.asyncio
async def test_m5_module_lifecycle_releases_registrations_and_subscriptions(world, monkeypatch, kind, fail_setup):
    nai = SimpleNamespace(_generate_one=AsyncMock(return_value=IMAGE), close=AsyncMock(), aclose=AsyncMock())
    factories = {"chat": world.chat, "proactive": world.proactive, "visual": lambda: world.visual(nai)}
    module = factories[kind]()
    modules_before = world.registry.get_modules()
    interceptors_before = world.registry.get_prompt_interceptors()
    providers_before = world.registry.get_media_providers()
    events = {
        "chat": (EventNames.CHAT_IDLE_SUMMARY,),
        "proactive": (EventNames.WORLD_PROACTIVE_REQUESTED, EventNames.CHAT_BEFORE_LLM),
        "visual": (EventNames.WORLD_MEDIA_REQUESTED,),
    }[kind]
    baseline = {event: tuple(world.bus._subscriptions[event]) for event in events}
    on = world.bus.on
    attempted = []

    def fail_last_subscription(event, handler, priority=0):
        attempted.append(event)
        assert world.registry.get_module(module.id) is module
        if kind == "chat":
            assert module in world.registry.get_prompt_interceptors()
        if kind == "visual":
            assert world.registry.get_media_provider("nai_image") is module
        if event == events[-1]:
            if kind == "proactive":
                # 主动联系会在订阅前登记撤销动作，验证第二次订阅已写入也能回收。
                on(event, handler, priority)
            raise RuntimeError("离线订阅注册故障")
        return on(event, handler, priority)

    try:
        if fail_setup:
            with monkeypatch.context() as patch:
                patch.setattr(world.bus, "on", fail_last_subscription)
                with pytest.raises(RuntimeError, match="离线订阅注册故障"):
                    await module.setup()
            assert attempted == list(events)
            assert world.registry.get_modules() == modules_before
            assert {event: tuple(world.bus._subscriptions[event]) for event in events} == baseline
        else:
            await module.setup()
            await module.setup()
            assert world.registry.get_module(module.id) is module
            assert all(len(world.bus._subscriptions[event]) == len(baseline[event]) + 1 for event in events)
    finally:
        await asyncio.gather(module.teardown(), module.teardown())
    assert world.registry.get_modules() == modules_before
    assert world.registry.get_prompt_interceptors() == interceptors_before
    assert world.registry.get_media_providers() == providers_before
    assert {event: tuple(world.bus._subscriptions[event]) for event in events} == baseline
    nai.close.assert_not_called()
    nai.aclose.assert_not_called()


@pytest.mark.parametrize("kind", ["chat", "proactive"])
@pytest.mark.asyncio
async def test_m5_teardown_cancels_own_in_flight_work(world, kind):
    chat = kind == "chat"
    module = await world.start(world.chat() if chat else world.proactive())
    entered, release, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def hold_actor(*args, **kwargs):
        entered.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    world.actor.side_effect = hold_actor
    event = EventNames.CHAT_IDLE_SUMMARY if chat else EventNames.WORLD_PROACTIVE_REQUESTED
    other_subscriber = AsyncMock()
    world.bus.on(event, other_subscriber)
    notification = idle(world, pair(PROMISE, "收到。")) if chat else request_contact(world)
    publisher = asyncio.create_task(notification)
    try:
        await asyncio.wait_for(entered.wait(), timeout=3)
        await asyncio.wait_for(module.teardown(), timeout=3)
        done, pending = await asyncio.wait({publisher}, timeout=3)
        assert done == {publisher} and not pending
        publisher.result()
    finally:
        release.set()
        await asyncio.gather(publisher, return_exceptions=True)
    assert cancelled.is_set()
    other_subscriber.assert_awaited_once()
    assert await watermark(world) is None
    assert await world.db.get_proactive_counts() == {"text": 0, "image": 0}


@pytest.mark.asyncio
async def test_m5_event_bus_round_trip_preserves_target_and_filters_paired_history(world):
    """三个卡带只通过真实总线、共享内核和宿主成对回调协作。"""
    chat = await world.start(world.chat())
    proactive = await world.start(world.proactive())
    await change_bindings(world, ROLE, binding(54, is_primary=True), world.first)
    calls = []

    async def send_text(target, text):
        calls.append(("text", target, text))
        return True

    async def generate(*, prompt, apply_outfit=True):
        calls.append(("generate", world.manager.add_message_pair.await_count, apply_outfit))
        return IMAGE

    async def send_image(target, image, filename, caption):
        calls.append(("image", target, caption))
        return True

    async def actor(purpose, prompt, schema, **options):
        if "segments" in schema.model_fields:
            return await actor_result(purpose, prompt, schema, **options)
        calls.append(("idle", json.loads(prompt)))
        return await feedback(mood="期待", todos=[{"content": PROMISE}])(purpose, prompt, schema, **options)

    world.actor.side_effect = actor
    world.channel.send_text.side_effect = send_text
    world.channel.send_image.side_effect = send_image
    visual = await world.start(world.visual(SimpleNamespace(_generate_one=generate)))
    media = AsyncMock()
    world.bus.on(EventNames.WORLD_MEDIA_REQUESTED, media, priority=1)
    await request_contact(world, target_binding_index=1, suggest_image=True)
    media.assert_awaited_once()
    payload, = media.await_args.args
    assert payload.target_binding_index == 1
    assert payload.target_binding_ref == TargetBindingRef.from_binding(world.first)
    caption = "这是我拍下的照片，画面里是码头灯塔。"
    assert calls == [
        ("text", world.first, SEGMENTS[0]), ("text", world.first, SEGMENTS[1]),
        ("generate", 1, False), ("image", world.first, caption),
    ]
    cid, = world.manager.history
    world.manager.new_conversation.assert_awaited_once_with(world.first.bound_session_umo)
    assert world.manager.history[cid] == (
        pair("[系统情境：索拉里斯加密终端收到来自测试观测员的新联络]", "\n".join(SEGMENTS[:2]))
        + pair("[系统情境：测试观测员发来一张现场照片：码头灯塔]", caption)
    )
    assert [entry.args[0] for entry in world.manager.add_message_pair.await_args_list] == [cid, cid]
    assert (await world.db.get_character_proactive_state(ROLE))["consecutive_unreplied"] == 1

    request = SimpleNamespace(system_prompt="原始宿主提示词")
    await host_before_llm(world, request, ROLE, world.first.bound_session_umo)
    assert (await world.db.get_character_proactive_state(ROLE))["consecutive_unreplied"] == 0
    history = world.manager.history[cid]
    history.extend(pair(PROMISE, "好，我在观测站等你。"))
    await idle(world, history)
    await idle(world, history)
    assert calls[-1] == ("idle", [{"user": PROMISE, "assistant": "好，我在观测站等你。"}])
    assert world.actor.await_count == 2
    assert (await watermark(world))["last_message_count"] == 6
    assert (await world.db.get_character(ROLE)).mood == "期待"
    todo, = (await route_ok(world, chat, "GET", "todos"))["items"]
    assert todo["content"] == PROMISE and todo["character_id"] == ROLE
    assert (await route_ok(world, visual, "GET", "logs"))["total"] == 1
    quota = await route_ok(world, proactive, "GET", "quota")
    assert (quota["text_used"], quota["image_used"]) == (1, 1)

@pytest.mark.asyncio
async def test_idle_in_flight_rejects_restore_without_backup(world):
    """模型调用在真实调度区间内挂起；读档必须在模型获准继续之前返回冲突。"""
    await world.start(world.chat())
    snapshot = await world.db.create_snapshot("反哺前")
    before = await world.db.list_snapshots()
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold_actor(*args, **kwargs):
        entered.set()
        await release.wait()
        return await feedback(mood="已赴约")(*args, **kwargs)

    world.actor.side_effect = hold_actor
    task = asyncio.create_task(idle(world, pair(PROMISE, "明天见。")))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        status, response = await asyncio.wait_for(world.console.dispatch(
            "POST", "console/snapshots/restore", body={"snapshot_id": snapshot["id"]},
        ), 5)
        assert (status, response["code"]) == (409, "TICK_IN_PROGRESS")
        assert await world.db.list_snapshots() == before
        assert await watermark(world) is None
    finally:
        release.set()
        await asyncio.wait_for(task, 5)
    assert (await watermark(world))["last_message_count"] == 2
    assert (await world.db.get_character(ROLE)).mood == "已赴约"


@pytest.mark.asyncio
async def test_restore_in_flight_rejects_idle_and_preserves_watermark(world, monkeypatch):
    """读档事务在工作线程内停住，反哺应立即拒绝；恢复后只允许消费新增消息。"""
    chat = await world.start(world.chat())
    snapshot = await world.db.create_snapshot("水位建立前")
    old = pair(PROMISE, "明天见。")
    await idle(world, old)
    previous = await watermark(world)
    new = pair("今晚我负责巡查码头灯塔", "记下了。")
    payload = ChatIdleSummaryPayload(character_id=ROLE, session_umo=world.first.bound_session_umo,
                                     messages=old + new, trace_id="fixture-lock")

    # 合并剧情字段发生在目标校验及保护备份之后，此处已进入真实恢复事务。
    entered, release = asyncio.Event(), Event()
    loop = asyncio.get_running_loop()
    merge = world.db._merge_snapshot_state

    def hold_transaction(conn, tables):
        loop.call_soon_threadsafe(entered.set)
        if not release.wait(15):
            raise TimeoutError("测试未释放读档事务")
        return merge(conn, tables)

    monkeypatch.setattr(world.db, "_merge_snapshot_state", hold_transaction)
    task = asyncio.create_task(world.db.rollback_snapshot(snapshot["id"]))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        with pytest.raises(DatabaseError) as busy:
            await asyncio.wait_for(chat._apply_idle_summary(payload), 5)
        assert (busy.value.status_code, busy.value.code) == (409, "TICK_IN_PROGRESS")
        world.actor.assert_awaited_once()
    finally:
        release.set()
        restored = await asyncio.wait_for(task, 5)
    assert restored["restored_id"] == snapshot["id"]
    assert await watermark(world) == previous
    await chat._apply_idle_summary(payload)
    await chat._apply_idle_summary(payload)
    assert world.actor.await_count == 2
    assert json.loads(world.actor.await_args.args[1]) == [{"user": new[0]["content"], "assistant": new[1]["content"]}]
    assert (await watermark(world))["last_message_count"] == 4
