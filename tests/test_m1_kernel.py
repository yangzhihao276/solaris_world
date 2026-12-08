"""M1 内核离线回归。

控制台走真实路由入口，数据库、日志和素材组件均使用 pytest 临时目录。
固定墙钟用于巡航与现实日统计，外部适配器使用离线替身。
"""

import asyncio
import base64
import hashlib
import inspect
import json
import sqlite3
import statistics
import time
import zlib
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from pydantic import ValidationError

from kernel import assets, contracts
from kernel.assets import AssetError, AssetStore
from kernel.console_service import ConsoleService
from kernel.contracts import EventNames, PLAYER_ID, RouteSpec
from kernel.database import DatabaseError, DatabaseStorageError, WorldDatabase
from kernel.event_bus import EventBus
from kernel.logger import API_KEY_CONFIGURED, REDACTED, LoggerStorageError, StructuredLogger, tail_lines
from kernel.models import (
    ChannelBinding, CharacterProfile, LocationNode, PlayerProfile, PlayerTodo, RegionPack,
    RelationEdge, SecretDiary, SettingFieldSpec, StoryArc, TargetBindingRef, UIPanelSpec,
    VisualProfile, WorldEvent, WorldState,
)
from kernel.registry import PromptInterceptContext, Registry
from modules.base import WorldModule


WORLD_TIME = "2026-01-15T09:00:00+08:00"
WALL_TIME = datetime.fromisoformat(WORLD_TIME)
ACTOR = "fixture_actor"
OTHER = "fixture_other"
HUB = "fixture_hub"
HOME = "fixture_home"
REGION = "fixture_region"
SESSION = "fixture_session"
TRACE = "fixture_trace"
PNG = b"\x89PNG\r\n\x1a\n" + b"fixture image"
BYTES_5_MIB = 5 * 1024 * 1024
MANIFEST_KEYS = {
    "contract_version", "panels", "modules", "llm_purposes", "channels",
    "media_providers", "content_sources",
}
DIAGNOSTIC_KEYS = {
    "exported_at_iso", "plugin_version", "world_state_summary", "manifest_summary",
    "recent_logs", "recent_traces", "error_summary",
}


def character(actor=ACTOR, **changes):
    """构造与首发世界包无关的角色档案。"""
    fields = {
        "id": actor, "name": "测试角色", "personality": "性格沉静", "current_location_id": HOME,
        "visual": VisualProfile(danbooru_name_hint="测试角色"),
    }
    return CharacterProfile(**(fields | changes))


def event(change_id="event_one", **changes):
    """构造可持久化的世界事件，允许针对知情范围和结算补丁改变字段。"""
    fields = {
        "id": change_id, "world_time_iso": WORLD_TIME, "tick_id": 1, "region_id": REGION,
        "location_id": HUB, "category": "daily", "title": "场景", "summary": "公开摘要",
        "participants": [ACTOR],
    }
    return WorldEvent(**(fields | changes))


def b64(data):
    """将测试图片的原字节编码成上传 DTO 所需的裸 Base64。"""
    return base64.b64encode(data).decode("ascii")


def assert_error(error, status, code):
    """业务错误同时检查真实状态码、稳定错误码和中文提示。"""
    assert (error.value.status_code, error.value.code) == (status, code)
    assert any("一" <= char <= "鿿" for char in error.value.message)


@pytest.fixture
def wall_clock():
    """允许测试推进墙钟而无需等待，且不会改变机器时间。"""
    return SimpleNamespace(value=WALL_TIME)


@pytest_asyncio.fixture
async def world(tmp_path, wall_clock):
    """以真实迁移装配两地点、两角色、日志、事件总线和控制台。"""
    now = lambda: wall_clock.value
    logger = StructuredLogger(tmp_path, now=now)
    bus = EventBus(logger)
    db = WorldDatabase(tmp_path, bus, now=now)
    registry = Registry(logger)
    store = AssetStore(tmp_path)
    try:
        await db.initialize()
        await db.save_region(RegionPack(id=REGION, name="测试大区", locations=[
            LocationNode(id=HOME, region_id=REGION, name="家园", atmosphere="安静",
                         node_type="safehouse", neighbors=[HUB]),
            LocationNode(id=HUB, region_id=REGION, name="枢纽", atmosphere="窗明",
                         node_type="hub", neighbors=[HOME]),
        ]))
        await db.update_world_state({"world_time_iso": WORLD_TIME, "player_location_id": HOME})
        await db.save_player_profile(PlayerProfile(name="玩家", home_location_id=HOME))
        await db.save_character(character())
        await db.save_character(character(OTHER))
        console = ConsoleService(
            db, registry, logger, store, now=now,
            list_providers=lambda: [{"id": "test-provider", "label": "测试模型", "driver_type": "local"}],
        )
        yield SimpleNamespace(db=db, logger=logger, bus=bus, registry=registry, store=store, console=console)
    finally:
        try:
            await db.close()
        finally:
            await logger.aclose()


EVENT_INPUTS = {
    EventNames.WORLD_BOOTED: {"world_time_iso": WORLD_TIME, "tick_count": 2},
    EventNames.WORLD_TICK_BEFORE: {"tick_id": 2, "world_time_iso": WORLD_TIME, "trace_id": TRACE},
    EventNames.WORLD_SCENE_FRAMED: {
        "tick_id": 2, "region_id": REGION, "location_id": HUB, "scene_mode": "in_person",
        "participants": [ACTOR], "trace_id": TRACE,
    },
    EventNames.WORLD_SCENE_PLAYED: {
        "tick_id": 2, "location_id": HUB, "participants": [ACTOR],
        "mini_scene": [{"dialogue": "你好"}], "trace_id": TRACE,
    },
    EventNames.WORLD_EVENT_COMMITTED: {
        "event_id": "event_one", "tick_id": 2, "region_id": REGION, "location_id": HUB,
        "category": "daily", "participants": [ACTOR], "is_public": True, "trace_id": TRACE,
    },
    EventNames.WORLD_PROACTIVE_REQUESTED: {
        "character_id": ACTOR, "event_id": "event_one", "reason": "约定",
        "urgency": "normal", "dry_run": False, "trace_id": TRACE,
    },
    EventNames.WORLD_MEDIA_REQUESTED: {
        "character_id": ACTOR, "event_id": "event_one", "media_type": "image",
        "scene_hint": "晨光", "dry_run": False, "trace_id": TRACE,
    },
    EventNames.WORLD_DAY_ENDED: {
        "ended_world_date": "2026-01-14", "new_world_date": "2026-01-15",
        "skipped_days": 0, "trace_id": TRACE,
    },
    EventNames.CHAT_BEFORE_LLM: {
        "character_id": ACTOR, "session_umo": SESSION, "persona_mode": "takeover",
        "is_face_to_face": False,
    },
    EventNames.CHAT_IDLE_SUMMARY: {
        "character_id": ACTOR, "session_umo": SESSION,
        "messages": [{"role": "user", "content": "约定明天见"}], "trace_id": TRACE,
    },
    EventNames.CHARACTER_MOVED: {
        "character_id": ACTOR, "from_location_id": HOME, "to_location_id": HUB, "source_module": "tests",
    },
    EventNames.RELATION_CHANGED: {
        "source_id": ACTOR, "target_id": PLAYER_ID, "old_stage": "stranger", "new_stage": "acquaintance",
        "affection": 27, "trust": 26, "affection_delta": 8, "trust_delta": 8, "source_module": "tests",
    },
}


def test_open_models_round_trip_with_independent_mutable_defaults():
    """未知顶层字段与命名空间扩展均可往返，同时保护每个对象的默认容器。"""
    source = {
        "world_time_iso": WORLD_TIME, "global_weather": "fixture_aurora",
        "future_field": {"label": "未来玩法"}, "ext": {"fixture": {"points": [1, 2]}},
    }
    first = WorldState.model_validate(source)
    decoded = WorldState.model_validate_json(first.model_dump_json())
    assert decoded == first
    assert {key: decoded.model_dump()[key] for key in source} == source
    assert (decoded.low_power_enabled, decoded.low_power_idle_hours, decoded.low_power_multiplier,
            decoded.last_player_activity_at_iso) == (True, 48, 3.0, "")

    # 改动单个实例的容器，不应写入其他世界状态或角色。
    first.enabled_modules.clear()
    first.model_routes["extension"] = "fixture"
    first.module_settings["extension"] = {"rate": 2}
    fresh = WorldState(world_time_iso=WORLD_TIME)
    assert fresh.ext == fresh.module_settings == {}
    assert fresh.enabled_modules and "extension" not in fresh.model_routes
    saved = character(short_term_goal="寻找线索", aftermath_hook="灯塔闪烁",
                      active_tier="archivist", origin_type="fixture_origin")
    saved.world_knowledge.append("测试词")
    saved.visual.wardrobe["rain"] = "雨衣"
    saved.channel_bindings.append(ChannelBinding(is_primary=True))
    assert CharacterProfile.model_validate_json(saved.model_dump_json()) == saved
    assert (saved.short_term_goal, saved.aftermath_hook) == ("寻找线索", "灯塔闪烁")
    assert saved.channel_bindings[0].is_primary is True
    second = character()
    assert second.world_knowledge == second.channel_bindings == []
    assert second.visual.wardrobe == {}
    assert ChannelBinding().is_primary is False


@pytest.mark.parametrize(("field", "value"), [
    ("speed_multiplier", 49.0), ("tick_interval_minutes", 4), ("tick_interval_minutes", 1441),
    ("low_power_idle_hours", 0), ("low_power_multiplier", 0.9), ("low_power_multiplier", 49.0),
    ("max_proactive_per_day", 31), ("max_images_per_day", -1), ("max_unanswered_proactive", 6),
    ("proactive_cooldown_minutes", 4), ("chat_idle_summary_minutes", 121), ("quiet_hours_start", "24:00"),
])
def test_world_state_rejects_out_of_range_fields(field, value):
    """单独越过每项核心边界，确认数据错误准确定位到输入字段。"""
    with pytest.raises(ValidationError) as error:
        WorldState.model_validate({"world_time_iso": WORLD_TIME, field: value})
    assert error.value.errors()[0]["loc"] == (field,)


def test_open_type_recommendations_and_player_edge_direction():
    """核对公开推荐值、固定玩家 ID 和有向关系边的模型要求。"""
    assert contracts.ORIGIN_TYPES == ("native", "visitor")
    assert contracts.ACTIVE_TIERS == ("main", "resident", "cameo", "dormant")
    assert contracts.WEATHER_TYPES == ("clear", "cloudy", "rain", "retroact_rain", "tacet_storm")
    assert contracts.LOCATION_TYPES == ("hub", "landmark", "wild", "beacon", "safehouse")
    assert contracts.EVENT_CATEGORIES == ("daily", "social", "crisis", "arc", "prologue", "god_drop")
    assert contracts.RELATION_STAGES == ("stranger", "acquaintance", "trusted", "close", "bonded")
    assert contracts.CLOCK_MODES == ("realtime", "accelerated", "paused")
    assert PLAYER_ID == PlayerProfile(name="旅者").id == "player"
    assert RelationEdge(source_id=ACTOR, target_id=PLAYER_ID, updated_at=WORLD_TIME).target_id == PLAYER_ID
    with pytest.raises(ValidationError, match="关系须从角色指向"):
        RelationEdge(source_id=PLAYER_ID, target_id=ACTOR, updated_at=WORLD_TIME)
    with pytest.raises(ValidationError, match="关系须从角色指向"):
        RelationEdge(source_id=ACTOR, target_id=ACTOR, updated_at=WORLD_TIME)
    with pytest.raises(ValidationError) as bad_score:
        character(energy=101)
    assert bad_score.value.errors()[0]["loc"] == ("energy",)


def test_binding_reference_is_immutable_and_has_no_credentials():
    """目标引用只投影定位会话所需信息，冻结后不得改投。"""
    binding = ChannelBinding(bot_uid=7, target_id="8", bound_session_umo=SESSION, api_key="fixture-value")
    ref = TargetBindingRef.from_binding(binding)
    assert ref.model_dump() == {
        "channel_type": "vocechat_dm", "bot_uid": 7, "target_id": "8", "bound_session_umo": SESSION,
    }
    with pytest.raises(ValidationError) as error:
        ref.target_id = "9"
    assert error.value.errors()[0]["type"] == "frozen_instance"
    with pytest.raises(ValidationError):
        TargetBindingRef.model_validate(ref.model_dump() | {"api_key": "fixture-value"})
    media = EVENT_INPUTS[EventNames.WORLD_MEDIA_REQUESTED] | {"target_binding_index": 0}
    assert contracts.WorldMediaRequestedPayload.model_validate(media | {"target_binding_ref": ref}).target_binding_ref == ref
    with pytest.raises(ValidationError, match="须同时提供或同时省略"):
        contracts.WorldMediaRequestedPayload.model_validate(media)


@pytest.mark.parametrize("event_name", contracts.PAYLOAD_MODELS)
@pytest.mark.asyncio
async def test_event_payload_validation_precedes_dispatch(event_name):
    """对每个冻结事件执行正例，并逐项验证必填字段、类型及零触发。"""
    bus = EventBus()
    handler = AsyncMock()
    bus.on(event_name, handler)
    payload = EVENT_INPUTS[event_name]
    model = contracts.PAYLOAD_MODELS[event_name]
    assert set(payload) == {name for name, field in model.model_fields.items() if field.is_required()}

    # 每条输入只破坏一个字段，逐一核对 Pydantic 错误定位，保证先校验后订阅。
    for field in payload:
        with pytest.raises(ValidationError) as missing:
            await bus.publish(event_name, {key: value for key, value in payload.items() if key != field})
        assert missing.value.errors()[0]["loc"] == (field,)
        assert missing.value.errors()[0]["type"] == "missing"
        with pytest.raises(ValidationError) as bad_type:
            await bus.publish(event_name, payload | {field: object()})
        assert bad_type.value.errors()[0]["loc"] == (field,)
    # 从契约而非样例推导可选字段，新增默认字段也会逐个走发布边界。
    for name, field_info in model.model_fields.items():
        if not field_info.is_required():
            with pytest.raises(ValidationError) as invalid:
                await bus.publish(event_name, payload | {name: object()})
            assert invalid.value.errors()[0]["loc"][0] == name
            handler.assert_not_called()
    handler.assert_not_called()
    assert await bus.publish(event_name, payload) is None
    handler.assert_awaited_once()
    validated = handler.await_args.args[0]
    assert isinstance(validated, model)
    assert validated.model_dump(include=set(payload)) == payload


