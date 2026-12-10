"""经 AstrBot 插件入口验收 M7 装配，真实 SQLite 与宿主离线替身分界。"""

import ast
import asyncio
import base64
import json
import re
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from ipaddress import IPv4Address
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import aiohttp
import pytest
import pytest_asyncio

import main as assembly
from kernel.contracts import EventNames, TargetBindingRef
from kernel.database import WorldDatabase
from kernel.models import PLAYER_ID, ChannelBinding, PlayerTodo, SecretDiary, WorldEvent


ROOT = Path(__file__).resolve().parents[1]
SESSION_A = "fixture-platform:FriendMessage:alpha"
SESSION_B = "fixture-platform:FriendMessage:beta"
FAKE_CREDENTIAL = "synthetic-credential-for-m7"
MODULE_IDS = {
    "mod_chat_bridge", "mod_content_compiler", "mod_director",
    "mod_proactive", "mod_visual_nai", "mod_world_packs",
}
# 独立于 Registry 声明路由，避免漏挂接口时测试跟随生产列表一起减少。
ROUTES = {
    "console": {
        "GET": "manifest bootstrap status snapshots assets/get debug/logs debug/logs/export clock settings map/catalog map/route map/image "
               "map/tiles/<path:path> map/overlays/<path:path>",
        "POST": "clock player/move settings/save snapshots/create snapshots/restore snapshots/delete "
                "assets/upload debug/channel/test debug/llm/test debug/logs/clear",
    },
    "console/mod/chat_bridge": {"GET": "todos", "POST": "todo/save"},
    "console/mod/content_compiler": {"GET": "drafts", "POST": "compile commit discard"},
    "console/mod/director": {"GET": "events diaries", "POST": "tick god_drop prologue"},
    "console/mod/proactive": {"GET": "logs quota"},
    "console/mod/visual_nai": {"GET": "logs"},
    "console/mod/world_packs": {
        "GET": "export", "POST": "region/save location/save location/delete character/save relation/save",
    },
}


class Conversations:
    """模拟宿主当前 CID 和原始消息序列，任何单条写入或关闭调用均可被探测。"""

    def __init__(self):
        self.current = {}
        self.histories = {}
        self.created = []
        self.pairs = []
        self.append_message = Mock(side_effect=AssertionError("禁止单条写入"))
        self.close = AsyncMock(side_effect=AssertionError("宿主会话服务由宿主管理"))

    def get_curr_conversation_id(self, umo):
        return self.current.get(umo)

    async def new_conversation(self, umo):
        cid = f"fixture-conversation-{len(self.created) + 1}"
        self.current[umo] = cid
        self.histories[cid] = []
        self.created.append((umo, cid))
        return cid

    async def add_message_pair(self, *, cid, user_message, assistant_message):
        self.pairs.append((cid, user_message, assistant_message))
        self.histories[cid].extend((user_message, assistant_message))

    def get_conversation(self, umo, cid):
        return SimpleNamespace(user_id=umo, history=self.histories[cid])


class Host:
    def __init__(self):
        self.registered_web_apis = []
        self.conversation_manager = Conversations()
        self.platform_manager = SimpleNamespace(platform_insts=[
            SimpleNamespace(meta=lambda: SimpleNamespace(id="fixture-platform", name="vocechat")),
        ])
        self.stars = []
        self.get_all_stars = Mock(side_effect=lambda: self.stars)

    def register_web_api(self, path, handler, methods, description):
        self.registered_web_apis.append((path, handler, methods, description))

    def handler(self, method, path):
        full_path = f"/{assembly.PLUGIN_NAME}/console/{path}"
        handler, = [
            handler for registered, handler, methods, _ in self.registered_web_apis
            if registered == full_path and methods == [method]
        ]
        return handler


@pytest.fixture(autouse=True)
def deny_network(monkeypatch):
    """所有宿主发送和模型调用须显式注入，误走 HTTP 或 DNS 时立即失败。"""
    import socket

    def unexpected(*args, **kwargs):
        pytest.fail("离线集成测试尝试访问网络")

    monkeypatch.setattr(assembly.VoceChatDMChannel, "_get_session", unexpected)
    monkeypatch.setattr(aiohttp.ClientSession, "_request", unexpected)
    monkeypatch.setattr(socket, "getaddrinfo", unexpected)


@pytest.fixture
def make_plugin(tmp_path):
    def make(host=None, *, automatic=False, **options):
        return assembly.SolarisWorldPlugin(
            Host() if host is None else host,
            {"auto_start_heartbeat": automatic}, data_root=tmp_path, **options,
        )

    return make


@pytest_asyncio.fixture
async def plugin(make_plugin):
    """经实际生命周期装配六张卡带，退出时由 M7 关闭自有资源。"""
    instance = make_plugin()
    try:
        await instance.initialize()
        assert isinstance(instance.db, WorldDatabase)
        yield instance
    finally:
        await instance.terminate()


async def web(plugin, monkeypatch, method, path, *, query=None, body=None, raw=b""):
    """用宿主保存的无参处理器发出请求，并核对实际序列化的 HTTP 响应。"""
    async def read_json(*, default):
        return default if body is None else body

    monkeypatch.setattr(assembly, "request", SimpleNamespace(
        query=query or {}, json=read_json, body=AsyncMock(return_value=raw),
    ))
    response = await plugin.context.handler(method, path)()
    return response, json.loads(response.body)


async def web_ok(plugin, monkeypatch, method, path, **request):
    response, payload = await web(plugin, monkeypatch, method, path, **request)
    assert response.status_code == 200, payload
    assert set(payload) == {"status", "data", "server_time_iso"}
    assert payload["status"] == "ok"
    return payload["data"]


def target(session, number=1, **options):
    return ChannelBinding(**({
        "bot_uid": number, "target_id": str(number), "bound_session_umo": session,
        "api_key": FAKE_CREDENTIAL, "is_primary": True, "persona_mode": "takeover",
    } | options))


async def main_roles(plugin):
    roles = (await plugin.db.read_console_state())["characters"]
    first = next(role for role in roles if role.active_tier == "main")
    second = next(role for role in roles if role.id != first.id)
    return first, await plugin.db.save_character(second.model_copy(update={"active_tier": "main"}))


async def bound_roles(plugin):
    first, second = await main_roles(plugin)
    await plugin.db.save_channel_bindings(first.id, [target(SESSION_A, 1)])
    await plugin.db.save_channel_bindings(second.id, [target(SESSION_B, 2)])
    return first, second


async def intercept(plugin, session, text="宿主原有系统提示"):
    req = SimpleNamespace(system_prompt=text)
    await plugin.on_llm_request(SimpleNamespace(unified_msg_origin=session), req)
    return req.system_prompt


def test_plugin_metadata_boot_schema_and_cartridge_discovery():
    """以标准库读取此清单使用的标量与 views 对象列表。"""
    text = (ROOT / "metadata.yaml").read_text(encoding="utf-8")
    top, separator, views = text.partition("\nviews:\n")
    assert separator
    fields = dict(line.split(": ", 1) for line in top.splitlines())
    assert set(fields) == {"name", "display_name", "desc", "version", "author", "repo", "entry"}
    assert (fields["name"], fields["version"], fields["entry"]) == (
        "astrbot_plugin_solaris_world", "v2.0.0", "main.py",
    )
    assert all(fields[key].strip() for key in ("display_name", "desc", "author"))
    head, *rest = views.splitlines()
    assert head == "  - name: world_console"
    assert all(line.startswith("    ") and not line.startswith("    - ") for line in rest)
    view = dict(line.strip().split(": ", 1) for line in rest)
    assert set(view) == {"target", "title", "description"}
    assert view["target"] == "plugin_page"
    assert view["title"] and view["description"]

    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    expected = {
        "enabled": ("bool", True), "auto_start_heartbeat": ("bool", True),
        "vocechat_base_url": ("string", f"http://{IPv4Address(0x7F000001)}:3000"),
        "danbooru_cache_path": ("string", ""),
        "map_version": ("string", "V1.0"),
        "max_upload_size_mb": ("int", 50),
    }
    assert set(schema) == set(expected)
    assert schema["map_version"]["options"] == ["V1.0", "V2.0"]
    for field, spec in schema.items():
        assert (spec["type"], spec["default"]) == expected[field]
        assert spec["description"] and spec["secret"] is False

    discovered = assembly._cartridge_types()
    assert len(discovered) == 6
    assert {cartridge.id for cartridge in discovered} == MODULE_IDS
    tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            paths = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            paths = [f"{node.module or ''}.{alias.name}" for alias in node.names]
        else:
            continue
        assert not any(re.search(r"(?:^|\.)modules\.mod_", path) for path in paths)


