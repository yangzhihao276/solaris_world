"""M2 运行底座与 M6 控制台的离线回归。

使用固定墙钟、pytest 临时 SQLite 数据库及进程内模型替身。VoceChat
请求仅发送到本机临时端口，控制台契约从实际静态资源读取。
"""

import asyncio
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from random import Random
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiohttp
from aiohttp import web
import pytest
import pytest_asyncio
from pydantic import BaseModel, TypeAdapter, ValidationError, field_validator
from pydantic_core import PydanticCustomError

from kernel.assets import AssetStore
from kernel.channels import (
    TargetBindingRef, VoceChatDMChannel, resolve_target_binding, select_target_binding,
)
from kernel.clock import WeatherEngine, WorldClock
from kernel.console_service import ConsoleService
from kernel.contracts import WorldDayEndedPayload
from kernel.database import WorldDatabase
from kernel.event_bus import EventBus
from kernel.llm_router import LlmProviderResponse, LlmRouter, LlmRouterError
from kernel.logger import API_KEY_CONFIGURED, REDACTED, StructuredLogger
from kernel.models import (
    ChannelBinding, CharacterProfile, LocationNode, PlayerProfile, RegionPack, VisualProfile, WorldState,
)
from kernel.registry import Registry


WALL_TIME = datetime(2026, 1, 15, 15, 59, 30, tzinfo=timezone.utc)
WORLD_TIME = "2040-03-01T23:00:00+08:00"
ROLE = "fixture_m2_role"
HUB = "fixture_m2_hub"
REGION = "fixture_m2_region"
SESSION = "fixture_m2_session"
PURPOSES = ("director", "actor", "compiler", "fixture_cartographer")
PROVIDERS = ("fixture_default", "fixture_primary", "fixture_alternate")
CREDENTIAL = "fixture-example-credential"
USAGE = {"prompt_tokens": 4, "completion_tokens": 3, "total_tokens": 7}


@pytest.fixture
def wall():
    """固定在东八区午夜前，允许调用桩在任意边界推进墙钟。"""
    return SimpleNamespace(value=WALL_TIME)


@pytest_asyncio.fixture
async def world(tmp_path, wall):
    """创建可读档的最小世界，使用实际数据库、日志、总线和注册表。"""
    def now():
        return wall.value

    logger = StructuredLogger(tmp_path, log_level="DEBUG", now=now)
    bus = EventBus(logger)
    db = WorldDatabase(tmp_path, bus, now=now)
    registry = Registry(logger)
    assets = AssetStore(tmp_path)
    console = ConsoleService(db, registry, logger, assets, now=now)
    try:
        await db.initialize()
        await db.save_region(RegionPack(id=REGION, name="测试大区", locations=[
            LocationNode(id=HUB, region_id=REGION, name="测试枢纽", atmosphere="安静", node_type="hub"),
        ]))
        await db.update_world_state({"world_time_iso": WORLD_TIME, "player_location_id": HUB})
        await db.save_player_profile(PlayerProfile(name="测试玩家", home_location_id=HUB))
        yield SimpleNamespace(
            db=db, bus=bus, logger=logger, registry=registry, assets=assets, console=console, now=now,
        )
    finally:
        try:
            await db.close()
        finally:
            await logger.aclose()


async def console_ok(console, method, path, **request):
    """通过真实控制台分发入口检查成功状态并取回响应。"""
    status, data = await console.dispatch(method, f"console/{path}", **request)
    assert status == 200, data
    return data


def test_clock_normalizes_wall_time_and_rejects_naive_datetime(wall):
    """使用东八区自然日，显式参数与注入墙钟同样拒绝无时区值。"""
    clock = WorldClock(lambda: wall.value)
    assert clock.wall_time().isoformat() == "2026-01-15T23:59:30+08:00"
    assert clock.wall_date() == "2026-01-15"
    assert clock.wall_date(at=wall.value + timedelta(seconds=30)) == "2026-01-16"
    naive = wall.value.replace(tzinfo=None)
    with pytest.raises(ValueError, match="必须带时区"):
        WorldClock(lambda: naive)
    with pytest.raises(ValueError, match="必须带时区"):
        clock.wall_time(naive)
    with pytest.raises(ValueError, match="必须带时区"):
        clock.wall_date(at=naive)


@pytest.mark.parametrize(("mode", "speed", "stored_mode", "world_minutes"), [
    ("realtime", 1, "realtime", 30),
    ("scaled", 1, "accelerated", 30),
    ("scaled", 48, "accelerated", 1440),
    ("paused", 48, "paused", 0),
])
@pytest.mark.asyncio
async def test_clock_mode_only_changes_world_progress(world, wall, mode, speed, stored_mode, world_minutes):
    """同一现实冷却、反哺、心跳和图文配额在所有世界倍率下使用相同边界。"""
    data = await console_ok(world.console, "POST", "settings/save", body={"world_settings": {
        "clock_mode": mode, "speed_multiplier": speed, "tick_interval_minutes": 15,
        "chat_idle_summary_minutes": 10, "proactive_cooldown_minutes": 10,
        "max_proactive_per_day": 1, "max_images_per_day": 1,
    }})
    state = await world.db.get_world_state()
    assert (data["world_state"]["clock_mode"], state.clock_mode, state.speed_multiplier) == (
        mode, stored_mode, speed,
    )
    clock = WorldClock(world.now)
    advanced = clock.advance(state, last_aligned_at=wall.value - timedelta(minutes=30))
    assert datetime.fromisoformat(advanced.world_time_iso) == (
        datetime.fromisoformat(WORLD_TIME) + timedelta(minutes=world_minutes)
    )
    await world.db.update_world_state({"world_time_iso": advanced.world_time_iso})
    last_message = wall.value - timedelta(minutes=10) + timedelta(seconds=1)
    assert not clock.idle_summary_due(state, last_message)
    assert clock.proactive_cooldown_remaining_minutes(state, last_message.isoformat()) == 1
    assert clock.heartbeat_schedule(state).effective_tick_interval_minutes == 15
    assert clock.heartbeat_schedule(state).regular_heartbeat_enabled is (mode != "paused")

    for kind in ("text", "image"):
        await world.db.record_proactive_log(ROLE, kind=kind)
    status = await console_ok(world.console, "GET", "status")
    assert status["today_proactive_count"] == state.max_proactive_per_day == 1
    assert status["today_image_count"] == state.max_images_per_day == 1
    wall.value += timedelta(seconds=1)
    assert clock.idle_summary_due(state, last_message)
    assert clock.proactive_cooldown_remaining_minutes(state, last_message.isoformat()) == 0
    wall.value += timedelta(seconds=29)
    assert await world.db.get_proactive_counts(wall_date=clock.wall_date()) == {"text": 0, "image": 0}
    status = await console_ok(world.console, "GET", "status")
    assert (status["today_proactive_count"], status["today_image_count"]) == (0, 0)