def test_chat_before_llm_forbids_prompt_memory_and_host_request():
    """通知 DTO 固定四个必填和两个空串默认值，不得承载宿主或私密内容。"""
    payload = EVENT_INPUTS[EventNames.CHAT_BEFORE_LLM]
    model = contracts.ChatBeforeLLMPayload
    assert model.model_config["extra"] == "forbid"
    assert model.model_validate(payload).model_dump() == payload | {"location_id": "", "trace_id": ""}
    for field in ("character_memory_digest", "system_prompt", "prompt", "request"):
        with pytest.raises(ValidationError) as error:
            model.model_validate(payload | {field: "测试敏感内容"})
        assert (error.value.errors()[0]["loc"], error.value.errors()[0]["type"]) == ((field,), "extra_forbidden")


@pytest.mark.parametrize("kind", ["bool", "int", "float", "string", "text", "select", "time"])
def test_settings_support_seven_types_with_independent_options(kind):
    """不同控件均可声明，缺省选项不串用，provider 由模型用途槽声明。"""
    fields = {"key": "fixture", "label": "测试控件", "field_type": kind}
    spec = SettingFieldSpec(**fields)
    spec.options.append({"value": "one", "label": "选项一"})
    assert spec.model_dump()["field_type"] == kind
    assert SettingFieldSpec(**fields).options == []
    with pytest.raises(ValidationError):
        SettingFieldSpec(**(fields | {"field_type": "provider"}))
    with pytest.raises(ValidationError):
        SettingFieldSpec(**fields, provider="fixture")


@pytest.mark.asyncio
async def test_route_spec_requires_relative_path_and_async_handler():
    """真实调用合法处理器，拒绝非约定方法、绝对路径和同步处理器。"""
    async def handler(params, body):
        return 200, {"value": params.get("value", body.get("value"))}

    for method in ("GET", "POST"):
        route = RouteSpec(method=method, path="fixture/save", handler=handler)
        assert not route.require_debug
        assert await route.handler({"value": 7}, {}) == (200, {"value": 7})
    for method, path, callback in (
        ("DELETE", "fixture", handler), ("GET", "/fixture", handler),
        ("GET", "fixture/../other", handler), ("POST", "fixture", lambda *_: (200, {})),
    ):
        with pytest.raises(ValidationError):
            RouteSpec(method=method, path=path, handler=callback)


@pytest.mark.asyncio
async def test_teardown_partial_initialization_and_concurrent_callers():
    """启动半途失败后逆序卸载，两位调用方共用一次自有资源清理。"""
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def close_owned():
        calls.append("owned")
        entered.set()
        await release.wait()

    owned = SimpleNamespace(close=AsyncMock(side_effect=close_owned))
    borrowed = SimpleNamespace(close=AsyncMock())

    class FailedCartridge(WorldModule):
        async def setup(self):
            self.borrowed = borrowed
            self._add_cleanup(lambda: calls.append("unregister"))
            self._own_resource(owned)
            self._own_resource(owned)
            raise RuntimeError("半启动")

    module = FailedCartridge()
    with pytest.raises(RuntimeError, match="半启动"):
        await module.setup()
    assert isinstance(owned, contracts.AsyncCloseable)
    assert inspect.iscoroutinefunction(contracts.AsyncCloseable.close)
    first = asyncio.create_task(module.teardown())
    await asyncio.wait_for(entered.wait(), 3)
    second = asyncio.create_task(module.teardown())
    await asyncio.sleep(0)
    try:
        assert calls == ["owned"]
        assert not first.done() and not second.done()
    finally:
        release.set()
        await asyncio.gather(first, second)
    await module.teardown()
    assert calls == ["owned", "unregister"]
    owned.close.assert_awaited_once()
    borrowed.close.assert_not_called()


@pytest.mark.asyncio
async def test_console_clock_switches_from_scaled_to_realtime(tmp_path):
    """倍速模式投影为 scaled，切回现实同步时省略倍率应自动恢复 1.0。"""
    wall_time = datetime(2026, 1, 15, 9, tzinfo=timezone(timedelta(hours=8)))

    def now():
        """固定现实墙钟，让活动时间更新有稳定的基准。"""
        return wall_time

    logger = StructuredLogger(tmp_path, now=now)
    database = WorldDatabase(tmp_path, EventBus(logger), now=now)
    try:
        await database.initialize()
        console = ConsoleService(database, Registry(logger), logger, AssetStore(tmp_path), now=now,)
        status, response = await console.dispatch(
            "POST", "console/clock", body={"clock_mode": "scaled", "speed_multiplier": 12.0},
        )

        # 同一轮提交在 HTTP 返回 scaled，在数据库保存 accelerated。
        assert status == 200, response
        assert response["world_state"]["clock_mode"] == "scaled"
        assert response["world_state"]["speed_multiplier"] == 12.0
        stored = await database.get_world_state()
        assert (stored.clock_mode, stored.speed_multiplier) == ("accelerated", 12.0)
        read_status, read_response = await console.dispatch("GET", "console/clock")
        assert (read_status, read_response) == (200, response)

        # 省略倍率仍是合法的模式切换，必须把旧倍速归一化后再校验并提交。
        status, response = await console.dispatch(
            "POST", "console/clock", body={"clock_mode": "realtime"},
        )
        assert status == 200, response
        assert response["world_state"]["clock_mode"] == "realtime"
        assert response["world_state"]["speed_multiplier"] == 1.0
        stored = await database.get_world_state()
        assert (stored.clock_mode, stored.speed_multiplier) == ("realtime", 1.0)
    finally:
        try:
            await database.close()
        finally:
            await logger.aclose()


@pytest.mark.parametrize(("method", "path"), [
    ("POST", "channel/test"),
    ("POST", "llm/test"),
    ("GET", "logs"),
    ("GET", "logs/export"),
    ("POST", "logs/clear"),
])
@pytest.mark.asyncio
async def test_console_debug_routes_gate_before_validation(world, method, path):
    """关闭调试时，所有调试入口在读取请求参数和触发副作用前拒绝。"""
    before = await world.db.get_world_state()
    status, data = await world.console.dispatch(method, f"console/debug/{path}", body=None)

    # 即使请求参数不合法，也先报告统一调试门禁，且不写日志和状态。
    assert (status, data["code"]) == (403, "DEBUG_MODE_REQUIRED")
    assert await world.db.get_world_state() == before
    assert not world.logger.log_path.exists()


@pytest.mark.parametrize(("path", "body", "require_debug"), [
    ("tick", {"force_proactive": True, "dry_run": False}, False),
    ("tick", {"dry_run": True, "force_proactive": False}, False),
    ("prologue", {"action": "reset"}, False),
    ("internal", {}, True),
])
@pytest.mark.asyncio
async def test_module_dispatch_denies_privileged_calls_before_handler(world, path, body, require_debug):
    """标准调度路由的特权参数和声明式门禁都拦截实际卡带调用。"""
    director = SimpleNamespace(
        id="mod_director", route_namespace="director", name="测试导演", description="离线导演替身",
        ui_panels=list, settings_schema=list, llm_purposes=list,
    )
    world.registry.register_module(director)
    handler = AsyncMock(return_value=(200, {"called": True}))
    route = RouteSpec(method="POST", path=path, handler=handler, require_debug=require_debug)
    status, data = await world.console.dispatch_module_route("director", route, body=body)
    assert (status, data["code"]) == (403, "DEBUG_MODE_REQUIRED")
    handler.assert_not_called()


@pytest.mark.parametrize("trigger_now", [False, True], ids=["queue-only", "trigger-now"])
@pytest.mark.asyncio
async def test_module_dispatch_allows_standard_god_drop_without_debug(world, trigger_now):
    """地图纯净模式可排队或立即空投，两种请求均原样交给导演卡带。"""
    director = SimpleNamespace(
        id="mod_director", route_namespace="director", name="测试导演", description="离线导演替身",
        ui_panels=list, settings_schema=list, llm_purposes=list,
    )
    world.registry.register_module(director)
    assert (await world.db.get_world_state()).debug_mode is False
    body = {"location_id": HUB, "title": "观测灯塔", "description": "傍晚灯光闪烁", "trigger_now": trigger_now}
    expected = {"queued_id": "fixture_queued", "triggered": trigger_now}
    if trigger_now:
        expected["tick_result"] = {
            "tick_count": 1, "dry_run": False, "preview_only": False, "event": None, "trace_id": TRACE,
        }
    handler = AsyncMock(return_value=(200, expected))
    route = RouteSpec(method="POST", path="god_drop", handler=handler)

    # 使用真实转发层验证无 403 且恰好转发一次；导演替身分别返回契约规定的响应形状。
    assert await world.console.dispatch_module_route("director", route, body=body) == (200, expected)
    handler.assert_awaited_once_with({}, body)


def cartridge(namespace="fixture", **declarations):
    """构造只声明能力的离线卡带，注册与转发均走真实内核入口。"""
    expected = {
        "id": f"mod_{namespace}", "route_namespace": namespace, "name": "测试卡带",
        "description": "中文说明与 token_count、prompt_tokens 用量",
        "ui_panels": list, "settings_schema": list, "llm_purposes": list,
    }
    return SimpleNamespace(**(expected | declarations))


@pytest.mark.parametrize("event_name", [EventNames.WORLD_TICK_BEFORE, EventNames.CHAT_BEFORE_LLM])
@pytest.mark.asyncio
async def test_event_bus_notifications_discard_subscriber_results(event_name):
    """两条纯通知都丢弃返回的补丁，后继订阅者仍接收原始载荷。"""
    bus = EventBus()
    producer = AsyncMock(return_value={"system_prompt": "私密文本", "tick_id": 99})
    observer = AsyncMock()
    bus.on(event_name, producer, priority=1)
    bus.on(event_name, observer)
    payload = EVENT_INPUTS[event_name]
    assert await bus.publish(event_name, payload) is None
    producer.assert_awaited_once()
    observer.assert_awaited_once()
    assert observer.await_args.args[0].model_dump(include=set(payload)) == payload


@pytest.mark.asyncio
async def test_event_bus_unsubscribe_priority_copy_and_error_isolation(world):
    """直接订阅和装饰器共用稳定顺序，异常与可变载荷均隔离。"""
    bus = world.bus
    name = EventNames.WORLD_TICK_BEFORE
    calls = []
    secret = "bus-fake-credential"
    payload = EVENT_INPUTS[name] | {"god_drop": {"notes": ["原始"]}}

    @bus.on(name, priority=10)
    async def mutate(message):
        calls.append(("first", message.god_drop["notes"].copy()))
        message.god_drop["notes"].append("订阅者内部修改")

    async def fail(message):
        calls.append(("second", message.god_drop["notes"].copy()))
        raise RuntimeError(f"token={secret}")

    class Observer:
        async def receive(self, message):
            calls.append(("last", message.god_drop["notes"].copy()))

    observer = Observer()
    bound = observer.receive
    bus.on(name, bound)
    remove = bus.on(name, fail, priority=10)
    extra = AsyncMock()
    remove_extra = bus.on(name, extra)
    remove_extra()
    remove_extra()
    assert await bus.publish(name, payload) is None
    assert calls == [("first", ["原始"]), ("second", ["原始"]), ("last", ["原始"])]
    assert payload["god_drop"]["notes"] == ["原始"]
    extra.assert_not_awaited()
    row, = world.logger.query_logs(trace_id=TRACE)["items"]
    assert row["event"] == name and row["trace_id"] == TRACE and row["level"] == "ERROR"
    assert row["detail"]["error"] == REDACTED
    assert secret not in world.logger.log_path.read_text(encoding="utf-8")

    # 每次取到的绑定方法是新对象，撤销仍按实际实例和方法定位。
    assert observer.receive is not bound
    for _ in range(2):
        bus.off(name, observer.receive)
        bus.off(name, mutate)
        remove()
    await bus.publish(name, payload)
    assert len(calls) == 3
    for action in (bus.on, lambda value: bus.off(value, bound)):
        with pytest.raises(ValueError, match="未知"):
            action("fixture.unknown")
    with pytest.raises(ValueError, match="未知"):
        await bus.publish("fixture.unknown", payload)


