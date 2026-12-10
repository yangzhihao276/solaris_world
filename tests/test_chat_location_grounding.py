"""Issue #43. Exercise private live replies at the host's history and delivery boundaries."""

import asyncio
import json
from importlib.metadata import PackageNotFoundError, version
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import pytest_asyncio

from kernel.models import ChannelBinding, NpcMovementFeedback, WorldEvent
from main import SolarisWorldPlugin


PRIVATE = "fixture:FriendMessage:player"
GROUP = "fixture:GroupMessage:room"
OTHER_PRIVATE = "fixture:FriendMessage:other"
ORIGIN = "1255665588491788288"
DESTINATION = "1253813533603057664"
STATUS = "我现在在【今州城·城区主中枢】。前往【今州城·东北水岸平台】的行程还在等待结算。我还没为这趟行程出发。"
ARRIVED = "我现在在【今州城·东北水岸平台】。目前没有待结算的行程。"
LIE = "我已经到今州城·东北水岸平台了。看见警戒线。"
STAMP = "2026-12-04T00:00:00+00:00"


class HostedEvent:
    def __init__(self, text, session=PRIVATE, streaming=True):
        self.unified_msg_origin = session
        self.message_str = text
        self.extras = {"enable_streaming": streaming}
        self.stop_event = Mock()

    def set_extra(self, key, value):
        self.extras[key] = value

    def get_extra(self, key, default=None):
        return self.extras.get(key, default)

    def is_private_chat(self):
        return ":FriendMessage:" in self.unified_msg_origin


class LyingProvider:
    provider_config = {"id": "fixture", "modalities": ["text"]}

    def __init__(self, make_reply, text):
        self.make_reply = make_reply
        self.text = text
        self.calls = []

    def get_model(self):
        return "fixture-model"

    async def text_chat(self, **_kwargs):
        self.calls.append("complete")
        return self.make_reply(self.text)

    async def text_chat_stream(self, **_kwargs):
        self.calls.append("stream")
        yield self.make_reply(self.text[:5], is_chunk=True)
        yield self.make_reply(self.text[5:], is_chunk=True)
        yield self.make_reply(self.text)


@pytest_asyncio.fixture
async def world(tmp_path):
    plugin = SolarisWorldPlugin(data_root=tmp_path, config={"auto_start_heartbeat": False})
    await plugin.initialize()
    try:
        character = await plugin.db.get_character("rio")
        assert character.current_location_id == ORIGIN
        node = next(node for node in (await plugin.db.read_console_state())["locations"] if node.id == DESTINATION)
        await plugin.db.save_locations([
            node.model_copy(update={"atmosphere": node.atmosphere + "值守区外侧有警戒线。"}),
        ])
        await plugin.db.save_channel_bindings(character.id, [
            ChannelBinding(bound_session_umo=PRIVATE), ChannelBinding(bound_session_umo=GROUP),
        ])
        assert await plugin.db.commit_idle_feedback(character.id, PRIVATE, {
            "last_message_count": 2, "last_message_hash": "fixture-reply", "last_summarized_at_iso": STAMP,
        }, npc_movement=NpcMovementFeedback(
            kind="accept", destination_location_id=DESTINATION, source_message_hash="a" * 64,
        ))
        yield plugin, character
    finally:
        await plugin.terminate()


async def commit_movement(plugin, character):
    pending = await plugin.db.get_pending_npc_movement(character.id, PRIVATE)
    await plugin.db.commit_event_with_moves(WorldEvent(
        id="fixture-move", category="daily", tick_id=1, world_time_iso=STAMP,
        region_id="瑝珑-今州", location_id=DESTINATION, scene_mode="in_person",
        title="巡查", summary="角色前往封线。", participants=[character.id],
    ), [{"character_id": character.id, "from_location_id": ORIGIN, "to_location_id": DESTINATION}],
        expected_npc_movements={character.id: pending.source_message_hash})
    assert await plugin.db.get_pending_npc_movement(character.id, PRIVATE) is None


def native_context(event, runner, cid):
    context = SimpleNamespace(
        event=event, agent_session=SimpleNamespace(runtime="astrbot", session_id=cid),
        _runtime=SimpleNamespace(_sessions={
            ("main", cid): SimpleNamespace(umo=event.unified_msg_origin, _runner=runner),
        }),
    )
    return context