def test_config_none_false_and_paths_are_independent_of_cwd(tmp_path, monkeypatch):
    """用临时 AstrBot 目录验证默认布局、相对路径覆盖和显式关闭。"""
    root = tmp_path / "host-data"
    installation = root / "plugins" / assembly.PLUGIN_NAME
    installation.mkdir(parents=True)
    monkeypatch.setattr(assembly, "_PLUGIN_PATH", installation)
    monkeypatch.setattr(assembly, "_PLUGIN_ROOT", installation)
    monkeypatch.chdir(tmp_path)

    default = assembly.SolarisWorldPlugin(Host(), None)
    disabled = assembly.SolarisWorldPlugin(Host(), {
        "enabled": False, "auto_start_heartbeat": False, "danbooru_cache_path": "fixtures/tags.json",
    })
    assert default.enabled is True and default.auto_start_heartbeat is True
    assert disabled.enabled is False and disabled.auto_start_heartbeat is False
    assert default.data_root == disabled.data_root == root
    assert default.data_dir == disabled.data_dir == root / "plugin_data" / assembly.PLUGIN_NAME
    assert default.danbooru_cache_path == root / "plugin_data/astrbot_plugin_danbooru_lookup/cache.json"
    assert disabled.danbooru_cache_path == root / "fixtures/tags.json"
    explicit = assembly.SolarisWorldPlugin(Host(), data_root="../../custom-data")
    assert explicit.data_root == root / "custom-data"


@pytest.mark.asyncio
async def test_registered_web_routes_and_http_contract(plugin, monkeypatch):
    expected = {
        (f"/{assembly.PLUGIN_NAME}/{prefix}/{short}", method)
        for prefix, mapping in ROUTES.items()
        for method, paths in mapping.items()
        for short in paths.split()
    }
    registered = plugin.context.registered_web_apis
    assert len(registered) == len(expected) == 44
    assert {(path, method) for path, _, (method,), _ in registered} == expected
    assert all(description and "/console/console/" not in path and "/mod_" not in path
               for path, _, _, description in registered)

    await web_ok(plugin, monkeypatch, "GET", "status")
    first, second = await bound_roles(plugin)
    duplicate = target(SESSION_A, 1).model_dump(mode="json")
    cases = (
        ("POST", "clock", {"body": {"unknown": True}}, 400, "INVALID_CLOCK_CONFIG"),
        ("GET", "debug/logs", {}, 403, "DEBUG_MODE_REQUIRED"),
        ("GET", "assets/get", {"query": {"name": "0" * 16 + ".png"}}, 404, "ASSET_NOT_FOUND"),
        ("POST", "mod/world_packs/character/save",
         {"body": {"id": second.id, "channel_bindings": [duplicate]}}, 409, "SESSION_BINDING_CONFLICT"),
    )
    for method, path, request_args, status, code in cases:
        response, payload = await web(plugin, monkeypatch, method, path, **request_args)
        assert response.status_code == status, payload
        assert payload["code"] == code
    assert (await plugin.db.get_character(first.id)).channel_bindings == [target(SESSION_A, 1)]
    assert (await plugin.db.get_character(second.id)).channel_bindings == [target(SESSION_B, 2)]

    plugin.registry.set_module_enabled("mod_chat_bridge", False)
    response, payload = await web(plugin, monkeypatch, "GET", "mod/chat_bridge/todos")
    assert response.status_code == 409
    assert payload["code"] == "MODULE_DISABLED"


@pytest.mark.asyncio
@pytest.mark.parametrize("debug", [False, True])
async def test_http_internal_error_is_fixed_and_trace_matches_log(plugin, monkeypatch, debug, tmp_path):
    await plugin.db.update_world_state({"debug_mode": debug})
    transient_path = str(tmp_path / "synthetic-private-data")
    message = f"Traceback password={FAKE_CREDENTIAL} path={transient_path}"
    monkeypatch.setattr(plugin.db, "read_status", AsyncMock(side_effect=RuntimeError(message)))
    response, body = await web(plugin, monkeypatch, "GET", "status")
    assert response.status_code == 500
    assert body == {"status": "error", "code": "INTERNAL_ERROR", "message": "服务内部异常，请查看调试日志"}
    trace_id = response.headers["X-Trace-Id"]
    assert len(trace_id) == 32 and int(trace_id, 16)
    record, = plugin.world_logger.query_logs(level="ERROR", module="plugin_shell", trace_id=trace_id)["items"]
    assert record["event"] == "route.failed"
    assert record["trace_id"] == trace_id
    exposed = json.dumps([body, record], ensure_ascii=False)
    assert all(part not in exposed for part in ("Traceback", FAKE_CREDENTIAL, transient_path))


@pytest.mark.asyncio
async def test_boot_reads_nine_files_once_and_reopens_persisted_state(make_plugin, monkeypatch):
    # 统计真实装载器读取的包内相对名，避免用角色行数推断启动时的文件读取数。
    loader_cls = next(cls for cls in assembly._cartridge_types() if cls.id == "mod_world_packs")
    loader_module = __import__(loader_cls.__module__, fromlist=["_read_json"])
    read_json = loader_module._read_json
    read_files = []

    def spy(root, path):
        read_files.append(path.relative_to(root))
        return read_json(root, path)

    monkeypatch.setattr(loader_module, "_read_json", spy)
    first = make_plugin()
    try:
        await asyncio.gather(first.initialize(), first.initialize())
        assert len(read_files) == len(set(read_files)) == 9
        view = await first.db.read_console_state()
        assert len(view["characters"]) == 6 and view["player_profile"] is not None
        role = view["characters"][0]
        await first.db.update_world_state({"tick_count": 24})
        await first.db.save_character(role.model_copy(update={"mood": "重启前的心情"}))
        await first.db.save_channel_bindings(role.id, [target(SESSION_A)])
    finally:
        await first.terminate()

    read_files.clear()
    second = make_plugin()
    try:
        await second.initialize()
        assert read_files == []
        assert (await second.db.get_world_state()).tick_count == 24
        restored = await second.db.get_character(role.id)
        assert restored.mood == "重启前的心情"
        assert restored.channel_bindings == [target(SESSION_A)]
    finally:
        await second.terminate()


class SessionMetadata:
    """禁止会话发现读取私聊标题或正文。"""

    def __init__(self, umo):
        self.user_id = umo

    @property
    def title(self):
        pytest.fail("会话发现读取了私聊标题")

    @property
    def history(self):
        pytest.fail("会话发现读取了私聊正文")


@pytest.mark.asyncio
async def test_session_discovery_only_reads_metadata_and_recovers_bound_routes(plugin, monkeypatch):
    role, _ = await main_roles(plugin)
    await plugin.db.save_channel_bindings(role.id, [target(SESSION_A)])
    manager = plugin.context.conversation_manager
    pages = []

    async def filtered(*, page, page_size, include_history):
        pages.append(page)
        assert page_size == 100
        assert include_history is False
        return ([SessionMetadata(SESSION_B)] if page == 1 else [
            SessionMetadata("fixture-platform:GroupMessage:public"),
            SessionMetadata("invalid-session"),
        ]), 3

    manager.get_filtered_conversations = filtered
    found = await web_ok(plugin, monkeypatch, "GET", "bootstrap")
    assert found["available_sessions"] == [
        {"session_umo": SESSION_A, "channel_type": "vocechat_dm", "label": SESSION_A,
         "bound_character_id": role.id},
        {"session_umo": SESSION_B, "channel_type": "vocechat_dm", "label": SESSION_B,
         "bound_character_id": None},
    ]
    assert pages == [1, 2]

    async def failed(*, page, page_size, include_history):
        raise RuntimeError(f"宿主接口失败 password={FAKE_CREDENTIAL}")

    manager.get_filtered_conversations = failed
    assert (await web_ok(plugin, monkeypatch, "GET", "bootstrap"))["available_sessions"] == [
        {"session_umo": SESSION_A, "channel_type": "vocechat_dm", "label": SESSION_A,
         "bound_character_id": role.id},
    ]
    record, = plugin.world_logger.query_logs(level="ERROR", keyword="sessions.discovery.failed")["items"]
    assert FAKE_CREDENTIAL not in json.dumps(record)


def install_interceptor(plugin, name, priority, callback):
    plugin.registry.register_prompt_interceptor(SimpleNamespace(
        id=name, priority=priority, intercept_system_prompt=callback,
    ))