@pytest.mark.asyncio
async def test_registry_slots_and_prompt_chain_then_host_notification(world):
    """注册表保留六类扩展点，宿主替身只在 Prompt 写回后发一次通知。"""
    registry = world.registry
    module = cartridge()
    panel = UIPanelSpec(id="view", title="测试面板", icon="book", module_js="./view.js")
    channel = SimpleNamespace(channel_type="fixture_dm", label="通道", desc="通道说明", supports_image=True)
    media = SimpleNamespace(provider_id="fixture_image", label="媒体", desc="媒体说明", media_types=["image"])
    source = SimpleNamespace(source_type="fixture_source", label="采集", desc="采集说明", input_kind="text")
    # 每类可独立登记与查询，启停只影响要求启用的调用者。
    for register, getter, key, value in (
        (registry.register_module, registry.get_module, module.id, module),
        (registry.register_channel, registry.get_channel, channel.channel_type, channel),
        (registry.register_media_provider, registry.get_media_provider, media.provider_id, media),
        (registry.register_content_source, registry.get_content_source, source.source_type, source),
    ):
        register(value, enabled=False)
        assert getter(key) is value and getter(key, enabled_only=True) is None
    registry.register_ui_panel(panel)
    assert registry.get_ui_panel("view") == panel
    assert registry.get_ui_panel("view") is not panel
    assert set(registry.manifest()) == MANIFEST_KEYS
    assert not hasattr(registry, "register_event_bus")

    stages = []
    secret = "interceptor-fake-credential"

    def interceptor(name, priority):
        async def apply(ctx, prompt):
            assert ctx.trace_id == TRACE
            stages.append((name, prompt))
            if name == "broken":
                raise RuntimeError(f"password={secret}")
            return f"{prompt}/{name}"

        return SimpleNamespace(id=name, priority=priority, intercept_system_prompt=apply)

    last = interceptor("last", 0)
    first = interceptor("first", 10)
    broken = interceptor("broken", 10)
    for entry in (last, first, broken):
        registry.register_prompt_interceptor(entry)
    with pytest.raises(ValueError, match="已存在"):
        registry.register_prompt_interceptor(interceptor("broken", 40))
    snapshot = registry.get_prompt_interceptors()
    assert isinstance(snapshot, tuple) and snapshot == (first, broken, last)
    registry.unregister_prompt_interceptor("last")
    registry.unregister_prompt_interceptor("last")
    assert snapshot == (first, broken, last)
    assert registry.get_prompt_interceptors() == (first, broken)
    registry.register_prompt_interceptor(last)

    request = SimpleNamespace(system_prompt="原有人设与已有记忆")
    messages = []

    @world.bus.on(EventNames.CHAT_BEFORE_LLM)
    async def notice(payload):
        messages.append((request.system_prompt, payload.model_dump()))
        return {"system_prompt": "订阅者不得写回"}

    # 宿主钩子属于 M7。离线替身用冻结的六字段上下文串接真实拦截链与总线。
    ctx = PromptInterceptContext(ACTOR, SESSION, "takeover", False, HUB, TRACE)
    request.system_prompt = await registry.apply_prompt_interceptors(ctx, request.system_prompt)
    payload = EVENT_INPUTS[EventNames.CHAT_BEFORE_LLM] | {"location_id": HUB, "trace_id": TRACE}
    assert await world.bus.publish(EventNames.CHAT_BEFORE_LLM, payload) is None
    assert stages == [
        ("first", "原有人设与已有记忆"), ("broken", "原有人设与已有记忆/first"),
        ("last", "原有人设与已有记忆/first"),
    ]
    assert messages == [("原有人设与已有记忆/first/last", payload)]
    row, = world.logger.query_logs(level="ERROR", trace_id=TRACE)["items"]
    assert row["event"] == "prompt.interceptor.failed"
    assert row["detail"] == {"interceptor_id": "broken", "error": REDACTED}
    assert secret not in world.logger.log_path.read_text(encoding="utf-8")
    assert "原有人设与已有记忆" not in world.logger.log_path.read_text(encoding="utf-8")


@pytest.mark.parametrize(("before", "after"), [
    ("api_key='fixture key'", f"api_key='{REDACTED}'"),
    ("x-access-token=fixture-value", f"x-access-token={REDACTED}"),
    ("SECRET: fixture-value", f"SECRET: {REDACTED}"),
    ("password=fixture-value", f"password={REDACTED}"),
    ("authorization: Bearer fixture-value", f"authorization: {REDACTED}"),
    ("Bearer fixture-value", f"Bearer {REDACTED}"),
    ("Basic Zml4dHVyZTpmaXh0dXJl", f"Basic {REDACTED}"),
    ("sk-offlinevalue", REDACTED),
    ("ghp_offlinevalue", REDACTED),
    ("github_pat_offlinevalue", REDACTED),
    ("xoxb-offlinevalue", REDACTED),
    ("https://fixture:password123@example.invalid/p?%61pi_key=qwerty&token_count=12",
     f"https://{REDACTED}@example.invalid/p?%61pi_key={REDACTED}&token_count=12"),
    ("Cookie: first=fixture1&part; second=fixture2 token_count=4", f"Cookie: {REDACTED} token_count=4"),
    ("Set-Cookie: session=fixture; Expires=Wed, 21 Oct 2030 07:28:00 GMT; HttpOnly",
     f"Set-Cookie: {REDACTED}"),
    ('Authorization: Digest username="fixture", response="fixture2"', f"Authorization: Digest {REDACTED}"),
])
def test_registry_manifest_scrubs_each_public_description(before, after):
    """从插槽原始声明直接生成清单，逐个公开文本字段验证局部脱敏与业务字段保留。"""
    registry = Registry()
    original = f"中文介绍 {before}，普通统计 token_count=12 与 prompt_tokens=8"
    safe = f"中文介绍 {after}，普通统计 token_count=12 与 prompt_tokens=8"
    panel = UIPanelSpec(id="stats", title=original, icon="chart", module_js="./stats.js", badge_key="token_count")
    spec = SettingFieldSpec(
        key="token_count", field_type="select", label=original, description=original, default="normal",
        options=[{"value": "normal", "label": original}],
    )
    module = cartridge(
        name=original, description=original, ui_panels=lambda: [panel],
        settings_schema=lambda: [spec],
        llm_purposes=lambda: [{"key": "fixture_purpose", "label": original, "desc": original}],
    )
    assert registry.manifest()["modules"] == []
    registry.register_module(module)
    registry.register_channel(SimpleNamespace(
        channel_type="fixture_dm", label=original, desc=original, supports_image=False, private_data="hidden",
    ))
    registry.register_media_provider(SimpleNamespace(
        provider_id="fixture_image", label=original, desc=original, media_types=["image"],
    ))
    registry.register_content_source(SimpleNamespace(
        source_type="fixture_source", label=original, desc=original, input_kind="query",
    ))
    view = registry.manifest()
    assert set(view) == MANIFEST_KEYS and view["contract_version"] == "2.0"
    assert view["panels"] == [panel.model_dump() | {"title": safe}]
    assert view["modules"] == [{
        "id": module.id, "route_namespace": "fixture", "name": safe, "desc": safe, "enabled": True,
        "settings_schema": [spec.model_dump() | {
            "label": safe, "description": safe, "options": [{"value": "normal", "label": safe}],
        }],
    }]
    assert view["llm_purposes"] == [{"key": "fixture_purpose", "label": safe, "desc": safe}]
    assert view["channels"] == [{
        "channel_type": "fixture_dm", "label": safe, "desc": safe, "enabled": True, "supports_image": False,
    }]
    assert view["media_providers"] == [{
        "provider_id": "fixture_image", "label": safe, "desc": safe, "enabled": True, "media_types": ["image"],
    }]
    assert view["content_sources"] == [{
        "source_type": "fixture_source", "label": safe, "desc": safe, "enabled": True, "input_kind": "query",
    }]
    # 修改已生成的 DTO 不得污染下次读取。新增普通卡带无需更改清单代码。
    view["modules"][0]["settings_schema"][0]["options"][0]["label"] = "外部修改"
    other = cartridge("second")
    registry.register_module(other)
    modules = registry.manifest()["modules"]
    assert modules[0]["settings_schema"][0]["options"][0]["label"] == safe
    assert modules[1]["desc"] == other.description
    for _ in range(2):
        registry.unregister_module(module.id)
    assert registry.manifest()["panels"] == []


def test_logger_utf8_rotation_and_oversized_jsonl(tmp_path):
    """中文记录字符数不足以触发轮转，实际编码超过两条同文件的容量。"""
    logger = StructuredLogger(tmp_path)
    try:
        message = "晨" * 900_000
        for index in range(7):
            logger.info("fixture", f"rotation.{index}", message)
        logger.error("fixture", "rotation.large", "夜" * 1_700_000, trace_id=TRACE)
        files = list(logger.log_path.parent.glob("*.jsonl*"))
        sizes = [item.stat().st_size for item in files]
        assert len(files) == 5
        assert max(sizes) <= 5_000_000 and sum(sizes) <= 25_000_000
        active = [json.loads(line) for line in logger.log_path.read_bytes().splitlines()]
        regular, truncated = active
        assert regular["event"] == "rotation.6" and regular["message"] == message
        assert truncated["event"] == "rotation.large" and truncated["trace_id"] == TRACE
        assert truncated["detail"]["truncated"] is True
        assert truncated["detail"]["original_size_bytes"] > 5_000_000
        for item in files:
            if item != logger.log_path:
                entry, = item.read_bytes().splitlines()
                assert json.loads(entry)["message"] == message
    finally:
        logger.close()


def test_logger_ring_filter_page_and_independent_error_window(tmp_path, wall_clock):
    """先让旧记录退出内存环，再核对 24 小时错误计数和组合分页。"""
    logger = StructuredLogger(tmp_path, now=lambda: wall_clock.value)
    try:
        wall_clock.value = WALL_TIME - timedelta(hours=25)
        logger.error("fixture", "expired", "昨天的报错")
        wall_clock.value = WALL_TIME - timedelta(hours=2)
        logger.error("fixture", "evicted", "环外但仍在错误统计窗口内")
        wall_clock.value = WALL_TIME
        for index in range(505):
            logger.info("bulk", "fill", str(index))
        for index in range(3):
            logger.warning("fixture", "page", f"匹配 {index}", trace_id=TRACE, detail={"note": "SearchTerm"})
        logger.warning("fixture", "other.trace", "SearchTerm", trace_id="other")
        logger.warning("other", "other.module", "SearchTerm", trace_id=TRACE)
        logger.info("fixture", "other.level", "SearchTerm", trace_id=TRACE)
        logger.warning("fixture", "other.keyword", "中文", trace_id=TRACE)
        ring = logger.query(limit=500)
        assert ring["total"] == len(ring["items"]) == 500
        assert ring["items"][-1]["message"] == "12"
        filtered = logger.query(level="WARNING", module="fixture", trace_id=TRACE, keyword="searchterm",
                                limit=1, offset=1)
        # 满环上以模块、关键词和页长查询；先确认返回真实页，再预热和计时。
        params = dict(module="bulk", keyword="4", limit=20)
        assert len(logger.query_logs(**params)["items"]) == 20
        durations = []
        for _ in range(60):
            start = time.perf_counter()
            logger.query_logs(**params)
            durations.append(time.perf_counter() - start)
        # 保留所有样本，均值覆盖整体成本，中位数反映常态延迟。
        assert statistics.mean(durations) < 0.005
        assert statistics.median(durations) < 0.005
        assert filtered["total"] == 3 and filtered["items"][0]["message"] == "匹配 1"
        assert filtered["recent_error_count"] == 1
        query = logger.query_logs(module="missing")
        assert query == {"items": [], "recent_error_count": 1,
                         "log_file_size_bytes": logger.log_path.stat().st_size}
        wall_clock.value += timedelta(hours=23)
        assert logger.recent_error_count() == 0
    finally:
        logger.close()


def test_logger_redaction_tail_and_export(tmp_path, wall_clock):
    """比较桥接、落盘、尾读及诊断包，确认普通中文和用量指标保持原样。"""
    host = Mock()
    logger = StructuredLogger(tmp_path, host_logger=host, now=lambda: wall_clock.value)
    try:
        normal = "世界平静，token_count=12 与 prompt_tokens=8"
        logger.info("fixture", "normal", normal, trace_id=TRACE)
        wall_clock.value += timedelta(minutes=1)
        logger.error(
            "fixture", "failed", "中文前缀 Bearer fake-bearer-fixture，中文后缀", trace_id=TRACE,
            detail={"nested": [{"password": "fake-nested", "token_count": 12}],
                    "endpoint": "https://fake-user:fake-pass@example.invalid/p?%74oken=fake-query&keep=yes",
                    "raw_request": "离线请求原文"},
            traceback="RuntimeError: api_key=fake-stack",
        )
        logger.info("fixture", "no-trace", "没有链路")
        assert 0 < logger.log_path.stat().st_size <= 64 * 1024
        tail = tail_lines(logger.log_path, 2)
        assert logger.tail_lines(2) == tail
        assert [json.loads(line)["event"] for line in tail.splitlines()] == ["failed", "no-trace"]
        pack = logger.export_diagnostic_pack(
            world_state=WorldState(world_time_iso=WORLD_TIME), plugin_version="2.0.0",
            enabled_modules=["fixture"], low_power_mode=True, effective_tick_interval_minutes=270,
        )
        assert set(pack) == DIAGNOSTIC_KEYS
        assert pack["world_state_summary"]["low_power_mode"] is True
        assert pack["world_state_summary"]["effective_tick_interval_minutes"] == 270
        group, = pack["recent_traces"]
        assert group["trace_id"] == TRACE
        assert [row["event"] for row in group["records"]] == ["normal", "failed"]
        assert (group["first_ts_iso"], group["last_ts_iso"]) == tuple(
            row["ts_iso"] for row in group["records"]
        )
        # 桥接实参是完整 JSON 行，解析后比较可避免只匹配到详情里的同名文字。
        assert json.loads(host.info.call_args_list[0].args[0])["message"] == normal
        assert json.loads(host.error.call_args.args[0])["message"] == f"中文前缀 Bearer {REDACTED}，中文后缀"
        assert group["records"][0]["message"] == normal
        error, = pack["error_summary"]["recent_errors"]
        assert pack["error_summary"]["recent_error_count"] == 1
        assert error["detail"]["nested"] == [{"password": REDACTED, "token_count": 12}]
        assert error["detail"]["raw_request"] == REDACTED
        assert error["message"] == f"中文前缀 Bearer {REDACTED}，中文后缀"
        assert error["traceback"] == f"RuntimeError: api_key={REDACTED}"
        assert error["detail"]["endpoint"] == f"https://{REDACTED}@example.invalid/p?%74oken={REDACTED}&keep=yes"
        for output in (tail, str(host.mock_calls), json.dumps(pack), logger.log_path.read_text(encoding="utf-8")):
            assert not any(value in output for value in ("fake-bearer", "fake-nested", "fake-user",
                                                          "fake-pass", "fake-query", "fake-stack"))
    finally:
        logger.close()