async def drive_host(plugin, event, raw, *, during_generation=None):
    """Use the beta.2 ordering, including append-before-response-hook in native."""
    await plugin.prepare_location_reply(event)
    presentation_streaming = event.get_extra("enable_streaming")
    cid = "fixture-cid"
    request = SimpleNamespace(prompt=event.message_str, system_prompt="", conversation=SimpleNamespace(cid=cid))
    await plugin.on_llm_request(event, request)
    if during_generation is not None:
        await during_generation()
    provider = LyingProvider(lambda text, is_chunk=False: SimpleNamespace(
        role="assistant", completion_text=text, tools_call_name=[], is_chunk=is_chunk,
    ), raw)
    runner = SimpleNamespace(provider=provider, fallback_providers=[], streaming=presentation_streaming)
    runner.run_context = SimpleNamespace(context=native_context(event, runner, cid), messages=[])
    await plugin.prepare_native_location_reply(event, runner.run_context)
    delivered = []
    if runner.streaming:
        async for chunk in runner.provider.text_chat_stream():
            if chunk.is_chunk:
                delivered.append(chunk.completion_text)
            else:
                response = chunk
    else:
        response = await runner.provider.text_chat()
    history = [{"role": "user", "content": request.prompt}, {"role": "assistant", "content": response.completion_text}]
    await plugin.ground_buffered_location_reply(event, response)
    if not delivered:
        delivered.append(response.completion_text)
    assert runner.streaming == presentation_streaming
    assert provider.calls == ["stream" if presentation_streaming else "complete"]
    return delivered, history


@pytest.mark.asyncio
@pytest.mark.parametrize(("question", "streaming"), [
    ("你现在在哪里？", False), ("莉音，已经出发了吗？", True), ("到今州城·东北水岸平台了吗？", True),
    ("你走到哪了？", True), ("请问，你现在在什么地方？", False),
    ("你到了吗？", True), ("你在路上吗？", False), ("现在你人在哪儿？", False),
])
async def test_query_reports_committed_location_and_pending_intent(world, question, streaming):
    plugin, character = world
    delivered, history = await drive_host(plugin, HostedEvent(question, streaming=streaming), "我一切都好。" + LIE)
    assert delivered == [STATUS]
    assert history == [{"role": "user", "content": question}, {"role": "assistant", "content": STATUS}]
    assert (await plugin.db.get_character(character.id)).current_location_id == ORIGIN
    assert not await plugin.db.query_recent_events()


@pytest.mark.asyncio
@pytest.mark.parametrize("claim", [
    "我现在在今州城·东北水岸平台。", "我已经出发了。", "我正在赶往今州城·东北水岸平台。", "我在路上。",
    "我已经到今州城·东北水岸平台了。", "我已经抵达了今州城·东北水岸平台。", "到了坡口。", "到坡口了。", "看见警戒线。", "我看见了警戒线。",
])
async def test_spontaneous_unsafe_claim_is_replaced_before_history(world, claim):
    plugin, _ = world
    delivered, history = await drive_host(plugin, HostedEvent("路上小心，有什么消息随时说。"), claim)
    assert delivered == [STATUS]
    assert history[-1]["content"] == STATUS


@pytest.mark.asyncio
@pytest.mark.parametrize(("prompt", "reply"), [
    ("接着聊吧。", "引用一下：‘我已经到今州城·东北水岸平台了。看见警戒线。’"),
    ("接着聊吧。", "队友说：\n到了坡口。看见警戒线。"),
    ("接着聊吧。", "队友到了坡口。她看见了警戒线。"),
    ("接着聊吧。", "如果下雨，到了坡口就先停一停。"),
    ("接着聊吧。", "我明天会到今州城·东北水岸平台。看见警戒线的话就停一下。"),
    ("接着聊吧。", "我在地图上标出了今州城·东北水岸平台。到了吃饭的时间了。"),
    ("你在看书吗？", "是啊，我正在看书。"),
    ("你在书里看见了什么？", "看见警戒线。"),
    ("照片里有什么？", "我看见了警戒线。"),
    ("有人问过‘你现在在哪儿？’", "嗯，我记得这句话。"),
    ("小队出发了吗？", "我还没有小队的消息。"),
    ("队友到哪了？", "到了坡口。看见警戒线了。"),
    ("听你安排。", "我现在就出发。"),
    ("听你安排。", "我到今州城·东北水岸平台跟你会合。"),
])
async def test_non_claims_and_ordinary_chat_keep_original_reply(world, prompt, reply):
    delivered, history = await drive_host(world[0], HostedEvent(prompt), reply)
    assert delivered == [reply]
    assert history[-1]["content"] == reply