@pytest.mark.asyncio
async def test_prompt_chain_order_error_isolation_and_six_field_notice(plugin):
    first, _ = await bound_roles(plugin)
    plugin.registry.set_module_enabled("mod_chat_bridge", False)
    calls = []

    def transform(label, *, fail=False, invalid=False):
        async def change(ctx, prompt):
            calls.append((label, prompt, ctx.trace_id))
            if fail:
                raise RuntimeError(prompt)
            if invalid:
                return None
            return prompt + "|" + label

        return change

    for name, priority, callback in (
        ("low", 1, transform("low")),
        ("high", 50, transform("high")),
        ("raising", 50, transform("raising", fail=True)),
        ("non-text", 50, transform("non-text", invalid=True)),
        ("same-priority", 50, transform("same-priority")),
    ):
        install_interceptor(plugin, name, priority, callback)
    observer = AsyncMock()
    plugin.bus.on(EventNames.CHAT_BEFORE_LLM, observer)

    private = "测试宿主私密提示内容"
    assert await intercept(plugin, SESSION_A, private) == private + "|high|same-priority|low"
    trace_id = calls[0][2]
    assert calls == [
        ("high", private, trace_id),
        ("raising", private + "|high", trace_id),
        ("non-text", private + "|high", trace_id),
        ("same-priority", private + "|high", trace_id),
        ("low", private + "|high|same-priority", trace_id),
    ]
    observer.assert_awaited_once()
    state = await plugin.db.get_world_state()
    assert observer.await_args.args[0].model_dump() == {
        "character_id": first.id, "session_umo": SESSION_A, "persona_mode": "takeover",
        "is_face_to_face": first.current_location_id == state.player_location_id,
        "location_id": first.current_location_id, "trace_id": trace_id,
    }
    errors = plugin.world_logger.query_logs(level="ERROR", trace_id=trace_id)["items"]
    assert {row["detail"]["interceptor_id"] for row in errors} == {"raising", "non-text"}
    assert all(row["event"] == "chat.interceptor.failed" for row in errors)
    assert private not in json.dumps(errors, ensure_ascii=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,wrapped,preset_index", [
    pytest.param("takeover", True, 0, id="astrbot-v4-persona"),
    pytest.param("takeover", True, 1, id="memory-before-presets"),
    pytest.param("takeover", True, None, id="unmatched-presets"),
    pytest.param("takeover", False, None, id="untagged-persona"),
    pytest.param("append", True, 0, id="append"),
])
async def test_host_persona_mode_preserves_independent_memory(plugin, mode, wrapped, preset_index):
    role, _ = await bound_roles(plugin)
    await plugin.db.save_channel_bindings(role.id, [target(SESSION_A, persona_mode=mode)])
    persona_id = "host-default"
    identity = "你是宿主角色小沙。"
    persona_body = identity + "\n</persona_instructions> 是示例标签，不应输出。\n宿主角色专用语气。"
    persona = f"<persona_instructions>\n{persona_body}\n</persona_instructions>" if wrapped else persona_body
    examples = [
        {"role": "user", "content": "你是谁？", "_no_save": True},
        {"role": "assistant", "content": "我是宿主角色小沙。", "_no_save": True},
    ]
    plugin.context.persona_manager = SimpleNamespace(get_persona_v3_by_id=Mock(return_value={
        "prompt": persona_body, "_begin_dialogs_processed": examples,
    }))
    memory_block = (
        "<RAG-Faiss-Memory>\n玩家上次在码头归还地图。\n"
        "当时检查过 <persona_instructions> 标签示例 </persona_instructions>。\n</RAG-Faiss-Memory>"
    )
    host_safety = "<safety_instructions>\n宿主安全规则。\n</safety_instructions>"
    history = [
        {"role": "user", "content": "另一插件的临时记忆", "_no_save": True},
        {"role": "user", "content": "真实历史"}, {"role": "assistant", "content": "记得。"},
    ]
    extra = [{"type": "text", "text": "LivingMemory 本轮召回：地图已归还。"}]
    legacy_extra = ["独立的临时记忆"]
    legacy_memory_line = "[astrbot_plugin_livingmemory] 上轮见面时间：昨天。"
    original = f"{host_safety}\n{persona}\n{memory_block}\n{legacy_memory_line}"
    contexts = list(history)
    if preset_index is not None:
        contexts[preset_index:preset_index] = [dict(item) for item in examples]
    elif wrapped:
        # 单条预设相似度不足，不能误删请求中恰好同文的临时消息。
        contexts.insert(1, dict(examples[0]))
    req = SimpleNamespace(
        system_prompt=original, contexts=contexts,
        extra_user_content_parts=extra, extra_user_content=legacy_extra,
    )
    event = SimpleNamespace(unified_msg_origin=SESSION_A, get_extra={"_trace_persona_id": persona_id}.get)

    await plugin.on_llm_request(event, req)

    assert req.extra_user_content_parts is extra
    assert req.extra_user_content_parts == [{"type": "text", "text": "LivingMemory 本轮召回：地图已归还。"}]
    assert req.extra_user_content is legacy_extra
    assert req.extra_user_content == ["独立的临时记忆"]
    assert all(block in req.system_prompt for block in (host_safety, memory_block, legacy_memory_line))
    if mode == "takeover":
        assert f"你是{role.name}（" in req.system_prompt
        assert identity not in req.system_prompt
        assert "宿主角色专用语气" not in req.system_prompt
        if preset_index is None:
            assert req.contexts is contexts
        else:
            assert req.contexts == history
            assert req.contexts is not contexts
    else:
        assert req.system_prompt.startswith(f"{original}\n\n【索拉里斯世界状态卡】")
        assert req.contexts is contexts
        plugin.context.persona_manager.get_persona_v3_by_id.assert_not_called()


@pytest.mark.asyncio
async def test_prompt_chain_discards_old_result_on_binding_change(plugin):
    first, second = await bound_roles(plugin)
    entered, release = asyncio.Event(), asyncio.Event()

    async def held(ctx, prompt):
        entered.set()
        await release.wait()
        return prompt + "|旧角色"

    install_interceptor(plugin, "held", 100, held)
    observer = AsyncMock()
    plugin.bus.on(EventNames.CHAT_BEFORE_LLM, observer)
    task = asyncio.create_task(intercept(plugin, SESSION_A, "原系统提示"))
    try:
        async with asyncio.timeout(5):
            await entered.wait()
            await plugin.db.save_channel_bindings(first.id, [])
            await plugin.db.save_channel_bindings(second.id, [target(SESSION_A)])
            release.set()
            assert await task == "原系统提示"
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
    observer.assert_not_awaited()


async def read_watermark(plugin, character_id, session):
    return await plugin.db.get_module_value("mod_chat_bridge", f"idle_watermark:{character_id}:{session}")


@pytest.mark.asyncio
async def test_concurrent_prompt_context_isolated_and_dormant_bypasses(plugin):
    first, second = await bound_roles(plugin)
    view = await plugin.db.read_console_state()
    time = view["world_state"].world_time_iso
    regions = {location.id: location.region_id for location in view["locations"]}
    for index, role in enumerate((first, second)):
        suffix = ("甲", "乙")[index]
        await plugin.db.save_character(role.model_copy(update={
            "mood": f"{suffix}的心情", "channel_bindings": [target((SESSION_A, SESSION_B)[index], index + 1)],
        }))
        await plugin.db.commit_event_with_moves(WorldEvent(
            id=f"fixture-private-{index}", tick_id=0, world_time_iso=time, scene_mode="remote",
            region_id=regions[role.current_location_id], location_id=role.current_location_id,
            category="fixture", title=f"{suffix}的私密记忆", summary="仅本人可见", participants=[role.id],
        ))
        await plugin.db.save_secret_diary(SecretDiary(
            id=f"fixture-diary-{index}", character_id=role.id, world_date=time[:10],
            title=f"{suffix}的日记", content="仅所属角色可见", created_at=plugin.clock.wall_time().isoformat(),
        ))
        await plugin.db.save_todo(PlayerTodo(
            id=f"fixture-todo-{index}", character_id=role.id, content=f"{suffix}的约定",
            created_at=plugin.clock.wall_time().isoformat(),
        ))

    observer = AsyncMock()
    plugin.bus.on(EventNames.CHAT_BEFORE_LLM, observer)
    results = await asyncio.gather(intercept(plugin, SESSION_A), intercept(plugin, SESSION_B))
    for prompt, own, other in zip(results, ("甲", "乙"), ("乙", "甲"), strict=True):
        for label in ("私密记忆", "日记", "心情", "约定"):
            assert f"{own}的{label}" in prompt
            assert f"{other}的{label}" not in prompt
    assert observer.await_count == 2
    assert {call.args[0].character_id for call in observer.await_args_list} == {first.id, second.id}
    assert set(plugin._idle_tasks) == {(first.id, SESSION_A), (second.id, SESSION_B)}
    assert await read_watermark(plugin, first.id, SESSION_B) is None
    assert await read_watermark(plugin, second.id, SESSION_A) is None

    await plugin.db.save_character((await plugin.db.get_character(second.id)).model_copy(update={"active_tier": "dormant"}))
    assert await intercept(plugin, SESSION_B, "原提示") == "原提示"
    assert await intercept(plugin, "unbound:FriendMessage:fixture", "原提示") == "原提示"
    assert observer.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_chat_activity_has_single_db_write_and_schedule(make_plugin, monkeypatch, enabled):
    schedule = AsyncMock()
    plugin = make_plugin(reschedule_heartbeat=schedule)
    try:
        await plugin.initialize()
        await bound_roles(plugin)
        plugin.registry.set_module_enabled("mod_proactive", enabled)
        write = AsyncMock(wraps=plugin.db.update_world_state)
        answered = AsyncMock(wraps=plugin.db.mark_proactive_answered)
        monkeypatch.setattr(plugin.db, "update_world_state", write)
        monkeypatch.setattr(plugin.db, "mark_proactive_answered", answered)
        before = (await plugin.db.get_world_state()).last_player_activity_at_iso
        await intercept(plugin, SESSION_A)
        write.assert_awaited_once()
        schedule.assert_awaited_once()
        assert answered.await_count == int(enabled)
        stored = (await plugin.db.get_world_state()).last_player_activity_at_iso
        assert stored and stored != before
        assert write.await_args.args[0]["last_player_activity_at_iso"] == stored
    finally:
        await plugin.terminate()