@pytest.mark.parametrize("archive", [True, False])
def test_logger_clear_keeps_disk_history_according_to_archive(tmp_path, archive):
    """两种清空都清除内存和错误角标，只有归档模式会切换活动文件。"""
    logger = StructuredLogger(tmp_path)
    try:
        logger.error("fixture", "before", "清空之前")
        history = logger.log_path.read_bytes()
        result = logger.clear_logs(archive=archive)
        assert set(result) == {"cleared_count", "archived_file"} and result["cleared_count"] == 1
        if archive:
            basename = result["archived_file"]
            assert Path(basename).name == basename
            assert (logger.archive_dir / basename).read_bytes() == history
            assert logger.log_path.read_bytes() == b""
        else:
            assert result["archived_file"] is None
            assert logger.log_path.read_bytes() == history
        assert logger.query_logs()["items"] == [] and logger.recent_error_count() == 0
        logger.info("fixture", "after", "清空之后")
        assert [item["event"] for item in logger.query_logs()["items"]] == ["after"]
    finally:
        logger.close()


def test_logger_archive_failure_keeps_active_file_and_view(tmp_path, monkeypatch):
    """在旧文件已改名、新活动文件尚未启用时注入故障，核对原位恢复。"""
    logger = StructuredLogger(tmp_path)
    try:
        logger.error("fixture", "persist", "保留这条错误")
        view = logger.query_logs()
        original = logger.log_path.read_bytes()
        replace = Path.replace

        def fail_activate(path, destination):
            if path.name.startswith(".solaris-"):
                raise OSError("模拟活动文件切换失败")
            return replace(path, destination)

        monkeypatch.setattr(Path, "replace", fail_activate)
        with pytest.raises(LoggerStorageError, match="归档日志失败"):
            logger.clear_logs()
        assert logger.query_logs() == view
        assert logger.log_path.read_bytes() == original
        assert list(logger.log_path.parent.glob(".solaris-*")) == []
        assert list(logger.archive_dir.iterdir()) == []
        logger.info("fixture", "after", "失败后仍可记录")
        assert logger.log_path.read_bytes().startswith(original)
    finally:
        logger.close()


@pytest.mark.asyncio
async def test_logger_close_flushes_once_and_does_not_close_host(tmp_path):
    """并发关闭共用自有句柄，关闭后磁盘和借用宿主均不再收到新写入。"""
    host = Mock()
    logger = StructuredLogger(tmp_path, host_logger=host)
    logger.info("fixture", "before", "关机前")
    handle = logger._file
    await asyncio.gather(logger.aclose(), asyncio.to_thread(logger.close), logger.aclose())
    logger.close()
    assert handle.closed and logger._file is None
    original = logger.log_path.read_bytes()
    assert json.loads(original)["message"] == "关机前"
    logger.error("fixture", "after", "关机后")
    assert logger.log_path.read_bytes() == original and logger._file is None
    host.info.assert_called_once()
    host.error.assert_not_called()
    host.close.assert_not_called()
    partial = StructuredLogger.__new__(StructuredLogger)
    await partial.aclose()
    partial.close()
    assert partial._closed is True


def test_logger_flush_failure_still_releases_owned_file(tmp_path):
    """刷盘故障后仍关闭自有句柄，重复关闭不会再触发失败或打开活动文件。"""
    logger = StructuredLogger(tmp_path)
    handle = Mock(closed=False)
    handle.flush.side_effect = OSError("模拟刷盘失败")
    logger._file = handle
    with pytest.raises(LoggerStorageError, match="刷新或释放"):
        logger.close()
    logger.close()
    logger.info("fixture", "after", "不得重开")
    handle.flush.assert_called_once()
    handle.close.assert_called_once()
    assert logger._file is None and not logger.log_path.exists()


@pytest.mark.parametrize(("filename", "extension", "mime", "data"), [
    ("地图.png", "png", "image/png", PNG),
    ("one.jpg", "jpg", "image/jpeg", b"\xff\xd8\xfffixture"),
    ("two.jpeg", "jpg", "image/jpeg", b"\xff\xd8\xfffixture"),
    ("map.webp", "webp", "image/webp", b"RIFF\x10\x00\x00\x00WEBPfixture"),
])
def test_asset_upload_read_dto_and_idempotent_name(tmp_path, filename, extension, mime, data):
    """每个允许扩展名单独存取，另一个原文件名复用同一不可变 URL。"""
    store = AssetStore(tmp_path)
    sha = hashlib.sha256(data).hexdigest()
    name = f"{sha[:16]}.{extension}"
    upload = {"asset_name": name, "asset_url": f"asset://{name}", "content_hash": sha, "size_bytes": len(data)}
    assert store.upload(filename, mime, b64(data)) == upload
    assert store.upload(f"duplicate.{extension}", mime, b64(data)) == upload
    assert store.get(name) == {
        "filename": name, "mime_type": mime, "content_hash": sha, "size_bytes": len(data),
        "data_url": f"data:{mime};base64,{b64(data)}",
    }
    assert list((tmp_path / "assets").iterdir()) == [tmp_path / "assets" / name]


@pytest.mark.asyncio
async def test_asset_short_hash_collision_preserves_original(world, tmp_path, monkeypatch):
    """注入共用短前缀的全文哈希，并用等长图片确保命中完整哈希比较。"""
    store = world.store
    saved = store.upload("first.png", "image/png", b64(PNG))
    collision = PNG[:-1] + b"X"
    digest = hashlib.sha256
    other_hash = saved["content_hash"][:16] + "0" * 48

    def fake_sha256(data):
        if data == collision:
            return SimpleNamespace(hexdigest=lambda: other_hash)
        return digest(data)

    with monkeypatch.context() as patch:
        patch.setattr(assets.hashlib, "sha256", fake_sha256)
        with pytest.raises(AssetError) as error:
            store.upload("collision.png", "image/png", b64(collision))
        # 同一碰撞再次通过控制台触发，验证路由保留业务状态码。
        status, response = await world.console.dispatch("POST", "console/assets/upload", body={
            "filename": "collision.png", "mime_type": "image/png", "data_base64": b64(collision),
        })
        assert (status, response["code"]) == (409, "ASSET_HASH_COLLISION")
    assert_error(error, 409, "ASSET_HASH_COLLISION")
    path = tmp_path / "assets" / saved["asset_name"]
    assert path.read_bytes() == PNG
    assert store.get(saved["asset_name"])["content_hash"] == saved["content_hash"]
    assert list(path.parent.iterdir()) == [path]


def test_asset_decoded_limit_and_early_base64_rejection(tmp_path, monkeypatch):
    """两个边界载荷编码长度相同，另用解码探针证明超长请求未分配解码内存。"""
    store = AssetStore(tmp_path, max_upload_bytes=BYTES_5_MIB)
    edge = PNG.ljust(BYTES_5_MIB, b"x")
    valid, oversized = b64(edge), b64(edge + b"x")
    assert len(valid) == len(oversized)
    stored = store.upload("limit.png", "image/png", valid)
    assert stored["size_bytes"] == BYTES_5_MIB
    with pytest.raises(AssetError) as error:
        store.upload("too-large.png", "image/png", oversized)
    assert_error(error, 400, "INVALID_ASSET")
    decoder = Mock(side_effect=AssertionError("超长入参应先被拒绝"))
    monkeypatch.setattr(assets.base64, "b64decode", decoder)
    with pytest.raises(AssetError) as early:
        store.upload("too-long.png", "image/png", oversized + "AAAA")
    assert_error(early, 400, "INVALID_ASSET")
    decoder.assert_not_called()
    assert [path.name for path in (tmp_path / "assets").iterdir()] == [stored["asset_name"]]


@pytest.mark.parametrize(("name", "mime", "data"), [
    ("bad.png", "image/png", "%%%"),
    ("bad.png", "image/png", "data:image/png;base64,AAAA"),
    ("bad.jpg", "image/png", b64(PNG)),
    ("bad.jpg", "image/jpeg", b64(PNG)),
    ("bad.gif", "image/gif", b64(b"GIF89atest")),
    ("../escape.png", "image/png", b64(PNG)),
    ("NUL.png", "image/png", b64(PNG)),
])
def test_asset_rejects_invalid_upload_without_residue(tmp_path, name, mime, data):
    """拒绝损坏内容、错误格式和非法上传名后，临时数据目录仍为空。"""
    with pytest.raises(AssetError) as error:
        AssetStore(tmp_path).upload(name, mime, data)
    assert_error(error, 400, "INVALID_ASSET")
    assert str(tmp_path) not in error.value.message
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name", ["../outside.png", r"..\outside.png", "/outside.png", r"C:\outside.png",
                                  "asset://0123456789abcdef.png", "invalid.png"])
def test_asset_rejects_invalid_read_name_without_disk_path(tmp_path, name):
    """非法名统一拒绝，合法但不存在的内容名返回单独的 404。"""
    store = AssetStore(tmp_path)
    with pytest.raises(AssetError) as error:
        store.get(name)
    assert_error(error, 400, "INVALID_ASSET_NAME")
    assert str(tmp_path) not in error.value.message and name not in error.value.message
    with pytest.raises(AssetError) as missing:
        store.get("0123456789abcdef.png")
    assert_error(missing, 404, "ASSET_NOT_FOUND")


STORY_TABLES = (
    "world_state", "characters", "regions", "locations", "relations", "events", "event_participants",
    "daily_summaries", "story_arcs", "secret_diaries", "todos", "journeys",
)
RETAINED_TABLES = ("player_profile", "proactive_logs", "compiler_drafts", "module_kv", "snapshots")


def read_tables(connection, names):
    """以稳定顺序比较实际 SQLite 元组，既覆盖索引列也覆盖序列化字段。"""
    return {
        name: sorted(tuple(row) for row in connection.execute(f"SELECT * FROM {name}"))
        for name in names
    }


async def database_tables(database):
    """按契约清单读取整库，供故障用例确认没有部分写入。"""
    return await database._run(lambda conn: read_tables(conn, (*STORY_TABLES, *RETAINED_TABLES, "schema_migrations")))


@pytest.mark.asyncio
async def test_db_migration_statement_boundaries_and_rollback(tmp_path):
    """带分号的注释、字符串和触发器可迁移，后续失败文件的 DDL/DML 一并回滚。"""
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_fixture.sql").write_text(
        "-- 注释里有 ; 分号\n"
        "CREATE TABLE sample (value TEXT);\n"
        "CREATE TABLE audit (value TEXT);\n"
        "CREATE TRIGGER record_insert AFTER INSERT ON sample BEGIN\n"
        "  INSERT INTO audit VALUES ('内部;文字'); /* 注释 ; */\n"
        "  INSERT INTO audit VALUES (new.value);\n"
        "END;\n"
        "INSERT INTO sample VALUES ('值;文本');\n",
        encoding="utf-8",
    )
    failure = migrations / "002_failure.sql"
    failure.write_text(
        "CREATE TABLE discarded (value TEXT);\n"
        "INSERT INTO sample VALUES ('必须回滚');\n"
        "INSERT INTO absent_table VALUES ('失败');\n",
        encoding="utf-8",
    )
    db = WorldDatabase(tmp_path / "data", migrations_dir=migrations)
    try:
        with pytest.raises(DatabaseStorageError):
            await db.initialize()
        assert db._connection is None
        with closing(sqlite3.connect(db.db_path)) as check:
            assert check.execute("SELECT version FROM schema_migrations").fetchall() == [(1,)]
            assert check.execute("SELECT * FROM sample").fetchall() == [("值;文本",)]
            assert check.execute("SELECT * FROM audit ORDER BY rowid").fetchall() == [("内部;文字",), ("值;文本",)]
            assert check.execute("SELECT name FROM sqlite_schema WHERE name='discarded'").fetchall() == []
        failure.write_text("CREATE TABLE repaired (value TEXT);", encoding="utf-8")
        await db.initialize()
        assert await db._run(lambda conn: tuple(
            conn.execute(f"PRAGMA {pragma}").fetchone()[0]
            for pragma in ("journal_mode", "synchronous", "foreign_keys")
        )) == ("wal", 1, 1)
        assert await db._run(lambda conn: [
            row[0] for row in conn.execute("SELECT version FROM schema_migrations ORDER BY version")
        ]) == [1, 2]
        assert await db._run(lambda conn: conn.execute("SELECT count(*) FROM sample").fetchone()[0]) == 1
    finally:
        await asyncio.gather(db.close(), db.close())


@pytest.mark.asyncio
async def test_db_close_waits_for_cancelled_inflight_worker(world, tmp_path):
    """取消调用方和其中一个关闭等待方时，连接必须等持锁线程真正退出才释放。"""
    partial = WorldDatabase(tmp_path / "never-opened")
    await asyncio.gather(partial.close(), partial.close())
    assert not partial.db_path.exists()

    db = world.db
    entered, release = Event(), Event()
    connection = db._connection

    def slow_read(conn):
        entered.set()
        if not release.wait(5):
            raise TimeoutError("测试未释放工作线程")
        return conn.execute("SELECT 1").fetchone()[0]

    worker = asyncio.create_task(db._run(slow_read))
    closers = []
    try:
        assert await asyncio.to_thread(entered.wait, 3)
        worker.cancel()
        first = asyncio.create_task(db.close())
        second = asyncio.create_task(db.close())
        closers = [first, second]
        await asyncio.sleep(0)
        first.cancel()
        await asyncio.sleep(0)
        assert not worker.done() and not first.done() and not second.done()
        assert db._connection is connection
    finally:
        release.set()
        results = await asyncio.gather(worker, *closers, return_exceptions=True)
    assert len(results) == 3 and all(isinstance(item, asyncio.CancelledError) for item in results[:2])
    assert results[2] is None and db._connection is None
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        connection.execute("SELECT 1")
    await db.close()