def test_clock_quiet_hours_and_player_activity_patch(wall):
    """跨午夜勿扰包含起点且排除终点，同刻关闭，演练活动返回空补丁。"""
    clock = WorldClock(lambda: wall.value)
    state = WorldState(world_time_iso=WORLD_TIME, quiet_hours_start="23:00", quiet_hours_end="01:00")
    for hh_mm, active in (("22:59", False), ("23:00", True), ("00:00", True), ("00:59", True), ("01:00", False)):
        at = datetime.fromisoformat(f"2026-01-16T{hh_mm}:00+08:00").astimezone(timezone.utc)
        assert clock.quiet_hours_active(state, at=at) is active
        disabled = state.model_copy(update={"quiet_hours_end": "23:00"})
        assert not clock.quiet_hours_active(disabled, at=at)
    assert clock.player_activity_patch(dry_run=True) == {}
    activity = clock.player_activity_patch(dry_run=False)
    assert activity == {"last_player_activity_at_iso": "2026-01-15T23:59:30+08:00"}
    assert state.last_player_activity_at_iso == ""
    updated = WorldState.model_validate(state.model_dump() | activity)
    assert updated.last_player_activity_at_iso == activity["last_player_activity_at_iso"]


@pytest.mark.parametrize(("mode", "base", "multiplier", "expected"), [
    ("realtime", 90, 1.01, 91),
    ("accelerated", 120, 48.0, 1440),
    ("paused", 120, 48.0, 1440),
])
@pytest.mark.asyncio
async def test_heartbeat_matches_console_cruise(world, wall, mode, base, multiplier, expected):
    """无活动按首次启用时间起算，有活动优先，暂停仍报告按分钟取整的间隔。"""
    state = await world.db.update_world_state({
        "clock_mode": mode, "tick_interval_minutes": base, "low_power_idle_hours": 2,
        "low_power_multiplier": multiplier, "last_player_activity_at_iso": "",
    })
    enabled_at = wall.value
    wall.value += timedelta(hours=2, seconds=-1)
    clock = WorldClock(world.now)
    for advance, interval in ((0, base), (1, expected)):
        wall.value += timedelta(seconds=advance)
        schedule = clock.heartbeat_schedule(state, cruise_enabled_at=enabled_at)
        status = await console_ok(world.console, "GET", "status")
        assert (schedule.low_power_mode, schedule.effective_tick_interval_minutes) == (
            status["low_power_mode"], status["effective_tick_interval_minutes"],
        ) == (bool(advance), interval)
        assert schedule.regular_heartbeat_enabled is (mode != "paused")
    assert not clock.heartbeat_schedule(state).low_power_mode
    active = await world.db.update_world_state(clock.player_activity_patch())
    assert not clock.heartbeat_schedule(active, cruise_enabled_at=enabled_at).low_power_mode
    assert (await console_ok(world.console, "GET", "status"))["effective_tick_interval_minutes"] == base


@pytest.mark.asyncio
async def test_clock_publishes_one_validated_day_ended_payload(world):
    """两小时的 48 倍推进合并四次跨日，并经总线严格校验后只投递一次。"""
    clock = WorldClock(world.now)
    state = WorldState(world_time_iso=WORLD_TIME, clock_mode="accelerated", speed_multiplier=48)
    notice = AsyncMock()
    world.bus.on("world.day.ended", notice)
    assert clock.advance(state).day_ended_payload("fixture-day") is None
    advanced = clock.advance(state, last_aligned_at=world.now() - timedelta(hours=2))
    assert advanced.day_changed and advanced.world_time_iso == "2040-03-05T23:00:00+08:00"
    payload = advanced.day_ended_payload("fixture-day", dry_run=True)
    assert isinstance(payload, WorldDayEndedPayload)
    assert payload.model_dump() == {
        "ended_world_date": "2040-03-01", "new_world_date": "2040-03-05",
        "skipped_days": 3, "trace_id": "fixture-day", "dry_run": True,
    }
    with pytest.raises(ValidationError) as invalid:
        await world.bus.publish("world.day.ended", payload.model_dump() | {"skipped_days": "3"})
    assert invalid.value.errors()[0]["loc"] == ("skipped_days",)
    notice.assert_not_called()
    await world.bus.publish("world.day.ended", payload)
    notice.assert_awaited_once_with(payload)


@pytest.mark.parametrize("mode", ["realtime", "accelerated", "paused"])
def test_clock_restart_realigns_with_at_most_one_catchup(wall, mode):
    """长停机只建议一次补跑，消费对齐基准后重算无补跑，暂停也更新基准。"""
    speed = 48 if mode == "accelerated" else 1
    state = WorldState(world_time_iso=WORLD_TIME, clock_mode=mode, speed_multiplier=speed)
    clock = WorldClock(lambda: wall.value)
    first = clock.align_after_restart(state, last_aligned_at=wall.value - timedelta(days=3))
    assert first.should_run_catch_up_tick is (mode != "paused")
    expected = datetime.fromisoformat(WORLD_TIME)
    if mode != "paused":
        expected += timedelta(days=3 * speed)
    assert datetime.fromisoformat(first.advance.world_time_iso) == expected
    assert first.advance.aligned_at == wall.value
    restarted = state.model_copy(update={"world_time_iso": first.advance.world_time_iso})
    second = clock.align_after_restart(restarted, last_aligned_at=first.advance.aligned_at)
    assert not second.should_run_catch_up_tick and not second.advance.day_changed
    assert second.advance.world_time_iso == first.advance.world_time_iso
    assert not clock.align_after_restart(restarted).should_run_catch_up_tick


def test_open_weather_and_location_anomaly_validate_through_models():
    """开放天气可严格往返，局部覆盖和无音区启停各自更新，清除后继承全球。"""
    weather = WeatherEngine(Random(0))
    state = WorldState(world_time_iso=WORLD_TIME)
    world = weather.evolve_global(state, candidates="极光潮")
    assert state.global_weather == "clear"
    assert WorldState.model_validate(world.model_dump(), strict=True).global_weather == "极光潮"
    assert weather.evolve_global(world).global_weather == "极光潮"
    node = LocationNode(id=HUB, region_id=REGION, name="测试枢纽", atmosphere="安静")
    assert weather.effective_weather(world, node) == "极光潮"
    local = weather.evolve_location(node, weather_candidates=("晶雾",), anomaly_candidates=(True,))
    assert LocationNode.model_validate_json(local.model_dump_json(), strict=True) == local
    assert weather.effective_weather(world, local) == "晶雾" and local.tacet_anomaly is True
    assert node.current_weather is None and node.tacet_anomaly is False
    cleared = weather.evolve_location(local, weather_candidates=(None,), anomaly_candidates=(False,))
    assert LocationNode.model_validate(cleared.model_dump(), strict=True).tacet_anomaly is False
    assert cleared.current_weather is None and weather.effective_weather(world, cleared) == "极光潮"
    for model, data in (
        (WorldState, world.model_dump() | {"global_weather": 1}),
        (LocationNode, cleared.model_dump() | {"current_weather": False}),
        (LocationNode, cleared.model_dump() | {"tacet_anomaly": "true"}),
    ):
        with pytest.raises(ValidationError):
            model.model_validate(data, strict=True)


class SceneOutput(BaseModel):
    """测试模型输出包含可自由取值的好感变化与正文。"""

    affection_delta: int
    message: str = ""


def provider_replies(*responses):
    """模拟 Provider 在发起后按顺序返回响应或抛出异常。"""
    pending = iter(responses)

    async def generate(prompt, *, system_prompt, session_umo, on_dispatch):
        on_dispatch()
        response = next(pending)
        if isinstance(response, Exception):
            raise response
        return response

    return generate