@pytest.mark.asyncio
async def test_earlier_reference_to_a_photo_does_not_hide_a_physical_sighting(world):
    event = HostedEvent("照片里是今州城·东北水岸平台。你现在路上看见什么了？")
    delivered, history = await drive_host(world[0], event, "看见警戒线。")
    assert delivered == [STATUS]
    assert history[-1]["content"] == STATUS


@pytest.mark.asyncio
async def test_correction_keeps_other_statements_in_the_reply(world):
    raw = "谢谢提醒！我已经到今州城·东北水岸平台了，明天会把地图带给你。队友说：‘看见警戒线了。’"
    expected = "谢谢提醒！" + STATUS + "明天会把地图带给你。队友说：‘看见警戒线了。’"
    delivered, history = await drive_host(world[0], HostedEvent("记得带地图。"), raw)
    assert delivered == [expected]
    assert history[-1]["content"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("session", [GROUP, OTHER_PRIVATE])
async def test_group_and_unbound_private_keep_streaming(world, session):
    delivered, history = await drive_host(world[0], HostedEvent("你现在在哪？", session=session), LIE)
    assert delivered == [LIE[:5], LIE[5:]]
    assert history[-1]["content"] == LIE


@pytest.mark.asyncio
async def test_reply_uses_commit_during_generation_and_keeps_supported_claim(world):
    plugin, character = world

    async def commit():
        await commit_movement(plugin, character)

    delivered, history = await drive_host(plugin, HostedEvent("你到哪里了？"), "我现在还在今州城·城区主中枢。",
                                         during_generation=commit)
    assert delivered == [ARRIVED]
    assert history[-1]["content"] == ARRIVED
    supported = "我已经到今州城·东北水岸平台了。看见警戒线。"
    delivered, history = await drive_host(plugin, HostedEvent("有动静吗？"), supported)
    assert delivered == [supported]
    assert history[-1]["content"] == supported


@pytest.mark.asyncio
async def test_same_character_in_another_bound_private_chat_does_not_reveal_intent(world):
    plugin, character = world
    current = await plugin.db.get_character(character.id)
    await plugin.db.save_channel_bindings(character.id, [
        *current.channel_bindings, ChannelBinding(bound_session_umo=OTHER_PRIVATE),
    ])
    for prompt, raw in (("你现在在哪里？", LIE), ("今州城·东北水岸平台那边有什么动静？", "看见警戒线。")):
        event = HostedEvent(prompt, session=OTHER_PRIVATE)
        delivered, history = await drive_host(plugin, event, raw)
        assert delivered == ["我现在在【今州城·城区主中枢】。目前没有待结算的行程。"]
        assert history[-1]["content"] == delivered[0]
    assert await plugin.db.get_pending_npc_movement(character.id, PRIVATE) is not None


@pytest.mark.asyncio
async def test_inflight_response_does_not_take_reassigned_binding(world):
    plugin, old = world
    new = await plugin.db.get_character("sanhua")

    async def rebind():
        await plugin.db.save_channel_bindings(old.id, [])
        await plugin.db.save_channel_bindings(new.id, [ChannelBinding(bound_session_umo=PRIVATE)])

    delivered, history = await drive_host(plugin, HostedEvent("你现在在哪？"), LIE, during_generation=rebind)
    assert delivered == [LIE]
    assert history[-1]["content"] == LIE


@pytest.mark.asyncio
async def test_third_party_hook_uses_buffered_final_response(world):
    plugin, _ = world
    event = HostedEvent("出发了没有？")
    req = SimpleNamespace(prompt=event.message_str, system_prompt="")
    await plugin.on_llm_request(event, req)
    assert event.get_extra("enable_streaming") is False
    response = SimpleNamespace(role="assistant", completion_text=LIE, tools_call_name=[])
    await plugin.ground_buffered_location_reply(event, response)
    assert response.completion_text == STATUS


@pytest.mark.asyncio
@pytest.mark.parametrize("runtime_has_runner", [True, False], ids=["grounded", "cancelled"])
async def test_real_beta2_native_runner_writes_only_grounded_message(world, tmp_path, runtime_has_runner):
    try:
        installed = version("AstrBot")
    except PackageNotFoundError:
        pytest.skip("AstrBot 4.30.0-beta.2 is an optional offline host fixture")
    if installed not in {"4.30.0-beta.2", "4.30.0b2"}:
        pytest.skip(f"Ordering verified against AstrBot 4.30.0-beta.2, found {installed}")

    from astrbot.core.agent.events import MessageCompleted, TextDelta
    from astrbot.core.agent.hooks import BaseAgentRunHooks
    from astrbot.core.agent.run_context import ContextWrapper
    from astrbot.core.agent.runners.tool_loop_agent_runner import ToolLoopAgentRunner
    from astrbot.core.astr_agent_runtime.history import save_agent_history
    from astrbot.core.conversation_mgr import ConversationManager
    from astrbot.core.db.sqlite import SQLiteDatabase
    from astrbot.core.message.message_event_result import MessageChain
    from astrbot.core.provider.entities import LLMResponse, ProviderRequest

    plugin, _ = world
    database = SQLiteDatabase((tmp_path / "host.sqlite").as_posix())
    await database.initialize()
    manager = ConversationManager(database)
    try:
        event = HostedEvent("你现在在哪儿？")
        cid = await manager.new_conversation(PRIVATE)
        conversation = await manager.get_conversation(PRIVATE, cid)
        request = ProviderRequest(prompt=event.message_str, session_id=PRIVATE, conversation=conversation)
        await plugin.prepare_location_reply(event)
        streaming = event.get_extra("enable_streaming")  # Native pipeline re-reads this before OnLLMRequest.
        await plugin.on_llm_request(event, request)
        writer = await manager.create_event_writer(cid, unified_msg_origin=PRIVATE, link_display=False)
        await writer.start_turn({"kind": "fixture", "umo": PRIVATE})
        runner = ToolLoopAgentRunner()
        provider = LyingProvider(lambda text, **opts: LLMResponse(
            role="assistant", result_chain=MessageChain().message(text), **opts,
        ), LIE)
        history_at_response_hook = []

        class Hooks(BaseAgentRunHooks):
            async def on_agent_begin(self, run_context):
                await plugin.prepare_native_location_reply(event, run_context)

            async def on_llm_response(self, _run_context, response):
                saved = await manager.get_conversation(PRIVATE, cid)
                history_at_response_hook.extend(json.loads(saved.history))
                await plugin.ground_buffered_location_reply(event, response)

        context = native_context(event, runner, cid)
        if not runtime_has_runner:
            context._runtime._sessions.clear()
        await runner.reset(provider=provider, request=request, streaming=streaming,
                           run_context=ContextWrapper(context=context), tool_executor=None,
                           agent_hooks=Hooks(), conversation_event_sink=writer.consume)
        if not runtime_has_runner:
            with pytest.raises(asyncio.CancelledError):
                async for _ in runner.step_until_done(3):
                    pytest.fail("The runner emitted output without the grounding adapter")
            event.stop_event.assert_called_once()
            assert not provider.calls and not history_at_response_hook
            await writer.finish_turn("cancelled")
            journal = await database.conversation_store.events(cid, event_type="message.appended")
            assert all(record.payload["message"]["role"] != "assistant" for record in journal)
            return

        outputs = [event for event in [part async for part in runner.step_until_done(3)]
                   if isinstance(event, (MessageCompleted, TextDelta))]
        assert provider.calls == ["complete"]
        assert len(outputs) == 1 and isinstance(outputs[0], MessageCompleted)
        assert [part.text for part in outputs[0].content] == [STATUS]
        final = runner.get_final_llm_resp()
        assert final.result_chain.get_plain_text() == STATUS

        async def unused_legacy_commit(*_args):
            pytest.fail("The event writer owns this host conversation")

        assert await save_agent_history(req=request, llm_response=final, all_messages=runner.run_context.messages,
                                        runner_stats=runner.stats, commit=unused_legacy_commit, writer=writer)
        await writer.finish_turn("completed")
        saved = await manager.get_conversation(PRIVATE, cid)
        assert history_at_response_hook == json.loads(saved.history)
        assert [item["role"] for item in history_at_response_hook] == ["user", "assistant"]
        assert history_at_response_hook[-1]["content"] == [{"type": "text", "text": STATUS}]
        journal = await database.conversation_store.events(cid, event_type="message.appended")
        assert [record.payload["message"] for record in journal
                if record.payload["message"]["role"] == "assistant"] == [history_at_response_hook[-1]]
    finally:
        await database.engine.dispose()