@pytest.mark.asyncio
async def test_db_snapshot_exact_rollback_and_retention(world, wall_clock):
    """逐表验证压缩读档，保护备份可读，运行配置、会话和素材保持最新。"""
    db = world.db
    history = event("saved_event", trace={"debug": "快照禁止保存此 Trace" * 100})
    await db.commit_event_with_moves(history)
    await db.update_world_state({"ext": {"fixture": {"story": {"chapter": 1}, "runtime": {"keep": "旧"}}}})
    await db.save_character(character(short_term_goal="寻找地图", aftermath_hook="灯塔闪烁"))
    await db.save_relation_manual(ACTOR, PLAYER_ID, affection=24)
    await db.save_daily_summary("2026-01-15", "旧世界纪要")
    await db.save_story_arc(StoryArc(id="fixture_arc", title="暗线", premise="线索", status="active", progress=11))
    await db.save_secret_diary(SecretDiary(
        id="fixture_diary", character_id=ACTOR, world_date="2026-01-15",
        title="秘密", content="旧私记", hidden_emotion="平静", created_at=WORLD_TIME,
    ))
    await db.save_todo(PlayerTodo(id="fixture_todo", character_id=ACTOR, content="旧约定", created_at=WORLD_TIME))
    saved_tables = await database_tables(db)
    saved_world = await db.get_world_state()
    snapshot = await db.create_snapshot("故事初稿")

    def snapshot_blob(conn, key):
        return tuple(conn.execute(
            "SELECT payload_codec, payload_format_version, payload_blob FROM snapshots WHERE id=?", (key,)
        ).fetchone())

    codec, version, compressed = await db._run(lambda conn: snapshot_blob(conn, snapshot["id"]))
    raw = zlib.decompress(compressed)
    data = json.loads(raw.decode("utf-8"))["tables"]
    assert (codec, version) == ("zlib", 2) and len(compressed) < len(raw)
    assert set(data) == set(STORY_TABLES)
    assert "trace" not in data["events"][0]["data_json"] and "旧世界纪要".encode() in raw

    wall_clock.value += timedelta(minutes=2)
    image = world.store.upload("map.png", "image/png", b64(PNG))["asset_url"]
    nodes = (await db.read_console_state())["locations"]
    await db.save_region(RegionPack(id=REGION, name="新版大区", background_image_url=image, locations=nodes))
    await db.save_locations([nodes[0].model_copy(update={"x": 70.0})])
    await db.save_character(character(
        short_term_goal="后来目标", aftermath_hook="后来余波",
        visual=VisualProfile(danbooru_name_hint="测试角色", avatar_url=image),
        channel_bindings=[ChannelBinding(bound_session_umo=SESSION, api_key="fixture-latest-binding")],
    ))
    await db.commit_event_with_moves(event("new_event", tick_id=2, participants=[OTHER]))
    await db.save_relation_manual(ACTOR, PLAYER_ID, affection=94)
    await db.save_daily_summary("2026-01-15", "新世界纪要")
    await db.save_story_arc(StoryArc(id="fixture_arc", title="暗线", premise="线索", status="active", progress=95))
    await db.save_secret_diary(SecretDiary(
        id="fixture_diary", character_id=ACTOR, world_date="2026-01-15",
        title="秘密", content="新私记", hidden_emotion="激动", created_at=WORLD_TIME,
    ))
    await db.save_todo(PlayerTodo(id="fixture_todo", character_id=ACTOR, content="新约定", created_at=WORLD_TIME))
    await db.save_player_profile(PlayerProfile(name="最新玩家", home_location_id=HUB))
    await db.record_proactive_log(ACTOR, event_id="new_event")
    await db.save_compiler_draft({
        "id": "fixture_draft", "draft_type": "character", "source_type": "fixture", "status": "pending",
        "target_id": "unborn", "payload": {"name": "待审角色"}, "source_summary": "离线",
        "warnings": [], "created_at_iso": WORLD_TIME, "updated_at_iso": WORLD_TIME,
    })
    watermark_key = f"idle_watermark:{ACTOR}:{SESSION}"
    watermark = {"last_message_count": 8, "last_message_hash": "digest", "last_summarized_at_iso": WORLD_TIME}
    await db.set_module_value("mod_chat_bridge", watermark_key, watermark)
    usage = await db.record_llm_usage("actor", prompt_tokens=8, completion_tokens=2, total_tokens=10)
    latest_controls = {
        "low_power_enabled": False, "low_power_idle_hours": 7, "low_power_multiplier": 4.25,
        "last_player_activity_at_iso": wall_clock.value.isoformat(), "tick_interval_minutes": 120,
    }
    await db.update_world_state({
        **latest_controls, "global_weather": "fixture_storm",
        "ext": {"fixture": {"story": {"chapter": 2}, "runtime": {"keep": "新"}, "legacy": 8}},
    })
    later_snapshot = await db.create_snapshot("后续故事")
    current_tables = await database_tables(db)
    for name in set(STORY_TABLES) - {"journeys"}:
        assert saved_tables[name] != current_tables[name], name

    result = await db.rollback_snapshot(snapshot["id"])
    assert set(result) == {"restored_id", "backup_id"} and result["restored_id"] == snapshot["id"]
    backup_payload = (await db._run(lambda conn: snapshot_blob(conn, result["backup_id"])))[2]
    restored_backup = json.loads(zlib.decompress(backup_payload))["tables"]
    assert {row["id"] for row in restored_backup["events"]} == {"saved_event", "new_event"}
    assert restored_backup["world_state"][0]["data_json"]["global_weather"] == "fixture_storm"
    restored_tables = await database_tables(db)
    for name in set(STORY_TABLES) - {"world_state", "characters", "regions", "events"}:
        assert restored_tables[name] == saved_tables[name], name
    for name in (set(RETAINED_TABLES) - {"snapshots"}) | {"schema_migrations"}:
        assert restored_tables[name] == current_tables[name], name
    assert {item["id"] for item in await db.list_snapshots()} == {
        snapshot["id"], later_snapshot["id"], result["backup_id"],
    }
    actual = await db.get_world_state()
    assert actual.model_dump() == saved_world.model_dump() | latest_controls | {
        "ext": {"fixture": {"story": {"chapter": 1}, "runtime": {"keep": "新"}, "legacy": 8}},
    }
    actor = await db.get_character(ACTOR)
    assert (actor.short_term_goal, actor.aftermath_hook, actor.visual.avatar_url) == ("寻找地图", "灯塔闪烁", image)
    assert actor.channel_bindings[0].api_key == "fixture-latest-binding"
    region, = (await db.read_console_state())["regions"]
    assert (region.name, region.background_image_url) == ("测试大区", image)
    current_event, = await db.query_recent_events()
    assert current_event == history.model_copy(update={"trace": {}})
    assert await db.get_module_value("mod_chat_bridge", watermark_key) == watermark
    assert await db.get_llm_usage_today() == usage and usage["date"] == "2026-01-15"


@pytest.mark.parametrize(("home_kind", "hub_kind", "fallback"), [
    ("safehouse", "hub", HOME), ("landmark", "hub", HUB), ("landmark", "wild", None),
])
@pytest.mark.asyncio
async def test_db_snapshot_home_fallback_and_rejected_restore_backup(world, home_kind, hub_kind, fallback):
    """家园悬空时依次选安全屋与枢纽，无安全锚点时仅保留恢复前备份。"""
    db = world.db
    locations = (await db.read_console_state())["locations"]
    await db.save_locations([
        node.model_copy(update={"node_type": home_kind if node.id == HOME else hub_kind})
        for node in locations
    ])
    snapshot = await db.create_snapshot("没有后来家园的存档")
    new_home = LocationNode(id="future_home", region_id=REGION, name="后来家园", atmosphere="安静")
    await db.save_locations([new_home])
    await db.save_player_profile(PlayerProfile(name="最新玩家", home_location_id=new_home.id))
    before = await database_tables(db)
    if fallback is None:
        with pytest.raises(DatabaseError) as error:
            await db.rollback_snapshot(snapshot["id"])
        assert_error(error, 400, "INVALID_REQUEST")
        after = await database_tables(db)
        assert {k: v for k, v in after.items() if k != "snapshots"} == {
            k: v for k, v in before.items() if k != "snapshots"
        }
        assert len(after["snapshots"]) == len(before["snapshots"]) + 1
    else:
        response = await db.rollback_snapshot(snapshot["id"])
        assert response["restored_id"] == snapshot["id"] and response["warnings"]
        assert (await db.get_player_profile()).home_location_id == fallback


@pytest.mark.asyncio
async def test_db_snapshot_retention_and_restore_rejection_do_not_create_backups(world, wall_clock):
    """自动快照只保留最近 14 份，忙或缺失时快照集合逐项保持一致。"""
    db = world.db
    manual = await db.create_snapshot("长期手动")
    auto = []
    for day in range(16):
        wall_clock.value = WALL_TIME + timedelta(days=day)
        auto.append(await db.create_snapshot(f"每日 {day}", is_auto=True))
    current = await db.list_snapshots()
    assert current == list(reversed(auto[-14:])) + [manual]
    with pytest.raises(DatabaseError) as protected:
        await db.delete_snapshot(auto[-1]["id"])
    assert_error(protected, 400, "AUTO_SNAPSHOT_PROTECTED")
    async with db.scheduling():
        with pytest.raises(DatabaseError) as missing:
            await db.rollback_snapshot("missing-snapshot")
        assert_error(missing, 404, "SNAPSHOT_NOT_FOUND")
        with pytest.raises(DatabaseError) as busy:
            await db.rollback_snapshot(manual["id"])
        assert_error(busy, 409, "TICK_IN_PROGRESS")
    assert await db.list_snapshots() == current
    assert await db.delete_snapshot(manual["id"]) == {"deleted_id": manual["id"]}
    assert await db.list_snapshots() == list(reversed(auto[-14:]))


@pytest.mark.asyncio
async def test_db_commit_events_is_atomic_and_broadcasts_after_commit(world):
    """末段序幕写入失败撤销整笔事务，成功通知可从另一连接看到完整结算。"""
    db = world.db
    committed_event = event("fixture_prologue", category="prologue", tick_id=3)
    move = {"character_id": ACTOR, "from_location_id": HOME, "to_location_id": HUB}
    delta = {"source_id": ACTOR, "target_id": PLAYER_ID, "affection_delta": 99, "trust_delta": 99}
    changes = {ACTOR: {"short_term_goal": "查看终端", "aftermath_hook": "信号回响", "energy": 41}}
    notices = []

    async def on_notice(message):
        # 在通知回调中读独立连接，不能借写入连接看到未提交状态。
        with closing(sqlite3.connect(db.db_path)) as reader:
            notices.append((type(message), message.trace_id, read_tables(reader, STORY_TABLES)))

    world.bus.on(EventNames.CHARACTER_MOVED, on_notice)
    world.bus.on(EventNames.RELATION_CHANGED, on_notice)
    before = await database_tables(db)
    with pytest.raises(DatabaseError) as remote:
        await db.commit_event_with_moves(committed_event.model_copy(update={"scene_mode": "remote"}), [move])
    assert_error(remote, 400, "INVALID_REQUEST")
    assert await database_tables(db) == before and notices == []

    # 用 SQLite 触发器把故障精确放到最后一张状态表，之前的真实写入均已执行。
    await db._run(lambda conn: conn.execute(
        "CREATE TRIGGER reject_final_state BEFORE UPDATE ON world_state "
        "BEGIN SELECT RAISE(ABORT, 'fixture final state'); END"
    ))
    with pytest.raises(DatabaseStorageError):
        await db.commit_event_with_moves(committed_event, [move], character_updates=changes,
                                         relation_deltas=[delta], trace_id=TRACE)
    assert await database_tables(db) == before and notices == []
    await db._run(lambda conn: conn.execute("DROP TRIGGER reject_final_state"))
    saved = await db.commit_event_with_moves(committed_event, [move], character_updates=changes,
                                            relation_deltas=[delta], trace_id=TRACE)
    tables = await database_tables(db)
    observer_view = {name: tables[name] for name in STORY_TABLES}
    assert saved.planned_moves == [move] and saved.participants == [ACTOR]
    assert tables["event_participants"] == [(saved.id, ACTOR)]
    assert notices == [
        (contracts.CharacterMovedPayload, TRACE, observer_view),
        (contracts.RelationChangedPayload, TRACE, observer_view),
    ]
    row = await db._run(lambda conn: tuple(conn.execute(
        "SELECT current_location_id, data_json FROM characters WHERE id=?", (ACTOR,)
    ).fetchone()))
    profile = json.loads(row[1])
    assert row[0] == profile["current_location_id"] == HUB
    assert {key: profile[key] for key in changes[ACTOR]} == changes[ACTOR]
    relation, = (await db.read_console_state())["relations"]
    assert (relation.affection, relation.trust) == (12, 12)
    status = await db.get_world_state()
    assert status.prologue_completed is True and status.tick_count == 3

    # 同一非序幕事件替换参与者，旧索引行必须清除且不重发无变化通知。
    prior = event("replace_participants", location_id=HOME, participants=[ACTOR], scene_mode="remote")
    await db.commit_event_with_moves(prior)
    await db.commit_event_with_moves(prior.model_copy(update={"participants": [OTHER]}))
    table = (await database_tables(db))["event_participants"]
    assert (prior.id, OTHER) in table and (prior.id, ACTOR) not in table
    assert len(notices) == 2