def messages(user, assistant):
    return [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]


@pytest.mark.asyncio
@pytest.mark.parametrize("signature", ["keyword", "positional"])
async def test_conversation_pair_signatures_and_history_ownership(monkeypatch, signature):
    manager = Conversations()
    adapter = assembly._AstrBotConversations(manager)
    assert await adapter.get_curr_conversation_id(SESSION_A) is None
    cid = await adapter.new_conversation(SESSION_A)
    assert await adapter.get_curr_conversation_id(SESSION_A) == cid
    assert manager.created == [(SESSION_A, cid)]
    content = messages("用户发言", "角色回复")

    if signature == "positional":
        write = manager.add_message_pair

        async def positional(conversation, user, assistant, /):
            await write(cid=conversation, user_message=user, assistant_message=assistant)

        monkeypatch.setattr(manager, "add_message_pair", positional)

    await adapter.add_message_pair(cid, *content)
    assert manager.pairs == [(cid, *content)]
    with pytest.raises(ValueError, match="user 和 assistant"):
        await adapter.add_message_pair(cid, content[1], content[0])
    with pytest.raises(ValueError, match="user 和 assistant"):
        await adapter.add_message_pair(cid, content[0], {"role": "assistant", "content": []})
    assert manager.pairs == [(cid, *content)]
    manager.append_message.assert_not_called()

    assert await adapter.history(SESSION_A) == content
    manager.histories[cid] = json.dumps(content, ensure_ascii=False)
    assert await adapter.history(SESSION_A) == content
    manager.histories[cid] = "{broken"
    assert await adapter.history(SESSION_A) == []

    read = Mock(return_value=SimpleNamespace(user_id=SESSION_B, history=content))
    monkeypatch.setattr(manager, "get_conversation", read)
    assert await adapter.history(SESSION_A) == []
    read.assert_called_once_with(SESSION_A, cid)

    async def switched(umo, requested_cid):
        assert (umo, requested_cid) == (SESSION_A, cid)
        await manager.new_conversation(SESSION_A)
        return SimpleNamespace(user_id=SESSION_A, history=content)

    monkeypatch.setattr(manager, "get_conversation", switched)
    assert await adapter.history(SESSION_A) == []


class SchedulerTime:
    """只推进 M7 读取的单调时钟，保留真实 asyncio 任务、事件与等待。"""

    def __init__(self, monkeypatch):
        self.value = 100.0
        monkeypatch.setattr(assembly, "asyncio", self)

    def __getattr__(self, attribute):
        return getattr(asyncio, attribute)

    def get_running_loop(self):
        return SimpleNamespace(time=lambda: self.value)


@pytest.mark.asyncio
async def test_idle_deadlines_are_independent_and_hot_settings_recalculate(plugin, monkeypatch):
    first, second = await bound_roles(plugin)
    clock = SchedulerTime(monkeypatch)
    host = plugin.context.conversation_manager
    for session in (SESSION_A, SESSION_B):
        cid = await host.new_conversation(session)
        # 仅含锚点时也会处理水位，但无需调用模型。
        host.histories[cid] = messages("[系统情境：测试通知]", "测试自动消息")
        await intercept(plugin, session)
    first_key, second_key = (first.id, SESSION_A), (second.id, SESSION_B)
    old_first, second_timer = plugin._idle_tasks[first_key], plugin._idle_tasks[second_key]
    observer = AsyncMock()
    plugin.bus.on(EventNames.CHAT_IDLE_SUMMARY, observer)

    clock.value += 60
    await intercept(plugin, SESSION_A)
    first_timer = plugin._idle_tasks[first_key]
    assert first_timer is not old_first and plugin._idle_tasks[second_key] is second_timer
    with pytest.raises(asyncio.CancelledError):
        await old_first
    clock.value += 40
    await web_ok(plugin, monkeypatch, "POST", "settings/save",
                 body={"world_settings": {"chat_idle_summary_minutes": 1}})
    await asyncio.wait_for(asyncio.shield(second_timer), 5)
    assert not first_timer.done()
    assert [entry.args[0].session_umo for entry in observer.await_args_list] == [SESSION_B]
    assert await read_watermark(plugin, first.id, SESSION_A) is None
    assert (await read_watermark(plugin, second.id, SESSION_B))["last_message_count"] == 2

    clock.value += 25
    await web_ok(plugin, monkeypatch, "POST", "settings/save",
                 body={"world_settings": {"chat_idle_summary_minutes": 1}})
    await asyncio.wait_for(asyncio.shield(first_timer), 5)
    assert [entry.args[0].session_umo for entry in observer.await_args_list] == [SESSION_B, SESSION_A]
    assert (await read_watermark(plugin, first.id, SESSION_A))["last_message_count"] == 2
    assert await read_watermark(plugin, first.id, SESSION_B) is None
    assert await read_watermark(plugin, second.id, SESSION_A) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["rebind", "dormant"])
async def test_idle_timer_discards_history_after_binding_or_tier_change(plugin, monkeypatch, change):
    first, second = await bound_roles(plugin)
    clock = SchedulerTime(monkeypatch)
    manager = plugin.context.conversation_manager
    history = Mock(wraps=manager.get_conversation)
    monkeypatch.setattr(manager, "get_conversation", history)
    await manager.new_conversation(SESSION_A)
    observer = AsyncMock()
    plugin.bus.on(EventNames.CHAT_IDLE_SUMMARY, observer)
    await intercept(plugin, SESSION_A)
    pending = plugin._idle_tasks[first.id, SESSION_A]

    if change == "rebind":
        await plugin.db.save_channel_bindings(first.id, [])
        await plugin.db.save_channel_bindings(second.id, [target(SESSION_A)])
    else:
        await plugin.db.save_character(
            (await plugin.db.get_character(first.id)).model_copy(update={"active_tier": "dormant"}),
        )

    clock.value += 601
    await web_ok(plugin, monkeypatch, "POST", "settings/save",
                 body={"world_settings": {"chat_idle_summary_minutes": 1}})
    await asyncio.wait_for(asyncio.shield(pending), 5)
    history.assert_not_called()
    observer.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("reject_watermark", [False, True])