@pytest.fixture
def llm(world):
    """登记首发和扩展用途，通过离线网关装配实际路由器与控制台。"""
    providers = {name: SimpleNamespace(provider_id=name, generate=AsyncMock()) for name in PROVIDERS}

    async def resolve(provider_id, *, session_umo):
        return providers.get(provider_id or PROVIDERS[0])

    async def list_providers():
        return [{"id": name, "label": name, "driver_type": "fixture"} for name in providers]

    gateway = SimpleNamespace(resolve_provider=AsyncMock(side_effect=resolve), list_providers=list_providers)
    world.registry.register_module(SimpleNamespace(
        id="mod_fixture_m2", route_namespace="fixture_m2", name="测试用途", description="离线用途声明",
        ui_panels=list, settings_schema=list,
        llm_purposes=lambda: [{"key": key, "label": key, "desc": "测试路由"} for key in PURPOSES],
    ))
    router = LlmRouter(world.db, gateway, logger=world.logger, now=world.now)
    console = ConsoleService(
        world.db, world.registry, world.logger, world.assets,
        llm_router=router, list_providers=router.list_providers, now=world.now,
    )
    return SimpleNamespace(
        gateway=gateway, providers=providers, default=providers[PROVIDERS[0]], router=router, console=console,
    )


async def save_routes(llm, routes):
    """从正式设置入口保存用途路由，并检查设置响应中的投影。"""
    response = await console_ok(llm.console, "POST", "settings/save", body={
        "world_settings": {"model_routes": routes},
    })
    assert all(response["world_state"]["model_routes"][key] == value for key, value in routes.items())


@pytest.mark.asyncio
async def test_llm_routes_first_release_extensions_and_empty_fallback(llm):
    """各用途使用配置的模型，缺省与显式空串通过宿主会话选默认模型。"""
    routing = dict(zip(PURPOSES, (PROVIDERS[1], PROVIDERS[2], "", PROVIDERS[1]), strict=True))
    await save_routes(llm, routing)
    async def respond(prompt, *, system_prompt, session_umo, on_dispatch):
        on_dispatch()
        return LlmProviderResponse(text=prompt)

    for provider in llm.providers.values():
        provider.generate.side_effect = respond

    for purpose, configured in (*routing.items(), ("fixture_unconfigured", "")):
        result = await llm.router.call_text(purpose, "正文", session_umo=SESSION)
        assert result.value == "正文" and result.trace["provider_id"] == (configured or PROVIDERS[0])
        llm.gateway.resolve_provider.assert_awaited_with(configured, session_umo=SESSION)

    await save_routes(llm, {"director": PROVIDERS[2]})
    result = await llm.router.call_text("director", "热更新")
    assert result.trace["provider_id"] == PROVIDERS[2]
    await save_routes(llm, {"director": ""})
    assert (await llm.router.call_text("director", "默认")).trace["provider_id"] == PROVIDERS[0]


@pytest.mark.asyncio
async def test_llm_repair_uses_latest_console_route(llm):
    """首次返回前从控制台切换路由，修复重试立即交给新 Provider。"""
    _, initial, replacement = llm.providers.values()
    await save_routes(llm, {"actor": initial.provider_id})

    async def switch_before_reply(prompt, *, system_prompt, session_umo, on_dispatch):
        on_dispatch()
        await save_routes(llm, {"actor": replacement.provider_id})
        return LlmProviderResponse(text="无法解析的上游原文")

    initial.generate.side_effect = switch_before_reply
    replacement.generate.side_effect = provider_replies(LlmProviderResponse(text='{"affection_delta": 9}'))
    result = await llm.router.call_json("actor", "原任务", SceneOutput, system_prompt="规则", session_umo=SESSION)
    assert result.value.affection_delta == 9
    initial.generate.assert_awaited_once()
    replacement.generate.assert_awaited_once()
    prompt, = replacement.generate.await_args.args
    assert prompt.startswith("原任务") and "上一次响应无法解析" in prompt
    assert "无法解析的上游原文" not in prompt
    assert replacement.generate.await_args.kwargs["system_prompt"] == "规则"
    assert replacement.generate.await_args.kwargs["session_umo"] == SESSION
    assert [
        (attempt["provider_id"], attempt["error_code"]) for attempt in result.trace["attempts"]
    ] == [(initial.provider_id, "LLM_INVALID_JSON"), (replacement.provider_id, "")]


@pytest.mark.parametrize("prefix", [
    "<think>思考</think>",
    "<thinking>外层<reasoning>中层<think>内层</think></reasoning></thinking>",
    '先前草稿 {"affection_delta": 0}</reasoning>',
    "先前草稿</thinking>",
    "先前草稿</think>",
])
@pytest.mark.asyncio
async def test_llm_strips_reasoning_and_keeps_tags_inside_json(llm, prefix):
    """剥离三类标签和孤立结束符，保留带转义引号的 JSON 字符串内容。"""
    payload = {"affection_delta": 9001, "message": '保留 "<think></think>" <thinking></thinking> </reasoning>'}
    fence = chr(96) * 3
    raw = f"{prefix}\r\n说明 [草稿]\r\n{fence}json\r\n{json.dumps(payload)}\r\n{fence}\r\n尾注"
    llm.default.generate.side_effect = provider_replies(LlmProviderResponse(text=raw))
    result = await llm.router.call_json("actor", "生成对象", SceneOutput)
    assert result.value.model_dump() == payload
    llm.default.generate.assert_awaited_once()


@pytest.mark.parametrize(("schema", "malformed", "valid", "expected"), [
    (SceneOutput, '{"affection_delta":"-9001"}', '{"affection_delta":-9001}', SceneOutput(affection_delta=-9001)),
    (TypeAdapter(dict[str, int]), '{"affection_delta":true}', '{"affection_delta":9001}', {"affection_delta": 9001}),
    (TypeAdapter(list[int]), '[-9001,"9001"]', '[-9001,9001]', [-9001, 9001]),
], ids=["base-model", "adapter-object", "adapter-array"])
@pytest.mark.asyncio
async def test_llm_strict_validation_repairs_types_without_clamping(llm, schema, malformed, valid, expected):
    """三个类型入口拒绝类型强制转换，修复后大幅正负数原值透传。"""
    llm.default.generate.side_effect = provider_replies(
        LlmProviderResponse(text=malformed), LlmProviderResponse(text=valid),
    )
    result = await llm.router.call_json("actor", "生成结构", schema)
    assert result.value == expected
    assert [item["error_code"] for item in result.trace["attempts"]] == ["LLM_INVALID_OUTPUT", ""]
    assert llm.default.generate.await_count == 2


@pytest.mark.parametrize(("response", "code"), [
    ('{"affection_delta":', "LLM_INVALID_JSON"),
    ('{"affection_delta":NaN}', "LLM_INVALID_JSON"),
    ('{"affection_delta":Infinity}', "LLM_INVALID_JSON"),
    ('{"affection_delta":-Infinity}', "LLM_INVALID_JSON"),
    ('{"affection_delta":"9"}', "LLM_INVALID_OUTPUT"),
])
@pytest.mark.asyncio
async def test_llm_abandons_json_repair_after_two_invalid_attempts(llm, response, code):
    """语法、非标准数值或字段失配至多修复一次，第二次错误使用稳定错误码。"""
    invalid = LlmProviderResponse(text=response)
    llm.default.generate.side_effect = provider_replies(invalid, invalid)
    with pytest.raises(LlmRouterError) as error:
        await llm.router.call_json("actor", "生成数值", TypeAdapter(dict[str, float]))
    assert error.value.code == code
    assert [item["error_code"] for item in error.value.trace["attempts"]] == [code, code]
    assert llm.default.generate.await_count == 2