@pytest.mark.parametrize(("source_module", "cap"), [("mod_director", 12), ("mod_chat_bridge", 8)])
@pytest.mark.asyncio
async def test_db_relation_limits_stages_and_manual_absolute_values(world, source_module, cap):
    """来源限幅、单档升降和玩家方向集中到数据库，手动赋值使用绝对值。"""
    db = world.db
    notices = AsyncMock()
    world.bus.on(EventNames.RELATION_CHANGED, notices)
    for source, target in ((PLAYER_ID, ACTOR), (ACTOR, ACTOR)):
        with pytest.raises(DatabaseError) as error:
            await db.apply_relation_delta(source, target, 4, 4, source_module)
        assert_error(error, 400, "INVALID_RELATION")
    notices.assert_not_awaited()

    seeded = await db.save_relation_manual(ACTOR, PLAYER_ID, affection=80, trust=81, tags=["保留"], trace_id=TRACE)
    assert (seeded.stage, seeded.affection, seeded.trust) == ("stranger", 80, 81)
    notices.assert_awaited_once()
    notices.reset_mock()
    updated = await db.apply_relation_delta(ACTOR, PLAYER_ID, 100, 100, source_module, trace_id=TRACE)
    assert (updated.stage, updated.affection, updated.trust) == ("acquaintance", 80 + cap, 81 + cap)
    notices.assert_awaited_once()
    notice = notices.await_args.args[0]
    assert (notice.source_id, notice.target_id, notice.source_module, notice.trace_id) == (
        ACTOR, PLAYER_ID, source_module, TRACE,
    )
    assert (notice.affection_delta, notice.trust_delta) == (cap, cap)
    assert await db.save_relation_manual(ACTOR, PLAYER_ID, affection=updated.affection) == updated
    notices.assert_awaited_once()
    overwritten = await db.save_relation_manual(ACTOR, PLAYER_ID, affection=2, trust=3, stage="bonded")
    assert (overwritten.stage, overwritten.affection, overwritten.trust, overwritten.tags) == ("bonded", 2, 3, ["保留"])
    assert notices.await_count == 2
    downgraded = await db.apply_relation_delta(ACTOR, PLAYER_ID, -99, -99, source_module)
    assert (downgraded.stage, downgraded.affection, downgraded.trust) == ("close", 0, 0)
    assert notices.await_count == 3
    npc_edge = await db.apply_relation_delta(ACTOR, OTHER, 8, 8, source_module)
    assert (npc_edge.source_id, npc_edge.target_id) == (ACTOR, OTHER)
    assert notices.await_count == 4


@pytest.mark.parametrize(("invalid", "status", "code"), [
    ("same-role", 409, "SESSION_BINDING_CONFLICT"),
    ("cross-role", 409, "SESSION_BINDING_CONFLICT"),
    ("primary", 400, "INVALID_CHANNEL_BINDING"),
])
@pytest.mark.asyncio
async def test_db_binding_conflicts_preserve_both_characters(world, invalid, status, code):
    """停用项也参与角色内重复检查，跨角色只争用启用会话，主绑定只能有一条。"""
    db = world.db
    primary = ChannelBinding(bound_session_umo=SESSION, is_primary=True, api_key="fixture-primary")
    other = ChannelBinding(bound_session_umo="other-session", is_primary=True, api_key="fixture-other")
    await db.save_channel_bindings(ACTOR, [primary])
    await db.save_channel_bindings(OTHER, [other, primary.model_copy(update={"enabled": False})])
    before = await database_tables(db)
    candidate = {
        "same-role": [primary, primary.model_copy(update={"enabled": False})],
        "cross-role": [other, primary.model_copy(update={"is_primary": False})],
        "primary": [primary, other.model_copy(update={"bound_session_umo": "unused-session"})],
    }[invalid]
    with pytest.raises(DatabaseError) as error:
        await db.save_channel_bindings(OTHER if invalid == "cross-role" else ACTOR, candidate)
    assert_error(error, status, code)
    assert await database_tables(db) == before


@pytest.mark.asyncio
async def test_db_role_memory_visibility_and_public_daily_inputs(world):
    """亲历、同区公开和永久里程碑分别筛选，公开日结输入不读取私记。"""
    db = world.db
    outer = "fixture_outer"
    await db.save_region(RegionPack(id=outer, name="外区", locations=[
        LocationNode(id="outer_hub", region_id=outer, name="异地", atmosphere="开阔"),
    ]))
    entries = [
        event("own_private", tick_id=1, is_milestone=True),
        event("local_public", tick_id=2, participants=[OTHER], is_public=True),
        event("other_private", tick_id=3, participants=[OTHER], is_milestone=True),
        event("remote_public", tick_id=4, participants=[OTHER], is_public=True, is_milestone=True,
              region_id=outer, location_id="outer_hub", scene_mode="remote"),
    ]
    for item in entries:
        await db.commit_event_with_moves(item.model_copy(update={"trace": {"probe": "私有诊断"}}))
    own_l1 = await db.query_character_visible_events(ACTOR)
    assert {item.id for item in own_l1} == {"own_private", "local_public"}
    assert {item.id for item in await db.query_character_visible_events(OTHER)} == {
        "local_public", "other_private", "remote_public",
    }
    assert all(item.trace == {} for item in own_l1)
    assert len(await db.query_recent_events()) == 4
    assert [item.id for item in await db.query_character_milestones(ACTOR)] == ["remote_public", "own_private"]
    assert [item.id for item in await db.query_character_milestones(OTHER)] == ["remote_public", "other_private"]

    for owner in (ACTOR, OTHER):
        for day in range(10, 14):
            await db.save_secret_diary(SecretDiary(
                id=f"{owner}-{day}", character_id=owner, world_date=f"2026-01-{day}",
                title="本人私记", content=f"仅 {owner} 知晓", created_at=WORLD_TIME,
            ))
    diaries = await db.query_character_diaries(ACTOR)
    assert [diary.id for diary in diaries] == [f"{ACTOR}-{day}" for day in (13, 12, 11)]
    assert all(diary.character_id == ACTOR for diary in diaries)
    public = await db.query_public_events_for_day("2026-01-15")
    assert {item.id for item in public} == {"local_public", "remote_public"}
    assert all(item.trace == {} for item in public)
    for day in range(8, 16):
        await db.save_daily_summary(f"2026-01-{day:02}", f"公开世界纪要 {day}")
    summaries = await db.query_daily_summaries()
    assert [row["summary"] for row in summaries] == [f"公开世界纪要 {day}" for day in range(15, 8, -1)]


@pytest.mark.asyncio
async def test_db_llm_usage_concurrent_plus_eight_day_boundary_and_restore(world, wall_clock):
    """现实东八区跨午夜按日归账，并发调用不丢计数，读档保留两日统计。"""
    db = world.db
    wall_clock.value = datetime(2026, 1, 15, 15, 59, tzinfo=timezone.utc)
    yesterday = wall_clock.value
    snapshot = await db.create_snapshot("账本之前")
    await asyncio.gather(*(db.record_llm_usage(
        "actor", prompt_tokens=4, completion_tokens=2, total_tokens=6,
    ) for _ in range(12)))
    await db.record_llm_usage("actor")
    previous = {"call_count": 13, "prompt_tokens": 48, "completion_tokens": 24, "total_tokens": 72}
    assert await db.get_llm_usage_today() == {"date": "2026-01-15", **previous, "by_purpose": {"actor": previous}}
    wall_clock.value += timedelta(minutes=1)
    assert (await db.get_llm_usage_today())["date"] == "2026-01-16"
    assert (await db.get_llm_usage_today())["call_count"] == 0
    await db.record_llm_usage("director", prompt_tokens=8, total_tokens=8, dry_run=True)
    assert (await db.get_llm_usage_today())["by_purpose"] == {}
    now = await db.record_llm_usage("director", prompt_tokens=8, total_tokens=8)
    await db.rollback_snapshot(snapshot["id"])
    assert await db.get_llm_usage_today() == now
    assert (await db.get_llm_usage_today(at=yesterday))["by_purpose"] == {"actor": previous}


async def console_ok(world, method, suffix, *, keys, **request):
    """以真实短路由调用控制台，逐次断言 HTTP 状态及冻结的顶层键。"""
    status, data = await world.console.dispatch(method, f"console/{suffix}", **request)
    assert status == 200, data
    assert set(data) == set(keys)
    return data


STATUS_KEYS = {
    "tick_count", "tick_running", "debug_mode", "world_time_iso", "global_weather", "latest_event_id",
    "today_proactive_count", "today_image_count", "recent_error_count", "low_power_mode",
    "effective_tick_interval_minutes", "llm_usage_today", "map_status", "supported_versions",
}
BOOTSTRAP_KEYS = {
    "world_state", "player_profile", "regions", "locations", "characters", "relations", "active_arcs",
    "pending_todos", "available_providers", "available_sessions", "badges", "llm_usage_today",
    "map_status", "supported_versions", "max_upload_bytes",
}
SETTINGS_KEYS = {"world_state", "player_profile", "enabled_modules", "module_settings"}


@pytest.mark.asyncio
async def test_console_settings_activity_exits_cruise_but_polls_empty_and_restore_do_not(world, wall_clock):
    """同一固定墙钟验证进入巡航、成功设置恢复原频，以及读档保留最新活跃时间。"""
    db = world.db
    await db.update_world_state({"clock_mode": "paused", "last_player_activity_at_iso": WALL_TIME.isoformat()})
    target = await db.create_snapshot("开始时的暂停状态")
    wall_clock.value += timedelta(hours=48)
    first = await console_ok(world, "GET", "status", keys=STATUS_KEYS)
    assert (first["low_power_mode"], first["effective_tick_interval_minutes"]) == (True, 270)
    for _ in range(2):
        data = await console_ok(world, "GET", "bootstrap", keys=BOOTSTRAP_KEYS)
        assert data["world_state"]["clock_mode"] == "paused"
        assert await console_ok(world, "GET", "status", keys=STATUS_KEYS) == first
    await console_ok(world, "POST", "settings/save", body={}, keys=SETTINGS_KEYS)
    assert (await db.get_world_state()).last_player_activity_at_iso == WALL_TIME.isoformat()
    assert await console_ok(world, "GET", "status", keys=STATUS_KEYS) == first

    saved = await console_ok(world, "POST", "settings/save",
                             body={"world_settings": {"max_proactive_per_day": 9}}, keys=SETTINGS_KEYS)
    assert saved["world_state"]["max_proactive_per_day"] == 9
    recent = wall_clock.value.isoformat()
    assert (await db.get_world_state()).last_player_activity_at_iso == recent
    status = await console_ok(world, "GET", "status", keys=STATUS_KEYS)
    assert (status["low_power_mode"], status["effective_tick_interval_minutes"]) == (False, 90)
    wall_clock.value += timedelta(hours=48)
    restored = await console_ok(world, "POST", "snapshots/restore", body={"snapshot_id": target["id"]},
                                keys={"restored_id", "backup_id"})
    assert restored["restored_id"] == target["id"] and restored["backup_id"] != target["id"]
    state = await db.get_world_state()
    assert (state.clock_mode, state.max_proactive_per_day, state.last_player_activity_at_iso) == ("paused", 9, recent)
    status = await console_ok(world, "GET", "status", keys=STATUS_KEYS)
    assert (status["low_power_mode"], status["effective_tick_interval_minutes"]) == (True, 270)


@pytest.mark.parametrize(("base", "multiplier", "effective"), [(90, 1.01, 91), (120, 48, 1440)])
@pytest.mark.asyncio
async def test_console_cruise_threshold_rounding_and_cap(world, wall_clock, base, multiplier, effective):
    """空闲阈值前一秒仍原频，命中阈值时按现实间隔向上取整并封顶。"""
    saved = await console_ok(
        world, "POST", "clock", keys={"world_state"},
        body={"clock_mode": "scaled", "speed_multiplier": 12,
              "tick_interval_minutes": base, "low_power_multiplier": multiplier},
    )
    assert saved["world_state"]["clock_mode"] == "scaled"
    assert (await world.db.get_world_state()).clock_mode == "accelerated"
    wall_clock.value += timedelta(hours=48, seconds=-1)
    status = await console_ok(world, "GET", "status", keys=STATUS_KEYS)
    assert (status["low_power_mode"], status["effective_tick_interval_minutes"]) == (False, base)
    wall_clock.value += timedelta(seconds=1)
    status = await console_ok(world, "GET", "status", keys=STATUS_KEYS)
    assert (status["low_power_mode"], status["effective_tick_interval_minutes"]) == (True, effective)
    assert await console_ok(world, "GET", "clock", keys={"world_state"}) == saved
    assert (await world.db.get_world_state()).last_player_activity_at_iso == WALL_TIME.isoformat()


@pytest.mark.asyncio
async def test_console_snapshot_and_asset_writes_refresh_only_on_success(world, wall_clock):
    """手动快照与素材写成功刷新，GET、错误和保护性拒绝保留最近活动。"""
    db = world.db
    auto = await db.create_snapshot("每日归档", is_auto=True)
    wall_clock.value += timedelta(hours=48)
    assert (await console_ok(world, "GET", "status", keys=STATUS_KEYS))["low_power_mode"] is True
    listed = await console_ok(world, "GET", "snapshots", keys={"items"})
    assert listed == {"items": [auto]}
    assert (await db.get_world_state()).last_player_activity_at_iso == ""
    created = await console_ok(world, "POST", "snapshots/create", keys={"snapshot"}, body={"label": "手动归档"})
    manual = created["snapshot"]
    assert set(manual) == {"id", "label", "is_auto", "created_at_iso", "world_time_iso", "tick_count"}
    assert manual["is_auto"] is False
    assert (await db.get_world_state()).last_player_activity_at_iso == wall_clock.value.isoformat()
    previous = wall_clock.value.isoformat()
    wall_clock.value += timedelta(hours=48)
    snapshot_list = await db.list_snapshots()
    for route, payload, expected_status, expected_code in (
        ("snapshots/create", {"label": ""}, 400, "INVALID_REQUEST"),
        ("snapshots/delete", {"snapshot_id": auto["id"]}, 400, "AUTO_SNAPSHOT_PROTECTED"),
        ("snapshots/restore", {"snapshot_id": "missing-snapshot"}, 404, "SNAPSHOT_NOT_FOUND"),
        ("snapshots/delete", {"snapshot_id": "missing-snapshot"}, 404, "SNAPSHOT_NOT_FOUND"),
        ("assets/upload", {"filename": "test.png", "mime_type": "image/png", "data_base64": "%%%"}, 400, "INVALID_ASSET"),
    ):
        status, response = await world.console.dispatch("POST", f"console/{route}", body=payload)
        assert (status, response["code"]) == (expected_status, expected_code)
        assert (await db.get_world_state()).last_player_activity_at_iso == previous
    # 拒绝读档后，逐条比对既有快照，捕捉额外生成的保护备份。
    assert await db.list_snapshots() == snapshot_list
    deleted = await console_ok(world, "POST", "snapshots/delete", keys={"deleted_id"},
                               body={"snapshot_id": manual["id"]})
    assert deleted["deleted_id"] == manual["id"]
    assert (await db.get_world_state()).last_player_activity_at_iso == wall_clock.value.isoformat()
    wall_clock.value += timedelta(hours=48)
    encoded = b64(PNG)
    upload = await console_ok(
        world, "POST", "assets/upload", keys={"asset_name", "asset_url", "content_hash", "size_bytes"},
        body={"filename": "test.png", "mime_type": "image/png", "data_base64": encoded},
    )
    digest = hashlib.sha256(PNG).hexdigest()
    filename = f"{digest[:16]}.png"
    assert upload == {"asset_name": filename, "asset_url": f"asset://{filename}", "content_hash": digest,
                      "size_bytes": len(PNG)}
    previous = wall_clock.value.isoformat()
    assert (await db.get_world_state()).last_player_activity_at_iso == previous
    wall_clock.value += timedelta(minutes=5)
    download = await console_ok(
        world, "GET", "assets/get", keys={"filename", "mime_type", "content_hash", "size_bytes", "data_url"},
        query={"name": filename},
    )
    assert download == {"filename": filename, "mime_type": "image/png", "content_hash": digest,
                        "size_bytes": len(PNG), "data_url": f"data:image/png;base64,{encoded}"}
    assert (await db.get_world_state()).last_player_activity_at_iso == previous