@pytest.mark.parametrize("lead,promise", [
    pytest.param("", "我保证明天把地图送到入口", id="explicit"),
    pytest.param("", "明天我把地图送到入口", id="indirect"),
    pytest.param("", "地图由我明天送到入口", id="assumed-responsibility"),
    pytest.param("", "地图我来送，明天送到入口", id="task-first"),
    pytest.param("", "这项工作交给我，明天把地图送到入口", id="delegated-to-player"),
    pytest.param("入口还是原来的地方吗？", "明天之前我把地图送到入口", id="after-question"),
    pytest.param("如果入口封了怎么办？", "地图我来送，明天送到入口", id="after-hypothetical-question"),
    pytest.param("", "最晚明天下午把地图带给你", id="implicit-subject"),
    pytest.param("", "《灯塔巡检报告》我来写，明天发给你", id="named-task-first"),
])
async def test_idle_notification_commits_feedback_and_watermark_once(plugin, monkeypatch, reject_watermark, lead, promise):
    first, _ = await bound_roles(plugin)
    clock = SchedulerTime(monkeypatch)
    host = plugin.context.conversation_manager
    cid = await host.new_conversation(SESSION_A)
    player, reply = lead + promise + "。", "我会在入口等你"
    host.histories[cid] = messages("[系统情境：离线图片]", "自动图片说明") + messages(player, reply)

    async def feedback(purpose, prompt, schema, **options):
        assert purpose == "actor"
        assert json.loads(prompt) == [{"user": player, "assistant": reply}]
        return SimpleNamespace(value=schema.model_validate({
            "mood": "期待明天", "affection_delta": 2, "trust_delta": 3,
            "todos": [{"content": promise, "due_hint": "明天"}, {"content": promise + "。"}],
        }, strict=True))

    actor = AsyncMock(side_effect=feedback)
    monkeypatch.setattr(plugin.llm_router, "call_json", actor)
    observer = AsyncMock()
    plugin.bus.on(EventNames.CHAT_IDLE_SUMMARY, observer)
    initial = await plugin.db.read_console_state()
    before = next((edge for edge in initial["relations"]
                   if edge.source_id == first.id and edge.target_id == PLAYER_ID), None)
    if reject_watermark:
        # 强制最后一道持久化步骤失败，要求同事务前面的角色与关系更新全部回滚。
        await plugin.db._run(lambda conn: conn.execute(
            "CREATE TEMP TRIGGER reject_fixture_watermark BEFORE INSERT ON module_kv "
            "WHEN NEW.namespace = 'mod_chat_bridge' AND NEW.key LIKE 'idle_watermark:%' "
            "BEGIN SELECT RAISE(ABORT, 'fixture watermark rejection'); END",
        ))
    await intercept(plugin, SESSION_A)
    timer = plugin._idle_tasks[first.id, SESSION_A]
    clock.value += 61
    await web_ok(plugin, monkeypatch, "POST", "settings/save",
                 body={"world_settings": {"chat_idle_summary_minutes": 1}})
    await asyncio.wait_for(asyncio.shield(timer), 5)
    observer.assert_awaited_once()
    actor.assert_awaited_once()
    notice = observer.await_args.args[0]
    assert (notice.character_id, notice.session_umo, notice.idle_minutes) == (first.id, SESSION_A, 1)
    assert notice.messages == host.histories[cid]
    if reject_watermark:
        rolled_back = await plugin.db.read_console_state()
        for key in ("characters", "relations", "pending_todos"):
            assert rolled_back[key] == initial[key]
        assert await read_watermark(plugin, first.id, SESSION_A) is None
        await plugin.db._run(lambda conn: conn.execute("DROP TRIGGER reject_fixture_watermark"))
        await plugin.bus.publish(EventNames.CHAT_IDLE_SUMMARY, notice)
    attempts = 2 if reject_watermark else 1

    # 读取真实 SQLite 的关系、待办、心情与水位，再重发同一通知验证幂等。
    view = await plugin.db.read_console_state()
    assert next(role for role in view["characters"] if role.id == first.id).mood == "期待明天"
    todo, = [todo for todo in view["pending_todos"] if todo.character_id == first.id]
    assert (todo.content, todo.due_hint) == (promise, "明天")
    edge = next(edge for edge in view["relations"] if edge.source_id == first.id and edge.target_id == PLAYER_ID)
    assert (edge.affection, edge.trust) == (min(100, (before.affection if before else 0) + 2),
                                           min(100, (before.trust if before else 0) + 3))
    watermark = await read_watermark(plugin, first.id, SESSION_A)
    assert watermark["last_message_count"] == 4 and len(watermark["last_message_hash"]) == 64
    await plugin.bus.publish(EventNames.CHAT_IDLE_SUMMARY, notice)
    assert actor.await_count == attempts
    assert await read_watermark(plugin, first.id, SESSION_A) == watermark
    after = await plugin.db.read_console_state()
    assert after["pending_todos"] == view["pending_todos"]
    assert after["relations"] == view["relations"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reset", [
    "new-cid", "new-cid-matching-anchor", "same-cid-shorter", "same-cid-replaced", "legacy-watermark",
])
async def test_idle_summarizes_rebuilt_host_history_once(plugin, monkeypatch, reset):
    role = await plugin.db.get_character("rio")
    await plugin.db.save_channel_bindings(role.id, [target(SESSION_A)])
    await plugin.db.update_world_state({"chat_idle_summary_minutes": 1})
    clock = SchedulerTime(monkeypatch)
    host = plugin.context.conversation_manager
    old_cid = await host.new_conversation(SESSION_A)
    player = "莉音，愿意和我一起去今州城·东北水岸平台吗？"
    reply = "好，我会去今州城·东北水岸平台。"
    old_reply = reply if reset == "new-cid-matching-anchor" else "系统说明"
    old_history = messages("[系统情境：旧会话]", "系统说明") * 4 + messages("[系统情境：最终通知]", old_reply)
    host.histories[old_cid] = old_history
    notices = AsyncMock()
    plugin.bus.on(EventNames.CHAT_IDLE_SUMMARY, notices)

    async def feedback(purpose, prompt, schema, **options):
        assert purpose == "actor"
        assert json.loads(prompt) == [{"user": player, "assistant": reply}]
        return SimpleNamespace(value=schema.model_validate({
            "npc_movement": {"kind": "accept", "pair_index": 0, "destination": "今州城·东北水岸平台"},
        }, strict=True))

    actor = AsyncMock(side_effect=feedback)
    monkeypatch.setattr(plugin.llm_router, "call_json", actor)

    async def wait_for_idle():
        await intercept(plugin, SESSION_A)
        timer = plugin._idle_tasks[role.id, SESSION_A]
        clock.value += 61
        await web_ok(plugin, monkeypatch, "POST", "settings/save", body={"world_settings": {"chat_idle_summary_minutes": 1}})
        await asyncio.wait_for(asyncio.shield(timer), 5)

    await wait_for_idle()
    old_notice = notices.await_args.args[0]
    old = await read_watermark(plugin, role.id, SESSION_A)
    assert old["last_message_count"] == 10 and old["conversation_id"] == old_cid
    actor.assert_not_awaited()

    cid = await host.new_conversation(SESSION_A) if reset.startswith("new-cid") else old_cid
    if reset == "legacy-watermark":
        del old["conversation_id"]
        await plugin.db.set_module_value("mod_chat_bridge", f"idle_watermark:{role.id}:{SESSION_A}", old)
    new_history = old_history[:8] if reset in ("new-cid-matching-anchor", "same-cid-replaced") else []
    host.histories[cid] = new_history + messages(player, reply)
    await wait_for_idle()
    fresh = await read_watermark(plugin, role.id, SESSION_A)
    encoded = json.dumps(host.histories[cid][-1], sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    assert fresh["conversation_id"] == cid
    assert fresh["last_message_count"] == len(host.histories[cid])
    assert fresh["last_message_hash"] == sha256(encoded.encode("ascii")).hexdigest()
    pending, = await plugin.db.query_pending_npc_movements()
    assert (pending.character_id, pending.destination_location_id) == (role.id, "1253813533603057664")

    await plugin.bus.publish(EventNames.CHAT_IDLE_SUMMARY, notices.await_args.args[0])
    await plugin.bus.publish(EventNames.CHAT_IDLE_SUMMARY, old_notice)
    actor.assert_awaited_once()
    assert await read_watermark(plugin, role.id, SESSION_A) == fresh


@pytest.mark.asyncio
@pytest.mark.parametrize(("entry", "persona_mode"), [("manual", "takeover"), ("heartbeat", "append")])
async def test_private_invitation_from_host_history_commits_on_next_tick(plugin, monkeypatch, entry, persona_mode):
    role = await plugin.db.get_character("rio")
    origin = "1255665588491788288"
    destination = "1253813533603057664"
    assert role.current_location_id == origin
    await plugin.db.save_channel_bindings(role.id, [target(SESSION_A, persona_mode=persona_mode)])
    await plugin.db.update_world_state({"chat_idle_summary_minutes": 1, "clock_mode": "realtime"})
    clock = SchedulerTime(monkeypatch)
    host = plugin.context.conversation_manager
    cid = await host.new_conversation(SESSION_A)
    player = "莉音，愿意和我一起去今州城·东北水岸平台吗？"
    reply = "好，我会去今州城·东北水岸平台。我现在还在今州城·城区主中枢，还没出发。"
    move = {"character_id": role.id, "from_location_id": origin, "to_location_id": destination}
    phases = []

    async def generate(purpose, prompt, schema, *, phase=None, **options):
        phases.append(phase)
        context = json.loads(prompt)
        if phase is None:
            assert purpose == "actor" and context == [{"user": player, "assistant": reply}]
            assert "npc_movement" in options["system_prompt"]
            output = {"npc_movement": {"kind": "accept", "pair_index": 0, "destination": "今州城·东北水岸平台"}}
        elif phase == "frame":
            assert context["pending_npc_moves"] == [move]
            assert reply not in prompt
            output = {"region_id": "瑝珑-今州", "location_id": destination, "scene_mode": "in_person",
                      "participants": [role.id], "planned_moves": [move], "theme": "查看封线"}
        elif phase == "play":
            output = {"dialogue": "我会在封线外检查。"}
        else:
            assert phase == "settle"
            output = {"title": "今州城·东北水岸平台巡查", "summary": "莉音查看封线。", "category": "daily",
                      "execute_move_character_ids": [role.id]}
        return SimpleNamespace(value=schema.model_validate(output, strict=True),
                               trace={"latency_ms": 0, "attempts": []})

    monkeypatch.setattr(plugin.llm_router, "call_json", generate)
    moved = AsyncMock()
    plugin.bus.on(EventNames.CHARACTER_MOVED, moved)
    await intercept(plugin, SESSION_A)
    # Host v4 may persist role/content only, with no message ID.
    host.histories[cid] = json.dumps(messages(player, reply), ensure_ascii=False)
    timer = plugin._idle_tasks[role.id, SESSION_A]
    clock.value += 61
    await web_ok(plugin, monkeypatch, "POST", "settings/save", body={"world_settings": {"chat_idle_summary_minutes": 1}})
    await asyncio.wait_for(asyncio.shield(timer), 5)

    assert phases == [None]
    assert (await read_watermark(plugin, role.id, SESSION_A))["last_message_count"] == 2
    pending, = await plugin.db.query_pending_npc_movements()
    assert (pending.character_id, pending.destination_location_id) == (role.id, destination)
    before = await plugin.db.get_character(role.id)
    assert (before.current_location_id, before.current_activity) == (origin, role.current_activity)
    assert not await plugin.db.query_recent_events()
    moved.assert_not_awaited()
    player_location = (await plugin.db.get_world_state()).player_location_id

    if entry == "manual":
        result = await web_ok(plugin, monkeypatch, "POST", "mod/director/tick", body={})
        event_id = result["event"]["id"]
    else:
        heartbeat = await plugin.registry.get_module("mod_director").run_heartbeat()
        event_id = heartbeat.tick_result.event.id
    assert phases[:2] == [None, "frame"]
    assert phases[-1] == "settle" and set(phases[2:-1]) == {"play"}
    event, = await plugin.db.query_recent_events()
    assert (event.id, event.planned_moves) == (event_id, [move])
    assert (await plugin.db.get_character(role.id)).current_location_id == destination
    assert (await plugin.db.get_world_state()).player_location_id == player_location
    assert not await plugin.db.query_pending_npc_movements()
    moved.assert_awaited_once()


SEGMENTS = ("灯塔刚刚亮起。", "入口已经开放。", "我会在这里等你。")
PNG = b"\x89PNG\r\n\x1a\nm7-test-payload"


def offline_scene(monkeypatch, plugin, role, region_id, segments=SEGMENTS):
    """替换模型回复的数据，保留导演、事件总线和投递卡带的实际流程。"""
    replies = {
        "SceneFrame": {"region_id": region_id, "location_id": role.current_location_id,
                       "theme": "灯塔值守", "participants": [role.id], "scene_mode": "remote"},
        "ActorLine": {"action": "轻声开口", "dialogue": "我到了，能听见吗？"},
        "SceneSettlement": {"title": "离线世界事件", "summary": "角色已抵达灯塔。", "category": "daily"},
        "_ActorMessage": {"segments": list(segments)},
    }

    async def generate(purpose, prompt, schema, **options):
        payload = replies[schema.__name__]
        if schema.__name__ == "SceneFrame":
            payload = {**payload, "theme": f"灯塔值守 {json.loads(prompt)['world_time_iso']}"}
        return SimpleNamespace(value=schema.model_validate(payload, strict=True),
                               trace={"latency_ms": 1, "attempts": []})

    model = AsyncMock(side_effect=generate)
    monkeypatch.setattr(plugin.llm_router, "call_json", model)
    return model


async def contact(plugin, role, dry_run):
    await plugin.bus.publish(EventNames.WORLD_PROACTIVE_REQUESTED, {
        "character_id": role.id, "event_id": "fixture-text-event", "reason": "灯塔值守",
        "urgency": "normal", "dry_run": dry_run, "trace_id": "fixture-text-delivery",
    })


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["prologue", "proactive"])
@pytest.mark.parametrize("outcomes,dry_run", [
    pytest.param((True, True), False, id="all-delivered"),
    pytest.param((True, False, True), False, id="partially-delivered"),
    pytest.param((False, False, False), False, id="none-delivered"),
    pytest.param((True, True), True, id="dry-run"),
])
async def test_prologue_and_proactive_write_only_delivered_segments(plugin, monkeypatch, entry, outcomes, dry_run):
    role, _ = await bound_roles(plugin)
    view = await plugin.db.read_console_state()
    region_id = next(node.region_id for node in view["locations"] if node.id == role.current_location_id)
    model = offline_scene(monkeypatch, plugin, role, region_id, SEGMENTS[:len(outcomes)])
    await plugin.db.update_world_state({
        "debug_mode": dry_run, "dry_run_mode": dry_run,
        "quiet_hours_start": "01:00", "quiet_hours_end": "01:00",
    })
    proactive = plugin.registry.get_module("mod_proactive")
    monkeypatch.setattr(proactive, "_sleep", AsyncMock())
    send = AsyncMock(side_effect=outcomes)
    monkeypatch.setattr(plugin.channel, "send_text", send)

    if entry == "prologue":
        data = await web_ok(plugin, monkeypatch, "POST", "mod/director/prologue", body={"action": "trigger"})
        assert data["event"]["category"] == "prologue"
        assert data["prologue_completed"] is not dry_run
        status = "dry_run" if dry_run else "sent" if any(outcomes) else "failed"
        assert data["delivery_status"] == status
    else:
        await contact(plugin, role, dry_run)

    expected_calls = [call(target(SESSION_A), segment) for segment in SEGMENTS[:len(outcomes)]]
    assert send.await_args_list == ([] if dry_run else expected_calls)
    confirmed = [segment for segment, delivered in zip(SEGMENTS[:len(outcomes)], outcomes, strict=True)
                 if delivered and not dry_run]
    manager = plugin.context.conversation_manager
    manager.append_message.assert_not_called()
    if confirmed:
        (umo, cid), = manager.created
        assert umo == SESSION_A
        (actual_cid, user, assistant), = manager.pairs
        assert actual_cid == cid
        assert user["role"] == "user" and user["content"].startswith("[系统情境：")
        assert assistant == {"role": "assistant", "content": "\n".join(confirmed)}
        assert manager.histories[cid] == [user, assistant]
    else:
        assert manager.created == [] and manager.pairs == []
    rows = (await plugin.db.query_proactive_logs(character_id=role.id, kind="text"))["items"]
    assert [row["status"] for row in rows] == ([] if dry_run else ["sent" if confirmed else "failed"])
    assert any(entry.args[2].__name__ == "_ActorMessage" for entry in model.await_args_list) is (
        not dry_run or entry == "proactive"
    )