@pytest.mark.asyncio
async def test_llm_validation_diagnostics_redact_dynamic_keys_and_custom_errors(world, llm):
    class Patch(BaseModel, extra="forbid"):
        label: str

        @field_validator("label")
        @classmethod
        def check_label(cls, value):
            if value != "valid":
                raise PydanticCustomError(value, "private validator message")
            return value

    llm.default.generate.side_effect = provider_replies(
        LlmProviderResponse(text='[{"private_id":{"label":"private_rule","private_extra":"private_value"}}]'),
        LlmProviderResponse(text='[{"private_id":{"label":"valid"}}]'),
    )
    result = await llm.router.call_json("actor", "private user prompt", TypeAdapter(list[dict[str, Patch]]))
    expected = [
        {"field_path": f"0.{REDACTED}.label", "rule_type": "custom_error"},
        {"field_path": f"0.{REDACTED}.{REDACTED}", "rule_type": "extra_forbidden"},
    ]
    raw = world.logger.log_path.read_text(encoding="utf-8")
    log, = [row for row in map(json.loads, raw.splitlines()) if row["module"] == "llm_router"]
    assert log["detail"]["attempts"][0]["validation_errors"] == expected
    assert result.trace["attempts"][0]["validation_errors"] == expected
    repair_hint = llm.default.generate.await_args.args[0].removeprefix("private user prompt")
    for private in ("private_id", "private_rule", "private_extra", "private_value", "private validator message"):
        assert private not in raw and private not in repair_hint
    assert "private user prompt" not in raw


@pytest.mark.parametrize(("response", "code"), [
    (LlmProviderResponse(text="<think>仅思考</think> \t"), "LLM_EMPTY_TEXT"),
    (RuntimeError("离线上游故障"), "LLM_PROVIDER_FAILED"),
    (LlmProviderResponse(text="离线上游拒绝", refused=True), "LLM_PROVIDER_REFUSED"),
])
@pytest.mark.asyncio
async def test_llm_does_not_repair_text_empty_or_provider_failures(world, llm, response, code):
    """空文本和已发起的 Provider 故障或拒绝只请求并记账一次。"""
    llm.default.generate.side_effect = provider_replies(response)
    with pytest.raises(LlmRouterError) as error:
        await llm.router.call_text("director", "离线探测")
    assert error.value.code == code
    assert [item["error_code"] for item in error.value.trace["attempts"]] == [code]
    llm.default.generate.assert_awaited_once()
    assert (await world.db.get_llm_usage_today())["call_count"] == 1


@pytest.mark.parametrize("during_repair", [False, True], ids=["first-request", "shared-repair"])
@pytest.mark.asyncio
async def test_llm_timeout_cancels_initial_request_or_repair_at_shared_deadline(
    world, llm, monkeypatch, during_repair,
):
    """首次单独超时或两次合计超时都取消当次 Provider，并结算已发请求。"""
    loop = asyncio.get_running_loop()
    monotonic = loop.time
    offset = 0
    cleanup = []

    async def generate(prompt, *, system_prompt, session_umo, on_dispatch):
        nonlocal offset
        on_dispatch()
        if during_repair and not offset:
            offset = 60
            return LlmProviderResponse(text="待修复")
        offset = 110
        try:
            # 推进虚拟单调钟后交还循环，使真实 asyncio 超时回调可以取消本协程。
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            return LlmProviderResponse(text='{"affection_delta": 7}')
        except asyncio.CancelledError:
            cleanup.append("Provider 已取消")
            raise

    llm.default.generate.side_effect = generate
    router = LlmRouter(world.db, llm.gateway, now=world.now, timeout_seconds=100)
    tasks = asyncio.all_tasks()
    with monkeypatch.context() as patch:
        patch.setattr(loop, "time", lambda: monotonic() + offset)
        with pytest.raises(LlmRouterError) as error:
            await router.call_json("actor", "生成结构", SceneOutput)
    assert error.value.code == "LLM_TIMEOUT"
    codes = ["LLM_INVALID_JSON", "LLM_TIMEOUT"] if during_repair else ["LLM_TIMEOUT"]
    assert [item["error_code"] for item in error.value.trace["attempts"]] == codes
    assert llm.default.generate.await_count == len(codes) and cleanup == ["Provider 已取消"]
    assert (await world.db.get_llm_usage_today())["call_count"] == len(codes)
    assert asyncio.all_tasks() == tasks


@pytest.mark.asyncio
async def test_llm_external_cancellation_propagates_without_repair_or_pending_tasks(world, llm):
    """外部取消原样传出，Provider 完成清理且已发起调用仍结算一次。"""
    entered, cleaned = asyncio.Event(), asyncio.Event()

    async def generate(prompt, *, system_prompt, session_umo, on_dispatch):
        on_dispatch()
        entered.set()
        try:
            await asyncio.Future()
        finally:
            cleaned.set()

    llm.default.generate.side_effect = generate
    tasks = asyncio.all_tasks()
    task = asyncio.create_task(llm.router.call_json("actor", "生成结构", SceneOutput))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        task.cancel("测试外部取消")
        with pytest.raises(asyncio.CancelledError, match="测试外部取消"):
            await task
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert cleaned.is_set() and task.cancelled()
    llm.default.generate.assert_awaited_once()
    assert asyncio.all_tasks() == tasks
    assert (await world.db.get_llm_usage_today())["call_count"] == 1