@pytest.mark.asyncio
async def test_console_route_inventory_bootstrap_status_and_move(world, monkeypatch, wall_clock):
    """核对 21 个登记入口，首屏和状态用同一账本，重复移动使用同一精简投影。"""
    routes = {(spec.method, spec.path.removeprefix("console/")): spec for spec in world.console.web_routes()}
    get_paths = {"manifest", "bootstrap", "status", "snapshots", "assets/get", "debug/logs", "debug/logs/export",
                 "clock", "settings", "map/catalog", "map/route", "map/image"}
    post_paths = {"clock", "player/move", "settings/save", "snapshots/create", "snapshots/restore",
                  "snapshots/delete", "assets/upload", "debug/channel/test", "debug/llm/test", "debug/logs/clear"}
    assert set(routes) == {("GET", path) for path in get_paths} | {("POST", path) for path in post_paths}
    assert len(routes) == len(world.console.web_routes()) == 22
    assert all(spec.path == f"console/{path}" for (_, path), spec in routes.items())
    assert all(spec.require_debug == path.startswith("debug/") for (_, path), spec in routes.items())
    module = cartridge()
    world.registry.register_module(module)
    manifest = await console_ok(world, "GET", "manifest", keys=MANIFEST_KEYS)
    assert manifest == world.registry.manifest()
    binding = ChannelBinding(bound_session_umo=SESSION, api_key="fixture-bootstrap-secret")
    await world.db.save_character(character(channel_bindings=[binding], current_location_id=HUB))
    await world.db.save_character(character(OTHER, active_tier="dormant", current_location_id=HUB))
    sessions = [
        {"session_umo": SESSION, "channel_type": binding.channel_type, "label": "已绑定"},
        {"session_umo": SESSION, "channel_type": "other_dm", "label": "未绑定"},
    ]
    monkeypatch.setattr(world.console, "_list_sessions", lambda: sessions)
    await world.db.save_todo(PlayerTodo(id="pending", character_id=ACTOR, content="未完成", created_at=WORLD_TIME))
    await world.db.save_todo(PlayerTodo(id="done", character_id=ACTOR, content="已完成", created_at=WORLD_TIME,
                                        status="completed"))
    usage = await world.db.record_llm_usage("actor", prompt_tokens=4, completion_tokens=1, total_tokens=5)
    await world.db.record_proactive_log(ACTOR)
    await world.db.record_proactive_log(ACTOR, kind="image")
    await world.db.record_proactive_log(ACTOR, status="failed")
    world.logger.error("fixture", "sample", "一条错误")
    bootstrap = await console_ok(world, "GET", "bootstrap", keys=BOOTSTRAP_KEYS)
    assert bootstrap["badges"] == {"pending_drafts": 0, "pending_todos": 1, "recent_errors": 1}
    assert bootstrap["available_sessions"] == [
        sessions[0] | {"bound_character_id": ACTOR}, sessions[1] | {"bound_character_id": None},
    ]
    assert bootstrap["available_providers"] == [{"id": "test-provider", "label": "测试模型", "driver_type": "local"}]
    assert bootstrap["regions"][0]["locations"] == bootstrap["locations"]
    assert [todo["id"] for todo in bootstrap["pending_todos"]] == ["pending"]
    assert bootstrap["characters"][0]["channel_bindings"][0]["api_key"] == API_KEY_CONFIGURED
    assert "fixture-bootstrap-secret" not in repr(bootstrap)
    status = await console_ok(world, "GET", "status", keys=STATUS_KEYS)
    assert bootstrap["llm_usage_today"] == status["llm_usage_today"] == usage
    assert (status["latest_event_id"], status["today_proactive_count"], status["today_image_count"],
            status["recent_error_count"]) == (None, 1, 1, 1)

    target = {"location_id": HUB}
    world_pos = {"world_state", "present_characters"}
    wall_clock.value += timedelta(hours=49)
    first = await console_ok(world, "POST", "player/move", keys=world_pos, body=target)
    assert first["world_state"]["player_location_id"] == HUB
    assert (await world.db.get_world_state()).last_player_activity_at_iso == wall_clock.value.isoformat()
    assert await console_ok(world, "POST", "player/move", keys=world_pos, body=target) == first
    present, = first["present_characters"]
    assert set(present) == {"id", "name", "title", "active_tier", "current_location_id", "mood",
                            "resonance_stability", "current_activity", "visual"}
    assert present["id"] == ACTOR and set(present["visual"]) == {"avatar_url", "halo_mode"}
    invalid, response = await world.console.dispatch("POST", "console/player/move", body={"location_id": "missing"})
    assert (invalid, response["code"]) == (404, "LOCATION_NOT_FOUND")


@pytest.mark.asyncio
async def test_console_settings_commit_and_scalar_mask_rollback(world, wall_clock):
    """四组设置共同提交，并验证敏感标量往返、声明校验与 SQLite 晚段失败。"""
    module = cartridge(
        settings_schema=lambda: [
            SettingFieldSpec(key="api_key", label="连接密钥", field_type="string"),
            SettingFieldSpec(key="token_count", label="令牌用量", field_type="int", default=0, min_val=0),
        ],
        llm_purposes=lambda: [{"key": "director", "label": "导演", "desc": "测试模型用途"}],
    )
    world.registry.register_module(module)
    db = world.db
    initial = {
        "world_settings": {"debug_mode": True, "dry_run_mode": True, "log_level": "DEBUG",
                           "model_routes": {"director": "test-provider"}},
        "player_profile": {"name": "新玩家", "home_location_id": HUB},
        "enabled_modules": {module.id: False},
        "module_settings": {module.id: {"api_key": "fixture-setting-secret", "token_count": 12}},
    }
    saved = await console_ok(world, "POST", "settings/save", body=initial, keys=SETTINGS_KEYS)
    assert saved["world_state"]["model_routes"] == {"director": "test-provider", "actor": "", "compiler": ""}
    assert saved["world_state"]["dry_run_mode"] is True and world.logger.log_level == "DEBUG"
    assert saved["player_profile"]["name"] == "新玩家"
    assert saved["enabled_modules"][module.id] is False and not world.registry.is_module_enabled(module.id)
    assert saved["module_settings"][module.id] == {"api_key": REDACTED, "token_count": 12}
    full = await console_ok(world, "GET", "settings", keys=SETTINGS_KEYS | {"characters"})
    assert {key: full[key] for key in SETTINGS_KEYS} == saved
    # 脱敏后的标量密钥与正常用量字段均可按原键回传。
    patched = await console_ok(world, "POST", "settings/save", keys=SETTINGS_KEYS, body={
        "module_settings": {module.id: {"api_key": REDACTED, "token_count": 19}},
    })
    assert patched["module_settings"][module.id] == {"api_key": REDACTED, "token_count": 19}
    actual = (await db.get_world_state()).module_settings[module.id]
    assert actual == {"api_key": "fixture-setting-secret", "token_count": 19}

    before = await database_tables(db)
    wall_clock.value += timedelta(hours=50)
    for payload, expected_status, expected_code in (
        ({"module_settings": {module.id: {"api_key": {"value": "nested"}}}}, 400, "INVALID_SETTINGS"),
        ({"module_settings": {module.id: {"token_count": [1, 2]}}}, 400, "INVALID_SETTINGS"),
        ({"world_settings": {"model_routes": {"director": "unknown-provider"}}}, 400, "INVALID_SETTINGS"),
        ({"world_settings": {"tick_interval_minutes": 4}}, 400, "INVALID_CLOCK_CONFIG"),
        ({"world_settings": {"debug_mode": False, "dry_run_mode": True}}, 403, "DEBUG_MODE_REQUIRED"),
        ({"player_profile": {"home_location_id": "missing-location"}}, 404, "LOCATION_NOT_FOUND"),
    ):
        status, response = await world.console.dispatch(
            "POST", "console/settings/save", body={"enabled_modules": {module.id: True}} | payload,
        )
        assert (status, response["code"]) == (expected_status, expected_code)
        assert not world.registry.is_module_enabled(module.id) and world.logger.log_level == "DEBUG"
        assert await database_tables(db) == before

    # 玩家档案先落盘，随后阻断全局状态写入，验证数据库回滚及同步开关保持旧值。
    await db._run(lambda conn: conn.execute(
        "CREATE TRIGGER reject_settings BEFORE UPDATE ON world_state "
        "BEGIN SELECT RAISE(ABORT, 'fixture setting failure'); END"
    ))
    status, response = await world.console.dispatch("POST", "console/settings/save", body={
        "enabled_modules": {module.id: True}, "player_profile": {"name": "不应提交"},
        "world_settings": {"log_level": "ERROR"},
    })
    assert (status, response["code"]) == (500, "INTERNAL_ERROR")
    assert await database_tables(db) == before
    assert not world.registry.is_module_enabled(module.id) and world.logger.log_level == "DEBUG"


@pytest.mark.asyncio
async def test_console_cancellation_during_settings_commit_still_refreshes_activity(world, wall_clock, monkeypatch):
    """提交已开始时取消调用方，设置、启停开关与活动时间仍完成同步。"""
    module = cartridge()
    world.registry.register_module(module)
    db = world.db
    original = db.save_settings
    entered, finish = asyncio.Event(), asyncio.Event()

    async def stalled_save(**settings):
        entered.set()
        await finish.wait()
        return await original(**settings)

    monkeypatch.setattr(db, "save_settings", stalled_save)
    wall_clock.value += timedelta(hours=49)
    request = asyncio.create_task(world.console.dispatch(
        "POST", "console/settings/save", body={"enabled_modules": {module.id: False}},
    ))
    try:
        await asyncio.wait_for(entered.wait(), 3)
        request.cancel()
        await asyncio.sleep(0)
        assert not request.done() and world.registry.is_module_enabled(module.id)
    finally:
        finish.set()
        result, = await asyncio.gather(request, return_exceptions=True)
    assert isinstance(result, asyncio.CancelledError)
    state = await db.get_world_state()
    assert state.enabled_modules[module.id] is False and not world.registry.is_module_enabled(module.id)
    assert state.last_player_activity_at_iso == wall_clock.value.isoformat()


@pytest.mark.asyncio
async def test_console_player_ext_mask_reorder_delete_and_replace(world, wall_clock):
    """原样回传保留字典及匿名数组，唯一 ID 重排删改按身份保留旧密钥。"""
    ext = {
        "nested": {"password": "fixture-dict-old", "label": "说明"},
        "accounts": [
            {"id": "first", "token": "fixture-first", "note": "甲"},
            {"id": "second", "token": "fixture-second", "note": "乙"},
            {"id": "third", "token": "fixture-third", "note": "丙"},
        ],
        "anonymous": [{"secret": "fixture-anon-one"}, {"secret": "fixture-anon-two"}],
    }
    await world.db.save_player_profile(PlayerProfile(name="玩家", home_location_id=HOME, ext=ext))
    view = await console_ok(world, "GET", "settings", keys=SETTINGS_KEYS | {"characters"})
    masked = view["player_profile"]["ext"]
    assert masked["nested"] == {"password": REDACTED, "label": "说明"}
    assert masked["anonymous"] == [{"secret": REDACTED}, {"secret": REDACTED}]
    assert all(item["token"] == REDACTED for item in masked["accounts"])
    await console_ok(world, "POST", "settings/save", keys=SETTINGS_KEYS, body={"player_profile": {"ext": masked}})
    assert (await world.db.get_player_profile()).ext == ext

    second, first = masked["accounts"][1], masked["accounts"][0]
    edited = masked | {
        "accounts": [second | {"note": "乙改名"}, first | {"token": "fixture-first-new"}],
        "nested": {"password": "fixture-dict-new", "label": "说明已变"},
    }
    saved = await console_ok(world, "POST", "settings/save", keys=SETTINGS_KEYS,
                             body={"player_profile": {"ext": edited}})
    assert saved["player_profile"]["ext"] == edited | {
        "accounts": [second | {"note": "乙改名"}, first],
        "nested": {"password": REDACTED, "label": "说明已变"},
    }
    assert (await world.db.get_player_profile()).ext == {
        "nested": edited["nested"], "anonymous": ext["anonymous"],
        "accounts": [ext["accounts"][1] | {"note": "乙改名"}, ext["accounts"][0] | {"token": "fixture-first-new"}],
    }

    # 两个匿名旧项投影完全相同，删至一项时不可猜测密钥归属。
    before = await database_tables(world.db)
    wall_clock.value += timedelta(hours=49)
    status, response = await world.console.dispatch("POST", "console/settings/save", body={
        "world_settings": {"debug_mode": True},
        "player_profile": {"ext": edited | {"anonymous": [{"secret": REDACTED}]}},
    })
    assert (status, response["code"]) == (400, "INVALID_SETTINGS")
    assert await database_tables(world.db) == before