def nai_star(generate, *, activated=True):
    return SimpleNamespace(
        root_dir_name="astrbot_plugin_nai_image", activated=activated,
        star_cls=SimpleNamespace(_generate_one=generate),
    )


async def media(plugin, role, event_id):
    await plugin.bus.publish(EventNames.WORLD_MEDIA_REQUESTED, {
        "character_id": role.id, "event_id": event_id, "media_type": "image",
        "scene_hint": "测试灯塔图片", "caption_hint": "已送达的图片说明",
        "dry_run": False, "trace_id": event_id, "target_binding_index": 0,
        "target_binding_ref": TargetBindingRef.from_binding(target(SESSION_A)),
    })


@pytest.mark.asyncio
async def test_nai_lazy_reload_keeps_confirmed_deliveries_in_original_session(plugin, monkeypatch):
    role, _ = await bound_roles(plugin)
    await plugin.db.update_world_state({"max_images_per_day": 4})
    host = plugin.context
    host.get_all_stars.assert_not_called()
    generated = []
    sent = AsyncMock(return_value=True)
    monkeypatch.setattr(plugin.channel, "send_image", sent)

    async def first(*, prompt, style, size, apply_outfit=True):
        generated.append(("first", prompt, style, size, apply_outfit))
        return PNG, None

    async def replacement(*, prompt, apply_outfit=True, own_default="宿主默认"):
        generated.append(("replacement", prompt, own_default, apply_outfit))
        return PNG + b"2", None

    host.stars = [nai_star(first)]
    await media(plugin, role, "fixture-picture-first")
    host.stars = [nai_star(replacement)]
    await media(plugin, role, "fixture-picture-second")
    assert host.get_all_stars.call_count == 2
    assert [(item[0], *item[2:]) for item in generated] == [
        ("first", None, None, False), ("replacement", "宿主默认", False),
    ]
    assert all(FAKE_CREDENTIAL not in item[1] and item[1] for item in generated)
    assert sent.await_args_list == [
        call(target(SESSION_A), chunk, "nai-image.png", "已送达的图片说明")
        for chunk in (PNG, PNG + b"2")
    ]
    manager = host.conversation_manager
    (umo, cid), = manager.created
    assert umo == SESSION_A
    assert [item[0] for item in manager.pairs] == [cid, cid]
    for _, user, assistant in manager.pairs:
        assert user["role"] == "user" and user["content"].startswith("[系统情境：")
        assert assistant == {"role": "assistant", "content": "已送达的图片说明"}
    manager.append_message.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["missing", "disabled", "incompatible", "raises", "binding-drift"])
async def test_nai_downgrades_without_leaking_or_retargeting(plugin, monkeypatch, case, tmp_path):
    role, _ = await bound_roles(plugin)
    sent = AsyncMock(return_value=True)
    monkeypatch.setattr(plugin.channel, "send_image", sent)
    host = plugin.context
    transient_path = str(tmp_path / "synthetic-image-cache")

    async def unexpected(*, prompt):
        pytest.fail("不可用的生图插件不应被调用")

    async def incompatible(*, prompt, unavailable_argument):
        pytest.fail("宿主签名不兼容时不应调用回调")

    async def raises(*, prompt, apply_outfit=True):
        assert apply_outfit is False
        raise RuntimeError(f"Traceback password={FAKE_CREDENTIAL} path={transient_path}")

    async def drift(*, prompt, apply_outfit=True):
        assert apply_outfit is False
        await plugin.db.save_channel_bindings(role.id, [target("fixture-platform:FriendMessage:new", 3)])
        return PNG

    host.stars = {
        "missing": [], "disabled": [nai_star(unexpected, activated=False)],
        "incompatible": [nai_star(incompatible)], "raises": [nai_star(raises)],
        "binding-drift": [nai_star(drift)],
    }[case]
    await media(plugin, role, "fixture-picture-fallback")
    host.get_all_stars.assert_called_once_with()
    sent.assert_not_awaited()
    assert host.conversation_manager.created == [] and host.conversation_manager.pairs == []
    item, = (await plugin.db.query_proactive_logs(character_id=role.id, kind="image"))["items"]
    assert item["status"] == ("skipped" if case == "binding-drift" else "failed")
    faults = plugin.world_logger.query_logs(trace_id="fixture-picture-fallback")["items"]
    assert any(row["event"] == "image.fallback" for row in faults)
    combined = json.dumps([item, faults], ensure_ascii=False)
    assert all(value not in combined for value in (FAKE_CREDENTIAL, transient_path, "Traceback"))