@pytest.mark.asyncio
async def test_llm_usage_keeps_dispatch_day_atomic_counts_and_survives_restore(tmp_path, wall, world, llm):
    """跨现实午夜结算发起日，并发和修复逐次记账，重开库及回档保留历史。"""
    snapshot = await world.db.create_snapshot("调用前快照")
    yesterday = wall.value

    async def cross_midnight(prompt, *, system_prompt, session_umo, on_dispatch):
        on_dispatch()
        wall.value += timedelta(seconds=30)
        return LlmProviderResponse(text="午夜后返回", usage=USAGE)

    llm.default.generate.side_effect = cross_midnight
    assert (await llm.router.call_text("director", "跨日")).value == "午夜后返回"
    old = {"call_count": 1, **USAGE}
    assert await world.db.get_llm_usage_today(at=yesterday) == {
        "date": "2026-01-15", **old, "by_purpose": {"director": old},
    }
    assert (await world.db.get_llm_usage_today())["call_count"] == 0

    # 等所有请求都标记发起后一起放行，确保待结算用量来自并行的 Provider 调用。
    count = 8
    dispatched = 0
    all_dispatched = asyncio.Event()

    async def parallel_reply(prompt, *, system_prompt, session_umo, on_dispatch):
        nonlocal dispatched
        on_dispatch()
        dispatched += 1
        if dispatched == count:
            all_dispatched.set()
        await asyncio.wait_for(all_dispatched.wait(), 5)
        return LlmProviderResponse(text="完成", usage={"prompt_tokens": 2, "completion_tokens": 1})

    llm.default.generate.side_effect = parallel_reply
    replies = await asyncio.gather(*(llm.router.call_text("actor", "并发") for _ in range(count)))
    assert all(result.trace["attempts"][0]["usage"] == {
        "prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 0,
    } for result in replies)
    llm.default.generate.side_effect = provider_replies(
        LlmProviderResponse(text="待修复", usage={"prompt_tokens": 3}),
        LlmProviderResponse(text='{"affection_delta":0}'),
    )
    fixed = await llm.router.call_json("compiler", "生成结构", SceneOutput)
    assert fixed.trace["attempts"][1]["usage"] is None

    current = {
        "date": "2026-01-16", "call_count": count + 2, "prompt_tokens": count * 2 + 3,
        "completion_tokens": count, "total_tokens": 0,
        "by_purpose": {
            "actor": {"call_count": count, "prompt_tokens": count * 2, "completion_tokens": count, "total_tokens": 0},
            "compiler": {"call_count": 2, "prompt_tokens": 3, "completion_tokens": 0, "total_tokens": 0},
        },
    }
    assert await world.db.get_llm_usage_today() == current
    for path in ("bootstrap", "status"):
        assert (await console_ok(llm.console, "GET", path))["llm_usage_today"] == current

    await world.db.close()
    reopened = WorldDatabase(tmp_path, now=world.now)
    try:
        await reopened.initialize()
        assert await reopened.get_llm_usage_today() == current
        await reopened.rollback_snapshot(snapshot["id"])
        assert await reopened.get_llm_usage_today() == current
        assert await reopened.get_llm_usage_today(at=yesterday) == {
            "date": "2026-01-15", **old, "by_purpose": {"director": old},
        }
    finally:
        await reopened.close()


@pytest.mark.asyncio
async def test_llm_dry_run_and_pre_dispatch_failure_do_not_write(world, llm):
    """演练、网关无 Provider 和本地准备失败都不留下账本或结构化日志。"""
    before = await world.db.get_llm_usage_today()
    llm.default.generate.side_effect = provider_replies(LlmProviderResponse(text="演练成功", usage=USAGE))
    result = await llm.router.call_text("director", "演练", dry_run=True)
    assert result.value == "演练成功" and result.trace["attempts"][0]["usage"] == USAGE

    async def prepare_fails(prompt, *, system_prompt, session_umo, on_dispatch):
        raise RuntimeError(f"Bearer {CREDENTIAL}")

    llm.default.generate.side_effect = prepare_fails
    with pytest.raises(LlmRouterError) as failure:
        await llm.router.call_json("director", "未发起", SceneOutput)
    assert (failure.value.code, failure.value.trace["attempts"]) == ("LLM_PROVIDER_FAILED", [])
    assert llm.default.generate.await_count == 2
    llm.gateway.resolve_provider.side_effect = None
    llm.gateway.resolve_provider.return_value = None
    with pytest.raises(LlmRouterError) as missing:
        await llm.router.call_text("actor", "选择失败")
    assert (missing.value.code, missing.value.trace["attempts"]) == ("LLM_PROVIDER_UNAVAILABLE", [])
    assert llm.default.generate.await_count == 2
    assert await world.db.get_llm_usage_today() == before
    assert not world.logger.log_path.exists()


@pytest.mark.asyncio
async def test_llm_trace_logs_and_real_console_probe_redact_credentials(world, llm):
    """控制台调试门禁阻止请求，成功或失败诊断及持久结构化日志均脱敏。"""
    console = llm.console
    body = {"purpose": "director"}
    status, denied = await console.dispatch("POST", "console/debug/llm/test", body=body)
    assert (status, denied["code"]) == (403, "DEBUG_MODE_REQUIRED")
    llm.default.generate.assert_not_called()
    await console_ok(console, "POST", "settings/save", body={"world_settings": {"debug_mode": True}})

    preview = {"message": f"连接成功 Bearer {CREDENTIAL}"}
    llm.default.generate.side_effect = provider_replies(
        LlmProviderResponse(text="业务正文", model=f"Bearer {CREDENTIAL}", usage=USAGE),
        LlmProviderResponse(text=json.dumps(preview), usage=USAGE),
        LlmProviderResponse(text='{"message":"未上报用量"}'),
        RuntimeError(f"Bearer {CREDENTIAL}"),
    )
    result = await llm.router.call_text(
        "director", f"Bearer {CREDENTIAL}", trace_id=f"Bearer {CREDENTIAL}",
    )
    assert result.trace["attempts"][0]["model"] == f"Bearer {REDACTED}"
    assert result.trace["trace_id"] == f"Bearer {REDACTED}"
    ok = await console_ok(console, "POST", "debug/llm/test", body=body)
    assert ok["ok"] is True and ok["usage"] == USAGE
    assert ok["sample_preview"] == f"连接成功 Bearer {REDACTED}"
    optional = await console_ok(console, "POST", "debug/llm/test", body=body)
    assert optional["ok"] is True and "usage" not in optional
    failed = await console_ok(console, "POST", "debug/llm/test", body=body)
    assert failed["ok"] is False and failed["sample_preview"] == "" and "usage" not in failed
    assert llm.default.generate.await_count == 4

    raw = world.logger.log_path.read_text(encoding="utf-8")
    records = [json.loads(line) for line in raw.splitlines()]
    assert len([row for row in records if row["module"] == "llm_router"]) == 4
    assert REDACTED in raw and "业务正文" not in raw
    assert CREDENTIAL not in raw + json.dumps([result.trace, ok, optional, failed])


def bot_binding(uid=42, **changes):
    """构造无真实凭据的绑定，签名校验由测试服务代替。"""
    claims = json.dumps({"uid": uid + 100}).encode("utf-8")
    synthetic_credential = (bytes(32) + claims).hex()
    return ChannelBinding(**({
        "bot_uid": uid + 100, "target_id": str(uid), "bound_session_umo": f"{SESSION}_{uid}",
        "api_key": synthetic_credential,
    } | changes))


def test_select_target_binding_primary_fallback_index_and_image_capability():
    """通道与绑定都须启用，图片筛选和显式索引共享发送资格规则。"""
    registry = Registry()
    channel = VoceChatDMChannel()
    registry.register_channel(channel)
    registry.register_channel(SimpleNamespace(channel_type="fixture_text", supports_image=False))

    def get_channel(kind):
        return registry.get_channel(kind, enabled_only=True)

    disabled = bot_binding(41, enabled=False)
    first = bot_binding(42)
    primary = bot_binding(43, channel_type="fixture_text", is_primary=True)
    bindings = [disabled, first, primary]
    assert select_target_binding(bindings, get_channel) == (2, "")
    assert select_target_binding(bindings, get_channel, 1) == (1, "")
    assert select_target_binding(bindings, get_channel, require_image=True) == (1, "")
    assert select_target_binding(bindings, get_channel, channel_type="vocechat_dm") == (1, "")
    for index in (0, 3, -1, True):
        selected, reason = select_target_binding(bindings, get_channel, index)
        assert selected is None and reason
    selected, reason = select_target_binding(bindings, get_channel, 2, require_image=True)
    assert selected is None and "不支持图片" in reason
    registry.set_channel_enabled("fixture_text", False)
    assert select_target_binding(bindings, get_channel) == (1, "")
    assert select_target_binding([disabled], get_channel)[0] is None