@pytest.mark.asyncio
async def test_console_character_save_binding_reorder_matches_identity(world):
    """world_packs 路由替身使用真实数据库写入，验证会话身份和无会话身份两条匹配路径。"""
    module = cartridge("world_packs")
    world.registry.register_module(module)
    bindings = [
        ChannelBinding(bound_session_umo=SESSION, api_key="fixture-key-session", bot_uid=4, target_id="8"),
        ChannelBinding(api_key="fixture-key-local", bot_uid=7, target_id="9"),
    ]
    await world.db.save_channel_bindings(ACTOR, bindings)

    async def save_character(_query, body):
        # M3 业务卡带后续接入，替身承担其 DTO 调用职责，掩码解析仍走真实 M1 边界和事务。
        current = await world.db.get_character(body["id"])
        saved = await world.db.save_character(current.model_dump() | body)
        return 200, {"character": saved.model_dump()}

    view = await console_ok(world, "GET", "settings", keys=SETTINGS_KEYS | {"characters"})
    actor = next(item for item in view["characters"] if item["id"] == ACTOR)
    original, anonymous = actor["channel_bindings"]
    assert [original["api_key"], anonymous["api_key"]] == [API_KEY_CONFIGURED, API_KEY_CONFIGURED]
    route = RouteSpec(method="POST", path="character/save", handler=save_character)
    request = {"id": ACTOR, "channel_bindings": [anonymous, original | {"persona_mode": "append"}]}
    status, response = await world.console.dispatch_module_route("world_packs", route, body=request)
    assert status == 200 and set(response) == {"character"}
    assert response["character"]["channel_bindings"] == request["channel_bindings"]
    actual = await world.db.get_character(ACTOR)
    assert actual.channel_bindings == [bindings[1], bindings[0].model_copy(update={"persona_mode": "append"})]
    request["channel_bindings"][0] = anonymous | {"api_key": "fixture-new-local-key"}
    status, response = await world.console.dispatch_module_route("world_packs", route, body=request)
    assert status == 200
    assert response["character"]["channel_bindings"][0]["api_key"] == API_KEY_CONFIGURED
    assert (await world.db.get_character(ACTOR)).channel_bindings[0].api_key == "fixture-new-local-key"


@pytest.mark.asyncio
async def test_console_module_disabled_and_unhandled_error_boundary(world, wall_clock, monkeypatch):
    """停用卡带不触发处理器，未知异常固定回包并只写可关联的安全日志。"""
    module = cartridge()
    world.registry.register_module(module, enabled=False)
    handler = AsyncMock(return_value=(200, {"ok": True}))
    route = RouteSpec(method="POST", path="internal", handler=handler, require_debug=True)
    before = await database_tables(world.db)
    status, data = await world.console.dispatch_module_route("fixture", route, body={})
    assert (status, data["code"]) == (409, "MODULE_DISABLED")
    handler.assert_not_called()
    assert await database_tables(world.db) == before and not world.logger.log_path.exists()

    await world.db.update_world_state({"debug_mode": True})
    world.registry.set_module_enabled(module.id, True)
    wall_clock.value += timedelta(hours=49)
    secret = "fixture-unhandled-secret"
    handler.side_effect = RuntimeError(f"api_key={secret}")
    monkeypatch.setattr(world.console, "_list_providers", Mock(side_effect=RuntimeError(f"token={secret}")))
    expected = (500, {"code": "INTERNAL_ERROR", "message": "服务内部异常，请查看调试日志"})
    before = await database_tables(world.db)
    assert await world.console.dispatch_module_route("fixture", route) == expected
    assert await world.console.dispatch("GET", "console/bootstrap") == expected
    assert await database_tables(world.db) == before
    records = world.logger.query_logs(level="ERROR", module="console_service")["items"]
    assert len(records) == 2 and len({row["trace_id"] for row in records if row["trace_id"]}) == 2
    assert {row["detail"]["route"] for row in records} == {"console/bootstrap", "console/mod/fixture/internal"}
    assert all(row["event"] == "route.failed" and row["traceback"] == "" for row in records)
    assert secret not in world.logger.log_path.read_text(encoding="utf-8")


@pytest.mark.asyncio
@pytest.mark.parametrize(("channel_type", "registered", "expected"), [
    ("vocechat", False, '通道类型 "vocechat" 未注册（当前无已注册通道）'),
    ("vocechat", True, '通道类型 "vocechat" 未注册（当前已注册通道：vocechat_dm）'),
    ("vocechat_dm", True, '通道 "vocechat_dm" 当前已停用'),
])
async def test_console_debug_channel_registration_errors(world, channel_type, registered, expected):
    await world.db.update_world_state({"debug_mode": True})
    binding = ChannelBinding(channel_type=channel_type, bound_session_umo=SESSION)
    await world.db.save_channel_bindings(ACTOR, [binding])
    check = AsyncMock()
    if registered:
        world.registry.register_channel(SimpleNamespace(channel_type="vocechat_dm", health_check=check))
        if channel_type == "vocechat_dm":
            world.registry.set_channel_enabled(channel_type, False)

    result = await console_ok(
        world, "POST", "debug/channel/test", keys={"ok", "latency_ms", "detail_zh"},
        body={"character_id": ACTOR},
    )
    assert result == {"ok": False, "latency_ms": 0, "detail_zh": expected}
    check.assert_not_called()


@pytest.mark.asyncio
async def test_console_debug_probe_failures_and_log_routes(world, wall_clock, monkeypatch):
    """调试探测失败仍回 HTTP 200 并脱敏，日志三个入口遵守冻结 DTO 且不刷新活动。"""
    await world.db.update_world_state({"debug_mode": True, "last_player_activity_at_iso": WALL_TIME.isoformat()})
    secret = "fixture-channel-secret"
    backup = ChannelBinding(bound_session_umo="backup-session", bot_uid=3)
    primary = ChannelBinding(bound_session_umo=SESSION, is_primary=True, bot_uid=4, api_key=secret)
    await world.db.save_channel_bindings(ACTOR, [backup, primary])
    check = AsyncMock(return_value={"ok": False, "latency_ms": 5, "detail_zh": f"鉴权失败 {secret}"})
    handshake = AsyncMock(side_effect=TimeoutError())
    world.registry.register_channel(SimpleNamespace(
        channel_type=primary.channel_type, label="本地通道", desc="测试", supports_image=True,
        health_check=check, send_test_handshake=handshake,
    ))
    world.registry.register_module(cartridge(llm_purposes=lambda: [
        {"key": "actor", "label": "角色", "desc": "角色用模型"},
    ]))
    llm = AsyncMock(return_value={
        "ok": False, "provider_id": "test-provider", "latency_ms": 7,
        "sample_preview": "Bearer fixture-llm-token", "detail_zh": "返回不是预期 JSON",
        "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
    })
    monkeypatch.setattr(world.console, "_llm_router", SimpleNamespace(test_purpose=llm))
    wall_clock.value += timedelta(hours=48)
    channel = await console_ok(
        world, "POST", "debug/channel/test", keys={"ok", "latency_ms", "detail_zh"}, body={"character_id": ACTOR},
    )
    assert channel == {"ok": False, "latency_ms": 5, "detail_zh": f"鉴权失败 {REDACTED}"}
    check.assert_awaited_once_with(primary)
    timeout = await console_ok(
        world, "POST", "debug/channel/test", keys={"ok", "latency_ms", "detail_zh"},
        body={"character_id": ACTOR, "binding_index": 0, "send_handshake": True},
    )
    assert timeout["ok"] is False and "超时" in timeout["detail_zh"]
    handshake.assert_awaited_once_with(backup)
    model = await console_ok(
        world, "POST", "debug/llm/test", keys={"ok", "provider_id", "latency_ms", "sample_preview", "detail_zh", "usage"},
        body={"purpose": "actor"},
    )
    assert model == {"ok": False, "provider_id": "test-provider", "latency_ms": 7,
                     "sample_preview": f"Bearer {REDACTED}", "detail_zh": "返回不是预期 JSON",
                     "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}}
    llm.assert_awaited_once_with("actor")
    llm.side_effect = TimeoutError()
    failed = await console_ok(
        world, "POST", "debug/llm/test", keys={"ok", "provider_id", "latency_ms", "sample_preview", "detail_zh"},
        body={"purpose": "actor"},
    )
    assert failed["ok"] is False and failed["provider_id"] == failed["sample_preview"] == ""

    world.logger.error("fixture", "probe", "排障记录", trace_id=TRACE, traceback="password=fixture-debug-key")
    query = await console_ok(
        world, "GET", "debug/logs", keys={"items", "recent_error_count", "log_file_size_bytes"},
        query={"level": "ERROR", "module": "fixture", "trace_id": TRACE, "keyword": "排障", "limit": "1"},
    )
    log, = query["items"]
    assert set(log) == {"ts_iso", "level", "module", "trace_id", "event", "message", "detail", "traceback"}
    assert query["recent_error_count"] == 1 and log["traceback"] == f"password={REDACTED}"
    export = await console_ok(world, "GET", "debug/logs/export", keys=DIAGNOSTIC_KEYS)
    assert export["world_state_summary"]["low_power_mode"] is True
    assert export["world_state_summary"]["effective_tick_interval_minutes"] == 270
    assert export["recent_traces"][0]["records"] == [log]
    cleared = await console_ok(world, "POST", "debug/logs/clear", keys={"cleared_count", "archived_file"},
                               body={"archive": False})
    assert cleared == {"cleared_count": 1, "archived_file": None}
    world.logger.info("fixture", "after-clear", "新记录")
    contents = world.logger.log_path.read_bytes()
    archived = await console_ok(world, "POST", "debug/logs/clear", keys={"cleared_count", "archived_file"}, body={})
    assert archived["cleared_count"] == 1
    assert (world.logger.archive_dir / archived["archived_file"]).read_bytes() == contents
    assert world.logger.log_path.read_bytes() == b""
    assert (await world.db.get_world_state()).last_player_activity_at_iso == WALL_TIME.isoformat()


@pytest.mark.asyncio
async def test_disabled_module_manifest_projections(world):
    """两个卡带先注册，再停用其中一个；直接投影和路由投影都须反映现态。"""
    first, second = cartridge("first"), cartridge("second")
    for module in (first, second):
        world.registry.register_module(module)
    world.registry.set_module_enabled(first.id, False)
    status, manifest = await world.console.dispatch("GET", "console/manifest")
    assert status == 200
    for projection in (world.registry.manifest(), manifest):
        enabled = {item["id"]: item["enabled"] for item in projection["modules"]}
        assert enabled[first.id] is False
        assert enabled[second.id] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("flag", ["force_proactive", "dry_run"])
async def test_debug_mode_forwards_privileged_tick_flags(world, flag):
    """从已注册卡带的转发入口分别传入两个特权参数，由异步处理器回显实参。"""
    calls = []

    async def tick(query, body):
        calls.append((query, body.copy()))
        return 200, {"accepted": body[flag]}

    route = RouteSpec(method="POST", path="tick", handler=tick, require_debug=False)
    director = cartridge("director", web_routes=lambda: [route])
    world.registry.register_module(director)
    mounted, = director.web_routes()
    await world.db.update_world_state({"debug_mode": True})
    body = {flag: True}
    assert await world.console.dispatch_module_route("director", mounted, body=body) == (200, {"accepted": True})
    assert calls == [({}, body)]


@pytest.mark.asyncio
async def test_clear_archive_failure_preserves_full_ring_and_active_file(world, monkeypatch):
    """在控制台请求中触发真实文件切换失败，比较原活动文件及全部五百条记录。"""
    await world.db.update_world_state({"debug_mode": True})
    logger = world.logger
    for index in range(500):
        logger.info("fixture", "persist", str(index))
    before = logger.query_logs(limit=500)["items"]
    original = logger.log_path.read_bytes()
    assert len(before) == 500
    replace = Path.replace
    failures = []

    def fail_activate(path, destination):
        if path.name.startswith(".solaris-"):
            failures.append(path)
            raise OSError("模拟归档切换失败")
        return replace(path, destination)

    monkeypatch.setattr(Path, "replace", fail_activate)
    status, response = await world.console.dispatch("POST", "console/debug/logs/clear", body={"archive": True})
    assert len(failures) == 1
    assert (status, response) == (500, {"code": "INTERNAL_ERROR", "message": "服务内部异常，请查看调试日志"})
    assert [path for path in logger.log_path.parent.rglob("*") if path.is_file()] == [logger.log_path]

    after_bytes = logger.log_path.read_bytes()
    assert after_bytes.startswith(original)
    line, = after_bytes[len(original):].splitlines()
    record = json.loads(line)
    assert record["level"] == "ERROR"
    assert record["module"] == "console_service"
    assert record["event"] == "route.failed"
    assert record["trace_id"]
    assert record["detail"] == {"route": "console/debug/logs/clear", "exception_type": "LoggerStorageError"}
    assert "模拟归档切换失败" not in json.dumps(record, ensure_ascii=False)

    after_items = logger.query_logs(limit=500)["items"]
    assert len(after_items) == 500
    assert after_items[0] == record
    assert after_items[1:] == before[:499]


@pytest.mark.asyncio
async def test_restore_keeps_current_schema_version(world):
    """先以旧版本状态创建真实压缩快照，再改变版本与剧情，验证两类字段各自的来源。"""
    db = world.db
    await db.update_world_state({"schema_version": "1.9", "tick_count": 7})
    snapshot = await db.create_snapshot("旧版本剧情")
    blob = await db._run(lambda conn: conn.execute(
        "SELECT payload_blob FROM snapshots WHERE id=?", (snapshot["id"],)
    ).fetchone()[0])
    saved = json.loads(zlib.decompress(blob))["tables"]["world_state"][0]["data_json"]
    assert (saved["schema_version"], saved["tick_count"]) == ("1.9", 7)
    current = await db.update_world_state({"schema_version": "2.0", "tick_count": 19})
    assert (current.schema_version, current.tick_count) == ("2.0", 19)
    await db.rollback_snapshot(snapshot["id"])
    restored = await db.get_world_state()
    assert (restored.schema_version, restored.tick_count) == ("2.0", 7)