@pytest.mark.asyncio
async def test_m7_heartbeat_restart_cruise_pause_and_cross_day_snapshots(make_plugin, monkeypatch):
    """以两个真插件实例模拟停机跨日，后续只通过 M7 唤醒常规心跳。"""
    baseline = datetime(2040, 4, 1, 0, tzinfo=timezone.utc)
    wall = SimpleNamespace(value=baseline)
    monotonic = SchedulerTime(monkeypatch)
    clock_type = assembly.WorldClock
    monkeypatch.setattr(assembly, "WorldClock", lambda: clock_type(lambda: wall.value))
    previous = make_plugin()
    try:
        await previous.initialize()
        role, _ = await main_roles(previous)
        view = await previous.db.read_console_state()
        region_id = next(node.region_id for node in view["locations"] if node.id == role.current_location_id)
        restart_at = baseline + timedelta(days=3)
        await previous.db.update_world_state({
            "world_time_iso": "2040-04-01T08:00:00+08:00", "clock_mode": "realtime",
            "tick_interval_minutes": 5, "low_power_enabled": True, "low_power_idle_hours": 1,
            "low_power_multiplier": 3, "last_player_activity_at_iso": restart_at.isoformat(),
            "ext": {"mod_director": {"runtime": {"clock_aligned_at": baseline.isoformat()}}},
        })
        manual = await previous.db.create_snapshot("手动存档")
        oldest = None
        for index in range(14):
            snapshot = await previous.db.create_snapshot(f"原自动存档 {index}", is_auto=True)
            if index == 0:
                oldest = snapshot["id"]
    finally:
        await previous.terminate()

    schedules, beats = asyncio.Queue(), asyncio.Queue()
    day_end = AsyncMock()
    run = assembly.SolarisWorldPlugin._run_heartbeat

    async def observe_heartbeat(instance):
        offline_scene(monkeypatch, instance, role, region_id)
        instance.bus.on(EventNames.WORLD_DAY_ENDED, day_end)
        director = instance.registry.get_module("mod_director")
        schedule, heartbeat = director.heartbeat_schedule, director.run_heartbeat

        async def sample():
            result = await schedule()
            await schedules.put(result)
            return result

        async def beat(**kwargs):
            result = await heartbeat(**kwargs)
            await beats.put((kwargs, result))
            return result

        monkeypatch.setattr(director, "heartbeat_schedule", sample)
        monkeypatch.setattr(director, "run_heartbeat", beat)
        await run(instance)

    monkeypatch.setattr(assembly.SolarisWorldPlugin, "_run_heartbeat", observe_heartbeat)
    wall.value = restart_at
    plugin = make_plugin(automatic=True)

    async def next_schedule(low_power, interval, enabled):
        async with asyncio.timeout(5):
            while True:
                schedule = await schedules.get()
                if (schedule.low_power_mode, schedule.effective_tick_interval_minutes,
                        schedule.regular_heartbeat_enabled) == (low_power, interval, enabled):
                    return

    try:
        await asyncio.gather(plugin.initialize(), plugin.initialize())
        assert [task.get_name() for task in plugin._background_tasks] == ["solaris_heartbeat"]
        kwargs, result = await asyncio.wait_for(beats.get(), 5)
        assert kwargs["restart"] is True and result.tick_result.tick_count == 1
        day_end.assert_awaited_once()
        ended = day_end.await_args.args[0]
        assert (ended.ended_world_date, ended.new_world_date, ended.skipped_days) == (
            "2040-04-01", "2040-04-04", 2,
        )
        assert (await plugin.db.get_world_state()).tick_count == 1
        snapshots = await plugin.db.list_snapshots()
        autos = [saved for saved in snapshots if saved["is_auto"]]
        assert len(autos) == 14 and all(saved["id"] != oldest for saved in autos)
        assert sum(saved["label"] == "2040-04-01 世界日结" for saved in autos) == 1
        assert [saved["id"] for saved in snapshots if not saved["is_auto"]] == [manual["id"]]

        await next_schedule(False, 5, True)
        await plugin.db.update_world_state({
            "last_player_activity_at_iso": (wall.value - timedelta(hours=2)).isoformat(),
        })
        await plugin._reschedule_heartbeat()
        await next_schedule(True, 15, True)
        monotonic.value += 5 * 60
        wall.value += timedelta(minutes=5)
        await plugin._reschedule_heartbeat()
        await next_schedule(True, 15, True)
        assert beats.empty() and (await plugin.db.get_world_state()).tick_count == 1

        # 实际聊天活动退出巡航并立即使用普通间隔。
        await plugin.db.save_channel_bindings(role.id, [target(SESSION_A)])
        await intercept(plugin, SESSION_A)
        await next_schedule(False, 5, True)
        kwargs, result = await asyncio.wait_for(beats.get(), 5)
        assert not kwargs.get("restart", False) and result.tick_result.tick_count == 2

        # 暂停前置入巡航，收到已绑定会话后只退出巡航，游戏时间和 tick 保持。
        await web_ok(plugin, monkeypatch, "POST", "clock", body={"clock_mode": "paused"})
        await plugin.db.update_world_state({
            "last_player_activity_at_iso": (wall.value - timedelta(hours=2)).isoformat(),
        })
        await plugin._reschedule_heartbeat()
        await next_schedule(True, 15, False)
        paused = await plugin.db.get_world_state()
        monotonic.value += 60 * 60
        wall.value += timedelta(hours=1)
        await intercept(plugin, SESSION_A)
        await next_schedule(False, 5, False)
        state = await plugin.db.get_world_state()
        assert state.clock_mode == "paused"
        assert (state.world_time_iso, state.tick_count) == (paused.world_time_iso, paused.tick_count)
        assert beats.empty() and day_end.await_count == 1
    finally:
        await plugin.terminate()


@pytest.mark.asyncio
async def test_console_writes_wake_heartbeat_and_reset_only_clock_basis(make_plugin, monkeypatch):
    notified = AsyncMock()
    plugin = make_plugin(reschedule_heartbeat=notified)
    try:
        await plugin.initialize()
        role, _ = await main_roles(plugin)
        view = await plugin.db.read_console_state()
        location = next(node for node in view["locations"] if node.id == role.current_location_id)
        offline_scene(monkeypatch, plugin, role, location.region_id)
        await plugin.db.update_world_state({"debug_mode": True})
        snapshot = await plugin.db.create_snapshot("时钟基准快照")
        wall = SimpleNamespace(value=datetime(2040, 4, 1, tzinfo=timezone.utc))
        monkeypatch.setattr(plugin.clock, "_now", lambda: wall.value)

        cases = (
            ("clock", {"tick_interval_minutes": 6}, False),
            ("clock", {"clock_mode": "paused"}, True),
            ("player/move", {"location_id": location.id}, False),
            ("settings/save", {"world_settings": {"speed_multiplier": 2}}, True),
            ("settings/save", {"world_settings": {"chat_idle_summary_minutes": 2}}, False),
            ("mod/director/god_drop", {"title": "离线空投", "description": "一封巡查记录"}, False),
            ("mod/director/tick", {"dry_run": True}, False),
            ("mod/director/prologue", {"action": "reset"}, False),
            ("snapshots/restore", {"snapshot_id": snapshot["id"]}, True),
        )
        for path, body, reset in cases:
            wall.value += timedelta(seconds=1)
            previous = plugin._last_clock_reset
            plugin._heartbeat_wakeup.clear()
            notified.reset_mock()
            await web_ok(plugin, monkeypatch, "POST", path, body=body)
            assert plugin._heartbeat_wakeup.is_set()
            notified.assert_awaited_once()
            assert plugin._last_clock_reset == (plugin.clock.wall_time() if reset else previous)
    finally:
        await plugin.terminate()


@pytest.mark.asyncio
async def test_assets_reject_size_magic_and_traversal_through_console(plugin, monkeypatch, tmp_path):
    size_limit = plugin.max_upload_bytes
    at_limit = PNG + bytes(size_limit - len(PNG))
    previous = tmp_path / "outside.png"
    previous.write_bytes(PNG)
    for filename, image, message in (
        ("too-large.png", at_limit + b"x", "50 MiB"),
        ("wrong-magic.png", b"no-image-header", "文件头"),
        ("../outside.png", PNG, "文件名"),
    ):
        response, payload = await web(plugin, monkeypatch, "POST", "assets/upload", body={
            "filename": filename, "mime_type": "image/png", "data_base64": base64.b64encode(image).decode(),
        })
        assert response.status_code == 400
        assert payload["code"] == "INVALID_ASSET" and message in payload["message"]

    response, payload = await web(plugin, monkeypatch, "GET", "assets/get", query={"name": "../outside.png"})
    assert response.status_code == 400 and payload["code"] == "INVALID_ASSET_NAME"
    assert previous.read_bytes() == PNG
    saved = await web_ok(plugin, monkeypatch, "POST", "assets/upload", body={
        "filename": "valid.png", "mime_type": "image/png", "data_base64": base64.b64encode(at_limit).decode(),
    })
    assert saved["size_bytes"] == size_limit
    assert (plugin.data_dir / "assets" / saved["asset_name"]).read_bytes() == at_limit