def test_resolve_target_binding_checks_locked_identity_and_current_eligibility():
    """目标标识、原索引及资格变更均拒绝，密钥热更新后返回最新绑定。"""
    registry = Registry()
    channel = VoceChatDMChannel()
    registry.register_channel(channel)
    registry.register_channel(SimpleNamespace(channel_type="fixture_text", supports_image=False))

    def get_channel(kind):
        return registry.get_channel(kind, enabled_only=True)

    original = bot_binding()
    other = bot_binding(43)
    ref = TargetBindingRef.from_binding(original)
    assert original.api_key not in ref.model_dump_json()
    rotated = bot_binding(api_key=f"{CREDENTIAL}-rotated")
    assert resolve_target_binding([other, rotated], 1, ref, get_channel, require_image=True) == (rotated, "")

    for change in (
        {"channel_type": "fixture_text"}, {"bot_uid": 999}, {"target_id": "99"},
        {"bound_session_umo": "fixture_drift"}, {"enabled": False}, {"api_key": ""},
    ):
        changed = original.model_copy(update=change)
        binding, reason = resolve_target_binding([other, changed], 1, ref, get_channel)
        assert binding is None and reason
    for bindings, index in (([original], 1), ([original, other], 1), ([original], -1), ([original], True)):
        binding, reason = resolve_target_binding(bindings, index, ref, get_channel)
        assert binding is None and reason
    text_only = bot_binding(channel_type="fixture_text")
    assert resolve_target_binding(
        [text_only], 0, TargetBindingRef.from_binding(text_only), get_channel, require_image=True,
    )[0] is None
    registry.set_channel_enabled("vocechat_dm", False)
    binding, reason = resolve_target_binding([original], 0, ref, get_channel)
    assert binding is None and "不可用" in reason


PREPARE = "/api/bot/file/prepare"
UPLOAD = "/api/bot/file/upload"
BODY = b"\x89PNG\r\n\x1a\nfixture-image"
FILENAME = "fixture.png"


@pytest_asyncio.fixture
async def voce_server():
    """在回环临时端口记录真实 HTTP 请求，可暂停准备步骤或返回指定故障。"""
    stub = SimpleNamespace(
        requests=[], fail_path=None, fail_status=503, hold_key=None,
        prepare_entered=asyncio.Event(), release_prepare=asyncio.Event(),
    )

    async def handle(request):
        key = request.headers.get("x-api-key")
        record = SimpleNamespace(
            method=request.method, path=request.path, key=key, query=dict(request.query),
            content_type=request.headers.get("Content-Type", ""), body=None,
        )
        stub.requests.append(record)
        if request.path == stub.fail_path:
            if stub.fail_status == 307:
                return web.Response(status=307, headers={"Location": "/fixture-redirect"})
            return web.Response(status=stub.fail_status, text=f"模拟上游回显 {key}")
        if request.path == PREPARE:
            record.body = await request.json()
            if key == stub.hold_key:
                stub.prepare_entered.set()
                await stub.release_prepare.wait()
            return web.json_response("fixture-file-id")
        if request.path == UPLOAD:
            reader = await request.multipart()
            record.body = []
            async for field in reader:
                record.body.append((field.name, field.filename, bytes(await field.read())))
            return web.json_response({"path": "fixture-upload/fixture.png"})
        if request.path.startswith("/api/bot/user/"):
            uid = int(request.match_info["uid"])
            return web.json_response({"uid": uid, "is_bot": uid in {142, 143}})
        record.body = await request.read()
        if request.path.startswith("/api/bot/send_to_user/") and record.content_type not in {"text/plain", "vocechat/file"}:
            return web.Response(status=415)
        return web.Response(status=200)

    app = web.Application()
    app.router.add_get("/api/bot/user/{uid}", handle)
    app.router.add_route("*", "/{path:.*}", handle)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        (host, port), = runner.addresses
        stub.url = f"http://{host}:{port}"
        yield stub
    finally:
        stub.release_prepare.set()
        await runner.cleanup()


@pytest_asyncio.fixture
async def voce_channel(voce_server, world):
    """为每个测试创建共享通道，退出时关闭自有会话。"""
    channel = VoceChatDMChannel(voce_server.url, logger=world.logger)
    try:
        yield channel
    finally:
        await channel.close()


@pytest.mark.asyncio
async def test_vocechat_concurrent_bots_share_pool_and_keep_per_request_credentials(voce_server, voce_channel):
    """两个 Bot 并发图文与探测，换钥立即用于新请求，整笔在途上传沿用旧钥。"""
    old, other = bot_binding(42), bot_binding(43)
    rotated = bot_binding(42, api_key=f"{CREDENTIAL}-rotated")
    voce_server.hold_key = old.api_key
    image = asyncio.create_task(voce_channel.send_image(old, BODY, FILENAME))
    try:
        await asyncio.wait_for(voce_server.prepare_entered.wait(), 5)
        assert not image.done()
        # 以实际 ClientSession 身份复核并发请求复用同一连接池。
        session = voce_channel._session
        text, health, rotated_text = await asyncio.gather(
            voce_channel.send_text(other, "另一 Bot 的正文"),
            voce_channel.health_check(other),
            voce_channel.send_text(rotated, "换钥后的正文"),
        )
        assert text is True and health["ok"] is True and rotated_text is True
        assert voce_channel._session is session and isinstance(session, aiohttp.ClientSession)
    finally:
        voce_server.release_prepare.set()
        image_result, = await asyncio.gather(image, return_exceptions=True)
    assert image_result is True
    assert voce_channel._session is session
    rows = voce_server.requests
    assert Counter((row.method, row.path, row.key) for row in rows) == Counter([
        ("POST", PREPARE, old.api_key), ("POST", UPLOAD, old.api_key),
        ("POST", "/api/bot/send_to_user/42", old.api_key),
        ("POST", "/api/bot/send_to_user/42", rotated.api_key),
        ("POST", "/api/bot/send_to_user/43", other.api_key),
        ("GET", "/api/bot/user/143", other.api_key),
        ("GET", "/api/bot/user/43", other.api_key),
    ])
    old_requests = [row for row in rows if row.key == old.api_key]
    assert [row.path for row in old_requests] == [PREPARE, UPLOAD, "/api/bot/send_to_user/42"]
    prepare, upload, send = old_requests
    assert prepare.body == {"content_type": "image/png", "filename": FILENAME}
    assert upload.content_type.split(";")[0] == "multipart/form-data"
    assert upload.body == [
        ("file_id", None, b"fixture-file-id"), ("chunk_data", FILENAME, BODY), ("chunk_is_last", None, b"true"),
    ]
    assert send.content_type == "vocechat/file"
    assert json.loads(send.body) == {"path": "fixture-upload/fixture.png"}
    outgoing = {row.key: row.body for row in rows if row.content_type.startswith("text/plain")}
    assert outgoing == {other.api_key: "另一 Bot 的正文".encode(), rotated.api_key: "换钥后的正文".encode()}
    health_rows = [row for row in rows if row.method == "GET"]
    assert {row.query["uid"] for row in health_rows} == {"143", "43"}


@pytest.mark.parametrize("changes", [
    pytest.param({}, id="matching-bot-uid"),
    pytest.param({"bot_uid": None}, id="legacy-no-bot-uid"),
    pytest.param({"api_key": CREDENTIAL}, id="opaque-key"),
    pytest.param({"api_key": (bytes(32) + b'{"uid":true}').hex()}, id="no-integer-owner"),
])
@pytest.mark.asyncio
async def test_vocechat_0541_accepts_two_text_messages_then_image(voce_server, voce_channel, changes):
    """本地预检通过后直接投递，保留旧版服务要求的 Content-Type 和 UTF-8 正文。"""
    binding = bot_binding(**changes)
    texts = ("第一段文字", "第二段文字")
    for text in texts:
        assert await voce_channel.send_text(binding, text) is True
    assert await voce_channel.send_image(binding, BODY, FILENAME) is True
    send_path = "/api/bot/send_to_user/42"
    assert [(row.method, row.path) for row in voce_server.requests] == [
        ("POST", path) for path in (send_path, send_path, PREPARE, UPLOAD, send_path)
    ]
    assert all(row.key == binding.api_key for row in voce_server.requests)
    delivered = [row for row in voce_server.requests if row.path == send_path]
    assert [row.content_type for row in delivered] == ["text/plain", "text/plain", "vocechat/file"]
    assert [row.body for row in delivered[:2]] == [text.encode("utf-8") for text in texts]
    assert json.loads(delivered[2].body) == {"path": "fixture-upload/fixture.png"}


@pytest.mark.parametrize(("send_method", "args"), [
    ("send_text", ("测试文字",)),
    ("send_image", (BODY, FILENAME)),
], ids=["text", "image"])
@pytest.mark.asyncio
async def test_vocechat_ordinary_delivery_rejects_key_owner_mismatch_before_requests(
    world, voce_server, voce_channel, send_method, args,
):
    binding = bot_binding(bot_uid=143)
    assert await getattr(voce_channel, send_method)(binding, *args) is False
    assert voce_server.requests == []
    assert voce_channel._session is None
    raw = world.logger.log_path.read_text(encoding="utf-8")
    failure, = [row for row in map(json.loads, raw.splitlines()) if row["module"] == "vocechat_dm"]
    assert failure["message"] == "VoceChat Bot UID 与 API 密钥归属不一致"
    assert binding.api_key not in raw


@pytest.mark.parametrize(("fail_path", "expected"), [(PREPARE, [PREPARE]), (UPLOAD, [PREPARE, UPLOAD])])
@pytest.mark.asyncio
async def test_vocechat_image_stops_after_failed_prepare_or_upload(voce_server, voce_channel, fail_path, expected):
    """准备或上传返回失败时立即停止，已发送步骤始终使用对应 Bot 密钥。"""
    voce_server.fail_path = fail_path
    binding = bot_binding()
    assert await voce_channel.send_image(binding, BODY, FILENAME) is False
    assert [row.path for row in voce_server.requests] == expected
    assert all(row.key == binding.api_key and row.method == "POST" for row in voce_server.requests)


@pytest.mark.asyncio
async def test_vocechat_health_is_read_only_and_handshake_is_explicit(voce_server, voce_channel):
    """健康检查只 GET 核验 Bot 与收件人，显式握手才发送消息。"""
    target = bot_binding()
    assert (await voce_channel.health_check(target))["ok"] is True
    expected = [("GET", f"/api/bot/user/{uid}", {"uid": str(uid)}, target.api_key) for uid in (142, 42)]
    assert [(row.method, row.path, row.query, row.key) for row in voce_server.requests] == expected
    assert (await voce_channel.send_test_handshake(target))["ok"] is True
    assert [(row.method, row.path, row.query, row.key) for row in voce_server.requests[:-1]] == expected * 2
    sent = voce_server.requests[-1]
    assert (sent.method, sent.path, sent.key) == ("POST", "/api/bot/send_to_user/42", target.api_key)
    assert "握手" in sent.body.decode("utf-8")


@pytest.mark.parametrize(("bot_uid", "expected_detail"), [
    (42, "机器人身份核验"),
    (143, "API 密钥归属不一致"),
])
@pytest.mark.asyncio
async def test_vocechat_rejects_wrong_bot_identity_before_sending(voce_server, voce_channel, bot_uid, expected_detail):
    binding = bot_binding(bot_uid=bot_uid)
    for check in (voce_channel.health_check, voce_channel.send_test_handshake):
        result = await check(binding)
        assert result["ok"] is False and expected_detail in result["detail_zh"]
    assert [(row.method, row.query) for row in voce_server.requests] == [
        ("GET", {"uid": str(bot_uid)}), ("GET", {"uid": str(bot_uid)}),
    ]


@pytest.mark.parametrize("changes", [
    {"api_key": ""}, {"api_key": API_KEY_CONFIGURED}, {"target_id": ""},
    {"target_id": "不是 UID"}, {"target_id": "0"}, {"enabled": False},
])
def test_vocechat_binding_validation_rejects_incomplete_inputs(changes):
    """缺少 Bot 凭据、无效 UID 或停用绑定无法进入发信。"""
    channel = VoceChatDMChannel()
    assert channel.binding_error(bot_binding()) is None
    result = channel.binding_error(bot_binding(**changes))
    assert isinstance(result, str) and result


@pytest.mark.parametrize(("base_url", "reason"), [
    ("ftp://127.0.0.1:3000", "HTTP"),
    ("http://127.0.0.1:8080", "webhook"),
    ("http://127.0.0.1:8081", "webhook"),
])
def test_vocechat_rejects_invalid_scheme_and_webhook_ports(base_url, reason):
    """在适配器装配时拒绝非法地址，验证过程不建立会话。"""
    with pytest.raises(ValueError, match=reason):
        VoceChatDMChannel(base_url)


@pytest.mark.asyncio
async def test_vocechat_does_not_follow_redirect_with_bot_credentials(voce_server, voce_channel):
    """服务端重定向为显式失败，跳转目标不会收到携带 Bot 凭据的请求。"""
    voce_server.fail_path = "/api/bot/user/142"
    voce_server.fail_status = 307
    assert (await voce_channel.health_check(bot_binding()))["ok"] is False
    assert [row.path for row in voce_server.requests] == [voce_server.fail_path]


@pytest.mark.asyncio
async def test_vocechat_owned_session_close_is_shared_and_terminal(voce_server, voce_channel, monkeypatch):
    """并发关闭等待同一个会话释放，停机后的发信与探测不能重新创建连接池。"""
    target = bot_binding()
    assert (await voce_channel.health_check(target))["ok"] is True
    session = voce_channel._session
    close = session.close
    closing, allow_close = asyncio.Event(), asyncio.Event()

    async def close_session():
        closing.set()
        await allow_close.wait()
        await close()

    tracked_close = AsyncMock(side_effect=close_session)
    monkeypatch.setattr(session, "close", tracked_close)
    first = asyncio.create_task(voce_channel.close())
    second_started = asyncio.Event()

    async def close_again():
        second_started.set()
        await voce_channel.close()

    second = asyncio.create_task(close_again())
    try:
        await asyncio.wait_for(closing.wait(), 5)
        await asyncio.wait_for(second_started.wait(), 5)
        assert not first.done() and not second.done()
    finally:
        allow_close.set()
        await asyncio.gather(first, second)
    await voce_channel.close()
    tracked_close.assert_awaited_once()
    assert session.closed
    assert await voce_channel.send_text(target, "停机后") is False
    assert (await voce_channel.health_check(target))["ok"] is False
    assert len(voce_server.requests) == 2 and voce_channel._session is None