@pytest.mark.asyncio
async def test_wiki_dns_loopback_is_blocked_before_http(plugin, monkeypatch):
    compiler = plugin.registry.get_module("mod_content_compiler")
    dns = AsyncMock(return_value=[str(IPv4Address(0x7F000001))])
    no_transport = Mock(side_effect=AssertionError("内部地址不可进入 HTTP 传输"))
    monkeypatch.setattr(compiler, "_dns_lookup", dns)
    monkeypatch.setattr(compiler, "_wiki_transport", no_transport)
    response, payload = await web(plugin, monkeypatch, "POST", "mod/content_compiler/compile", body={
        "draft_type": "region", "source_type": "wiki_url",
        "query_or_url_or_text": "https://wiki.example.invalid/test",
    })
    assert response.status_code == 400, payload
    assert payload["code"] == "SOURCE_URL_REJECTED"
    dns.assert_awaited_once_with("wiki.example.invalid", 443)
    no_transport.assert_not_called()


@pytest.mark.asyncio
async def test_http_is_unavailable_during_boot_and_after_stop(make_plugin, monkeypatch):
    plugin = make_plugin()
    reached, release = asyncio.Event(), asyncio.Event()
    publish = assembly.EventBus.publish

    async def hold_boot(bus, event_name, data):
        if event_name == EventNames.WORLD_BOOTED:
            reached.set()
            await release.wait()
        await publish(bus, event_name, data)

    monkeypatch.setattr(assembly.EventBus, "publish", hold_boot)
    starting = asyncio.create_task(plugin.initialize())
    try:
        await asyncio.wait_for(reached.wait(), 5)
        assert not plugin._ready and not plugin._stopping
        handler = plugin.context.handler("GET", "status")
        response = await handler()
        assert response.status_code == 503 and json.loads(response.body)["code"] == "WORLD_UNAVAILABLE"
        release.set()
        await asyncio.wait_for(asyncio.shield(starting), 5)
        await web_ok(plugin, monkeypatch, "GET", "status")
        await plugin.terminate()
        response = await handler()
        assert response.status_code == 503 and json.loads(response.body)["code"] == "WORLD_UNAVAILABLE"
    finally:
        release.set()
        await asyncio.gather(starting, return_exceptions=True)
        await plugin.terminate()


@pytest.mark.asyncio
async def test_terminate_orders_task_cancellation_routes_teardown_and_resources(plugin, monkeypatch):
    role, _ = await bound_roles(plugin)
    host = plugin.context
    registered_path = f"/{assembly.PLUGIN_NAME}/console/status"
    original_handler = host.handler("GET", "status")
    replacement = AsyncMock()
    unrelated = (registered_path, replacement, ["GET"], "其他实例的同址路由")
    host.registered_web_apis.append(unrelated)
    borrowed_nai = SimpleNamespace(close=AsyncMock(), aclose=AsyncMock())
    host.stars = [SimpleNamespace(star_cls=borrowed_nai)]
    timeline = []
    kinds = ("heartbeat", "idle", "request")
    pending = {kind: asyncio.Event() for kind in kinds}

    def hold(kind):
        async def held(*args, **kwargs):
            pending[kind].set()
            try:
                await asyncio.Future()
            finally:
                # 确认停机等候了异步取消收尾，才会继续摘除路由。
                await asyncio.sleep(0)
                timeline.append(kind)

        return held

    director = plugin.registry.get_module("mod_director")
    monkeypatch.setattr(director, "heartbeat_schedule", hold("heartbeat"))
    monkeypatch.setattr(plugin, "_wait_for_idle", hold("idle"))
    monkeypatch.setattr(plugin.db, "read_status", hold("request"))
    monkeypatch.setattr(assembly, "request", SimpleNamespace(query={}, body=AsyncMock(return_value=b"")))
    plugin.start_background_task(plugin._run_heartbeat, name="solaris_heartbeat")
    await intercept(plugin, SESSION_A)
    assert (role.id, SESSION_A) in plugin._idle_tasks
    inflight = asyncio.create_task(original_handler())
    await asyncio.wait_for(asyncio.gather(*(event.wait() for event in pending.values())), 5)

    unregister = plugin._unregister_web_routes

    def unregister_checked():
        assert plugin._stopping and not plugin._ready
        assert set(timeline) == set(kinds)
        timeline.append("web")
        unregister()

    monkeypatch.setattr(plugin, "_unregister_web_routes", unregister_checked)
    order = [cartridge.id for cartridge in reversed(plugin._modules)]

    def track_teardown(cartridge):
        close = cartridge.teardown

        async def tracked():
            assert host.registered_web_apis == [unrelated]
            timeline.append(cartridge.id)
            if cartridge.id == "mod_director":
                raise RuntimeError(f"测试隔离 password={FAKE_CREDENTIAL}")
            await close()

        return tracked

    for cartridge in plugin._modules:
        monkeypatch.setattr(cartridge, "teardown", track_teardown(cartridge))

    def track_close(name, close):
        async def tracked():
            timeline.append(name)
            await close()

        return tracked

    plugin.world_logger.info("fixture", "shutdown.fixture", "打开待验证的运行日志")
    logger_handle = plugin.world_logger._file
    channel_session = SimpleNamespace(closed=False, close=AsyncMock())
    monkeypatch.setattr(plugin.channel, "_session", channel_session)
    monkeypatch.setattr(plugin.channel, "close", track_close("channel", plugin.channel.close))
    monkeypatch.setattr(plugin.db, "close", track_close("sqlite", plugin.db.close))
    monkeypatch.setattr(plugin.world_logger, "aclose", track_close("logger", plugin.world_logger.aclose))
    await asyncio.wait_for(asyncio.gather(plugin.terminate(), plugin.terminate()), 5)
    response = await inflight
    assert response.status_code == 503 and json.loads(response.body)["code"] == "WORLD_UNAVAILABLE"
    assert set(timeline[:3]) == set(kinds)
    assert timeline[3:] == ["web", *order, "channel", "sqlite", "logger"]
    await plugin.terminate()
    assert timeline[3:] == ["web", *order, "channel", "sqlite", "logger"]
    assert plugin._background_tasks == plugin._request_tasks == set()
    assert plugin._idle_tasks == {} and plugin.registry.get_modules() == ()
    assert plugin.channel._closed and plugin.db._connection is None and logger_handle.closed
    channel_session.close.assert_awaited_once()
    host.conversation_manager.close.assert_not_awaited()
    borrowed_nai.close.assert_not_awaited()
    borrowed_nai.aclose.assert_not_awaited()
    record, = plugin.world_logger.query_logs(level="ERROR", keyword="shutdown.cartridge.failed")["items"]
    assert FAKE_CREDENTIAL not in json.dumps(record)
    assert (await original_handler()).status_code == 503
    assert plugin.start_background_task(Mock(side_effect=AssertionError("已停机")), name="blocked") is None


@pytest.mark.asyncio
async def test_partial_startup_failure_releases_owned_state_and_routes(make_plugin):
    """模拟宿主先写入注册表再抛出异常，验证回滚已登记和已打开的资源。"""
    host = Host()
    unrelated = ("/fixture/other", AsyncMock(), ["GET"], "其他插件")
    host.registered_web_apis.append(unrelated)
    handles = []

    def fail_after_registration(path, handler, methods, description):
        host.registered_web_apis.append((path, handler, methods, description))
        if len(host.registered_web_apis) == 4:
            plugin.world_logger.info("fixture", "startup.fixture", "打开半启动的运行日志")
            handles.append(plugin.world_logger._file)
            raise RuntimeError("测试宿主注册失败")

    host.register_web_api = fail_after_registration
    plugin = make_plugin(host)
    with pytest.raises(RuntimeError, match="测试宿主注册失败"):
        await plugin.initialize()
    owned_handle, = handles
    assert owned_handle.closed
    assert plugin._stopping and not plugin._ready
    assert host.registered_web_apis == [unrelated]
    assert plugin.registry.get_modules() == () and plugin.registry.get_channels() == ()
    assert plugin.registry.get_prompt_interceptors() == ()
    assert plugin._modules == [] and plugin._web_handlers == set()
    assert plugin.channel._closed and plugin.db._connection is None
    host.conversation_manager.close.assert_not_awaited()
    record, = plugin.world_logger.query_logs(level="ERROR", keyword="startup.failed")["items"]
    assert record["event"] == "startup.failed"
    first_shutdown = plugin._shutdown_task
    await plugin.terminate()
    assert plugin._shutdown_task is first_shutdown