@pytest.mark.asyncio
async def test_vocechat_borrowed_session_remains_open(voce_server):
    """关闭通道只解除借用，外部 ClientSession 仍能使用。"""
    async with aiohttp.ClientSession() as external:
        channel = VoceChatDMChannel(voce_server.url, session=external)
        try:
            assert (await channel.health_check(bot_binding()))["ok"] is True
            await asyncio.gather(channel.close(), channel.close())
            assert not external.closed
            assert await channel.send_text(bot_binding(), "停机后") is False
            async with external.get(f"{voce_server.url}/api/bot/user/42") as response:
                assert await response.json() == {"uid": 42, "is_bot": False}
        finally:
            await channel.close()


@pytest.mark.asyncio
async def test_vocechat_real_console_probe_gate_success_failure_and_safe_logs(world, voce_server, voce_channel):
    """已注册的真实适配器受调试门禁保护，探测失败不回显上游正文或绑定密钥。"""
    binding = bot_binding()
    world.registry.register_channel(voce_channel)
    await world.db.save_character(CharacterProfile(
        id=ROLE, name="测试角色", personality="冷静", current_location_id=HUB,
        visual=VisualProfile(danbooru_name_hint="测试角色"), channel_bindings=[binding],
    ))
    request = {"character_id": ROLE, "binding_index": 0}
    status, denied = await world.console.dispatch("POST", "console/debug/channel/test", body=request)
    assert (status, denied["code"]) == (403, "DEBUG_MODE_REQUIRED")
    assert voce_server.requests == []
    await console_ok(world.console, "POST", "settings/save", body={"world_settings": {"debug_mode": True}})
    ok = await console_ok(world.console, "POST", "debug/channel/test", body=request)
    assert ok["ok"] is True
    voce_server.fail_path, voce_server.fail_status = "/api/bot/user/42", 401
    failed = await console_ok(world.console, "POST", "debug/channel/test", body=request)
    assert failed["ok"] is False and "鉴权" in failed["detail_zh"]
    assert [(row.method, row.path) for row in voce_server.requests] == [
        ("GET", "/api/bot/user/142"), ("GET", "/api/bot/user/42"),
        ("GET", "/api/bot/user/142"), ("GET", "/api/bot/user/42"),
    ]
    raw = world.logger.log_path.read_text(encoding="utf-8")
    assert any(json.loads(line)["event"] == "health_check" for line in raw.splitlines())
    assert binding.api_key not in raw + json.dumps([denied, ok, failed])


CONSOLE_ROOT = Path(__file__).resolve().parents[1] / "views/world_console"
PANELS = (
    "js/map_view.js", "js/panels/chronicle.js", "js/panels/characters.js",
    "js/panels/compiler.js", "js/panels/settings.js",
)
CONSOLE_FILES = (
    "index.html", "styles/tokens.css", "styles/app.css",
    "js/api.js", "js/store.js", "js/shell.js", *PANELS,
)
RESOURCE_TAG = re.compile(r"""<(?:script|link)\b(?:[^>'"]|"[^"]*"|'[^']*')*>""", re.IGNORECASE)
SCRIPT_CONTENT = re.compile(r"<script\b[^>]*>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
CSS_IMPORT = re.compile(r"@import\b[^;{}]*", re.IGNORECASE)
EXTERNAL_URL = re.compile(r"""https?://|(?:^|["'=\s(])//""", re.IGNORECASE)
MODULE_SPECIFIER = re.compile(r"""\b(?:import\s*(?:\(\s*)?|from\s*)(["'\x60])([^"'\x60]+)\1""")


class ConsoleResources(HTMLParser):
    """提取 HTML 中的脚本与样式资源，兼容属性换行和不同引号。"""

    def __init__(self):
        """记录需要继承鉴权前缀的模块和样式入口。"""
        super().__init__()
        self.styles = []
        self.modules = []
        self.inline_module = False

    def handle_starttag(self, tag, attrs):
        """按标签属性区分样式和外部或内联入口模块。"""
        fields = dict(attrs)
        if tag == "link" and "stylesheet" in (fields.get("rel") or "").lower().split():
            self.styles.append(fields.get("href"))
        if tag == "script" and (fields.get("type") or "").lower() == "module":
            if "src" in fields:
                self.modules.append(fields["src"])
            else:
                self.inline_module = True

    def handle_data(self, data):
        if self.inline_module:
            self.modules.extend(specifier for _, specifier in MODULE_SPECIFIER.findall(data))

    def handle_endtag(self, tag):
        if tag == "script":
            self.inline_module = False


@pytest.fixture(scope="module")
def console_files():
    """从规定的 11 个路径读取实际发布内容，UTF-8 解码失败直接报告。"""
    return {name: (CONSOLE_ROOT / name).read_text(encoding="utf-8") for name in CONSOLE_FILES}


def test_console_static_files_and_relative_entry_points(console_files):
    """核对全部交付资源，入口样式和模块均从当前鉴权目录相对加载。"""
    assert len(console_files) == 11 and all(source.strip() for source in console_files.values())
    resources = ConsoleResources()
    resources.feed(console_files["index.html"])
    resources.close()
    assert {"./styles/tokens.css", "./styles/app.css"} <= set(resources.styles)
    assert "./js/shell.js" in resources.modules
    for path in resources.styles + resources.modules:
        assert path and path.startswith("./") and ".." not in path.split("/")


def test_console_static_files_do_not_load_external_scripts_or_styles(console_files):
    """检查实际交付内容中的资源标签、样式导入和 JS 模块说明符。"""
    for name, source in console_files.items():
        tag_sources = RESOURCE_TAG.findall(source) + SCRIPT_CONTENT.findall(source)
        candidates = [unescape(tag_source) for tag_source in tag_sources] + CSS_IMPORT.findall(source)
        if name.endswith(".js"):
            candidates += [specifier for _, specifier in MODULE_SPECIFIER.findall(source)]
        assert not [resource for resource in candidates if EXTERNAL_URL.search(resource)], name


@pytest.mark.parametrize("panel", PANELS)
def test_console_panels_define_own_lifecycle_and_do_not_import_peers(console_files, panel):
    """每块面板自己定义并导出生命周期，静态、动态导入及重导出不能指向其他面板。"""
    source = console_files[panel]
    exports = re.findall(r"^\s*export\b([^\r\n]*)", source, flags=re.MULTILINE)
    names = []
    for declaration in exports:
        lifecycle = re.match(r"\s+(?:async\s+)?function\s+(mount|unmount)\s*\(", declaration)
        assert lifecycle is not None, (panel, declaration)
        names.append(lifecycle.group(1))
    assert sorted(names) == ["mount", "unmount"]
    peer_stems = {Path(name).stem for name in PANELS if name != panel}
    for _, module in MODULE_SPECIFIER.findall(source):
        module_path = re.split(r"[?#]", module, maxsplit=1)[0]
        assert Path(module_path).stem not in peer_stems, (panel, module)
