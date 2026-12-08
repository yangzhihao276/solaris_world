"""Issue #42: offline private chat -> persisted intent -> ordinary world tick."""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio

from kernel.clock import WorldClock
from kernel.contracts import ChatIdleSummaryPayload, EventNames
from kernel.database import DatabaseError, WorldDatabase
from kernel.event_bus import EventBus
from kernel.models import ChannelBinding, CharacterProfile, LocationNode, RegionPack, VisualProfile
from kernel.registry import Registry
from main import SolarisWorldPlugin
from modules.mod_chat_bridge import ChatBridgeModule, _ExtractedNpcMovement, _feedback_npc_movement
from modules.mod_director import DirectorError, DirectorModule


pytestmark = pytest.mark.asyncio
ROLE = "role"
SESSION = "fixture:FriendMessage:private"
INVITE = "莉音，愿意和我一起去松风峡吗？"
ACCEPT = "好，我会去松风峡。我现在还在信标，还没出发。"
COLAB_ORIGIN = "1255665588491788288"
COLAB_DESTINATION = "1253813533603057664"
COLAB_DESTINATION_NAME = "今州城·东北水岸平台"
COLAB_INVITE = (
    "莉音，既然你已经观测完中枢这边的信号了，接下来方不方便动身去「今州城·东北水岸平台」那边看看？"
    "如果你愿意去的话就说一声，不用勉强。"
)
COLAB_ACCEPT = "愿意。这件事我本来也正想做……我能确定的是：我会去，并且会把到那边能测到的东西记下来。"
COLAB_T9_INVITE = "收到！我就在今州城·东北水岸平台靠里侧的长椅边等你，大概待到十一点。那你现在就动身来今州城·东北水岸平台吧！"
COLAB_T9_ACCEPT = (
    "收到。靠里侧的长椅，待到十一点。我这就去。路上我会带着终端，到了先看一样东西："
    "从东北平台望过去，信标的角度和中枢这侧差得够远，如果那两次闪动还是同一个间隔，"
    "我就能把‘设备自身的延迟’这一项划掉。……我保证会去……"
)
COLAB_T4_INVITE = (
    "我愿意等，目标就是信标读数，我在今州城·东北水岸平台的灯柱旁等你。"
    "你现在就动身来今州城·东北水岸平台吧。"
)
COLAB_T4_ACCEPT = (
    "收到。目标清楚了：信标读数。灯柱旁——记下了。"
    "……到了灯柱旁我会发一条，写清到达的时刻和当下读数。……我这就走。"
)
COLAB_WEST_BRIDGE = "1253812273782231040"
COLAB_WEST_BRIDGE_NAME = "今州城·西侧城外桥头"
COLAB_WEST_BRIDGE_INVITE = "那太好了，请你现在就动身去往今州城·西侧城外桥头吧。"
COLAB_WEST_BRIDGE_ACCEPT = "好。我这边收拾终端，随后动身往西去。"
TIMESTAMP = datetime(2026, 12, 4, tzinfo=timezone.utc)
MOVE = {"character_id": ROLE, "from_location_id": "beacon", "to_location_id": "hollow"}


class OfflineRouter:
    def __init__(self):
        self.feedback = {"kind": "accept", "pair_index": 0, "destination": "松风峡"}
        self.phase = {}
        self.frames = []
        self.idle_calls = 0
        self.execute = None
        self.include_move = True

    async def call_json(self, purpose, prompt, schema, *, phase=None, **_options):
        context = json.loads(prompt)
        if phase is None:
            assert purpose == "actor" and isinstance(context, list)
            self.idle_calls += 1
            data = {"npc_movement": self.feedback}
        elif phase == "frame":
            self.frames.append(context)
            moves = context.get("pending_npc_moves", []) if self.include_move else []
            location = moves[0]["to_location_id"] if moves else "beacon"
            data = {
                "region_id": "east" if location == "shore" else "west", "location_id": location,
                "theme": f"情节 {len(self.frames)}", "scene_mode": "in_person" if moves else "remote",
                "participants": [ROLE], "planned_moves": moves[:1],
            }
        elif phase == "play":
            data = {"dialogue": "先留意周围的变化。"}
        else:
            data = {"title": "值守安排", "summary": "角色讨论值守。", "category": "daily",
                    "execute_move_character_ids": self.execute}
        data.update(self.phase.get(phase, {}))
        return SimpleNamespace(value=schema.model_validate(data, strict=True),
                               trace={"latency_ms": 0, "attempts": []})


@pytest_asyncio.fixture
async def world(tmp_path):
    bus, registry, router = EventBus(), Registry(), OfflineRouter()
    clock = WorldClock(lambda: TIMESTAMP)
    db = WorldDatabase(tmp_path, bus, now=lambda: TIMESTAMP)
    logger = Mock()
    chat = ChatBridgeModule(db, bus, registry, router, clock=clock, logger=logger)
    director = DirectorModule(db, bus, router, registry=registry, clock=clock)
    try:
        await db.initialize()
        for region in ("west", "east"):
            await db.save_region(RegionPack(id=region, name=region))
        await db.save_locations([
            LocationNode(id=key, name=name, region_id=region, node_type=kind, neighbors=neighbors, atmosphere="静谧")
            for key, name, region, kind, neighbors in (
                ("beacon", "信标", "west", "beacon", ["hollow", "shore"]),
                ("hollow", "松风峡", "west", "wild", ["beacon"]),
                ("island", "孤岛", "west", "wild", []),
                ("shore", "码头", "east", "hub", ["beacon"]),
            )
        ])
        await db.update_world_state({"player_location_id": "beacon", "debug_mode": True})
        await db.save_character(CharacterProfile(
            id=ROLE, name="莉音", personality="谨慎", current_location_id="beacon", current_activity="值守",
            visual=VisualProfile(danbooru_name_hint=ROLE),
            channel_bindings=[ChannelBinding(bound_session_umo=SESSION)],
        ))
        await chat.setup()
        yield SimpleNamespace(db=db, director=director, router=router, bus=bus, data_dir=tmp_path, logger=logger)
    finally:
        await chat.teardown()
        await director.teardown()
        await db.close()


def pair(user=INVITE, actor=ACCEPT, message_id="reply-1"):
    return [{"role": "user", "content": user}, {"role": "assistant", "content": actor, "message_id": message_id}]


async def idle(world, messages, session=SESSION):
    await world.bus.publish(EventNames.CHAT_IDLE_SUMMARY, ChatIdleSummaryPayload(
        character_id=ROLE, session_umo=session, messages=messages, trace_id="fixture-intent",
    ))


async def test_private_acceptance_is_only_completed_by_the_formal_movement_transaction(world):
    moved = AsyncMock()
    world.bus.on(EventNames.CHARACTER_MOVED, moved)
    history = pair()
    await idle(world, history)
    await idle(world, history)
    assert world.router.idle_calls == 1
    await idle(world, history + history)  # same host reply ID, appended again
    pending, = await world.db.query_pending_npc_movements()
    assert pending.model_dump() == {"character_id": ROLE, "destination_location_id": "hollow"}
    role = await world.db.get_character(ROLE)
    assert (role.current_location_id, role.current_activity) == ("beacon", "值守")
    assert not (await world.db.read_console_state())["pending_todos"]
    assert not await world.db.query_recent_events()
    moved.assert_not_called()

    preview = await world.director.run_tick(dry_run=True)
    assert preview.dry_run and preview.event.planned_moves == [MOVE]
    assert world.router.frames[-1]["pending_npc_moves"] == [MOVE]
    assert ACCEPT not in json.dumps(world.router.frames[-1], ensure_ascii=False)
    assert await world.db.query_pending_npc_movements() == [pending]
    assert not await world.db.query_recent_events()

    world.router.include_move = False
    ignored = await world.director.run_tick()
    assert ignored.event.scene_mode == "remote" and ignored.event.planned_moves == []
    world.router.include_move = True
    world.router.execute = []
    omitted = await world.director.run_tick()
    assert omitted.event.planned_moves == []
    assert await world.db.query_pending_npc_movements() == [pending]
    moved.assert_not_called()

    await world.db._run(lambda db: db.execute(
        "CREATE TEMP TRIGGER fail_move BEFORE UPDATE OF data_json ON world_state "
        "BEGIN SELECT RAISE(ABORT, 'fixture tick write failed'); END"
    ))
    world.router.execute = [ROLE]
    with pytest.raises(DirectorError) as error:
        await world.director.run_tick()
    assert error.value.status_code == 500
    assert (await world.db.get_character(ROLE)).current_location_id == "beacon"
    assert await world.db.query_pending_npc_movements() == [pending]
    assert len(await world.db.query_recent_events()) == 2
    moved.assert_not_called()
    await world.db._run(lambda db: db.execute("DROP TRIGGER fail_move"))

    committed = await world.director.run_tick()
    assert committed.event.planned_moves == [MOVE]
    row = await world.db._run(lambda db: tuple(db.execute(
        "SELECT status, committed_event_id FROM npc_movement_intents WHERE character_id=?", (ROLE,),
    ).fetchone()))
    assert row == ("completed", committed.event.id)
    assert (await world.db.get_character(ROLE)).current_location_id == "hollow"
    moved.assert_awaited_once()

    await idle(world, history + history + history)
    world.router.execute = None
    later = await world.director.run_tick()
    assert "pending_npc_moves" not in world.router.frames[-1]
    assert later.event.planned_moves == []
    assert not await world.db.query_pending_npc_movements()
    moved.assert_awaited_once()


@pytest.mark.parametrize("version", ["V1.0", "V2.0"])
@pytest.mark.parametrize("use_kuro_id", [False, True], ids=["display-name", "kuro-id"])
@pytest.mark.parametrize(("target_name", "target_id", "player", "reply", "accepted"), [
    pytest.param(
        COLAB_DESTINATION_NAME, COLAB_DESTINATION, COLAB_T4_INVITE, COLAB_T4_ACCEPT, True, id="t4-arrival-readout-and-departure",
    ),
    pytest.param(
        COLAB_DESTINATION_NAME, COLAB_DESTINATION,
        "你现在就动身去今州城·东北水岸平台吧。", "我这就走，到了之后再把抵达时间发给你。", True,
        id="immediate-departure-and-arrival-follow-up",
    ),
    pytest.param(
        COLAB_DESTINATION_NAME, COLAB_DESTINATION,
        "你现在就动身去今州城·东北水岸平台吧。", "我这就出发，等我到达那边再看读数。", True,
        id="immediate-departure-and-await-arrival",
    ),
    pytest.param(
        COLAB_DESTINATION_NAME, COLAB_DESTINATION,
        "你现在就动身去今州城·东北水岸平台吧。", "我已经到达今州城·东北水岸平台了。", False,
        id="already-arrived-at-destination",
    ),
    pytest.param(
        COLAB_DESTINATION_NAME, COLAB_DESTINATION,
        "你现在就动身去今州城·东北水岸平台吧。", "我刚到灯柱旁，正在等你。", False,
        id="already-at-landmark",
    ),
    pytest.param(
        COLAB_DESTINATION_NAME, COLAB_DESTINATION,
        "你现在就动身去今州城·东北水岸平台吧。", "我已经在半路上了。", False,
        id="already-in-transit",
    ),
    pytest.param(
        COLAB_DESTINATION_NAME, COLAB_DESTINATION, COLAB_INVITE, COLAB_ACCEPT, True, id="original",
    ),
    pytest.param(COLAB_DESTINATION_NAME, COLAB_DESTINATION, COLAB_T9_INVITE, COLAB_T9_ACCEPT, True, id="t9"),
    pytest.param(
        COLAB_DESTINATION_NAME, COLAB_DESTINATION,
        COLAB_T9_INVITE + "如果那边的终端还亮着，顺便帮我看一眼。", COLAB_T9_ACCEPT, True, id="t9-player-follow-up",
    ),
    pytest.param(
        COLAB_WEST_BRIDGE_NAME, COLAB_WEST_BRIDGE,
        "请你现在动身去往今州城·西侧城外桥头看看，如果愿意去的话就说一声。",
        COLAB_WEST_BRIDGE_ACCEPT, True, id="west-bridge-with-courtesy",
    ),
    pytest.param(
        COLAB_WEST_BRIDGE_NAME, COLAB_WEST_BRIDGE, COLAB_WEST_BRIDGE_INVITE, COLAB_WEST_BRIDGE_ACCEPT, True,
        id="west-bridge-direct",
    ),
    pytest.param(
        COLAB_WEST_BRIDGE_NAME, COLAB_WEST_BRIDGE, "请你明天如果方便的话去往今州城·西侧城外桥头",
        COLAB_WEST_BRIDGE_ACCEPT, False, id="west-bridge-conditional-delay",
    ),
])
async def test_colab_invitation_validation(
    tmp_path, monkeypatch, version, use_kuro_id, target_name, target_id, player, reply, accepted,
):
    plugin = SolarisWorldPlugin(data_root=tmp_path, config={"auto_start_heartbeat": False, "map_version": version})
    router = OfflineRouter()
    router.feedback["destination"] = target_id if use_kuro_id else target_name
    try:
        await plugin.initialize()
        monkeypatch.setattr(plugin.llm_router, "call_json", router.call_json)
        rio = await plugin.db.get_character("rio")
        assert rio.current_location_id == COLAB_ORIGIN
        await plugin.db.save_channel_bindings(rio.id, [ChannelBinding(bound_session_umo=SESSION)])

        await plugin.bus.publish(EventNames.CHAT_IDLE_SUMMARY, ChatIdleSummaryPayload(
            character_id=rio.id, session_umo=SESSION,
            messages=pair(player, reply), trace_id="colab-intent",
        ))

        assert router.idle_calls == 1
        pending = await plugin.db.query_pending_npc_movements()
        assert [(item.character_id, item.destination_location_id) for item in pending] == (
            [(rio.id, target_id)] if accepted else []
        )
        assert (await plugin.db.get_character(rio.id)).current_location_id == COLAB_ORIGIN
        assert (await plugin.db.read_console_state())["pending_todos"] == []
    finally:
        await plugin.terminate()


@pytest.mark.parametrize(("player", "reply"), [
    ("莉音，方不方便去「松风峡」看看？如果你愿意的话。", "愿意。"),
    ("莉音，方便动身去松风峡吗？", "愿意。"),
    ("莉音，动身去松风峡看看？", "愿意。"),
    ("莉音，能不能动身去松风峡？", "我能确定的是：我会去，并且会顺便记录数据。"),
    (INVITE, "我保证会去。如果终端还是亮着，我就记一下读数。"),
    (INVITE, "我这就去。到了以后如果终端还亮着，我就记录读数。"),
    ("请你去松风峡看看，如果你方便的话回复我。", "收到。"),
    ("麻烦你去松风峡，方便的话，回复我，不用勉强。", "明白。"),
    ("麻烦你来松风峡找我；要是不方便也没关系。", "嗯。"),
    ("请你来松风峡吧，你愿意的话就回我，行吗？", "没关系我这就去。"),
    ("松风峡，麻烦你过去一趟。", "马上动身。"),
    ("顺路去松风峡看看，行吗？", "随后过去。"),
    ("能不能前往松风峡？不用勉强。", "收拾一下马上过去。"),
    ("方不方便去松风峡？", "整理完东西随后就去。"),
    (INVITE, "好，收拾一下，随后过去。"),
    (INVITE, "整理完终端就动身。"),
    (INVITE, "我收拾一下这就出发。"),
    (INVITE, "好，我收拾一下，待会儿就过去。"),
    (INVITE, "我会去松风峡，顺便看看信号。"),
    (INVITE, "收到。我这就出发，路上顺便看看附近的信号。"),
    (INVITE, "我这就去，到了以后再记录读数。"),
])
async def test_colloquial_invitation_and_direct_commitment(world, player, reply):
    await idle(world, pair(player, reply))
    pending, = await world.db.query_pending_npc_movements()
    assert pending.destination_location_id == "hollow"


@pytest.mark.parametrize(("player", "reply", "destination", "index"), [
    (INVITE, "听起来不错，不过我还没决定。", "松风峡", 0),
    (INVITE, "好，我知道了。", "松风峡", 0),
    (INVITE, "好。我知道了。", "松风峡", 0),
    (INVITE, "好。我不能陪你去松风峡。", "松风峡", 0),
    (INVITE, "小明说：\n我会去松风峡。", "松风峡", 0),
    ("小明说：\n陪我去松风峡好吗？", "好。", "松风峡", 0),
    ("我和队友一起去松风峡。", "好。", "松风峡", 0),
    (INVITE, "好。你先去松风峡。", "松风峡", 0),
    (INVITE, "好，如果有空我就去松风峡。", "松风峡", 0),
    (INVITE, "如果今晚不巡逻我就去。", "松风峡", 0),
    (INVITE, "看情况吧，如果方便我就去。", "松风峡", 0),
    (INVITE, "我这就去，不过如果半路下雨我就不去了。", "松风峡", 0),
    (INVITE, "我会去。但如果临时有任务就改天。", "松风峡", 0),
    (INVITE, "如果那边的信号恢复正常，我再过去看看。", "松风峡", 0),
    (INVITE, "如果今晚不巡逻，我就到松风峡。", "松风峡", 0),
    (INVITE, "我这就去。若是下雨我就只能改天。", "松风峡", 0),
    (INVITE, "收到，等十一点忙完手头的事我再过去。", "松风峡", 0),
    (INVITE, "我这就去。要是雨停了我再过去。", "松风峡", 0),
    (INVITE, "我这就去。看看情况。", "松风峡", 0),
    (INVITE, "我这就去。也许会去。", "松风峡", 0),
    (INVITE, "我这就去。不一定。", "松风峡", 0),
    (INVITE, "我这就去。走不开。", "松风峡", 0),
    (INVITE, "我这就去。我正在半路上。", "松风峡", 0),
    (INVITE, "我会去，等有空再说。", "松风峡", 0),
    (INVITE, "我会去，但先去另一个地方。", "松风峡", 0),
    (INVITE, "我会去松风峡，但先去另一个地方。", "松风峡", 0),
    (INVITE, "我会去松风峡，然后去「码头」。", "松风峡", 0),
    (INVITE, "日志上写着：我会去松风峡。", "松风峡", 0),
    ("方不方便动身去松风峡，然后去另一个地方？", "愿意。", "hollow", 0),
    (INVITE, "我会去，改天再去。", "松风峡", 0),
    (INVITE, "我会去。我已经到了。", "松风峡", 0),
    (INVITE, "我会去。我正在前往松风峡。", "松风峡", 0),
    ("如果今晚不巡逻，方不方便动身去「松风峡」？", "愿意。", "hollow", 0),
    ("方不方便动身去「松风峡」？如果今晚不巡逻的话。", "愿意。", "hollow", 0),
    ("那你现在就动身去松风峡吧！如果明天不下雨你再去。", "愿意。", "hollow", 0),
    ("那你现在就动身去松风峡吧！要是有空的话改天再去吧。", "愿意。", "hollow", 0),
    ("小明问：方不方便动身去「松风峡」？", "愿意。", "hollow", 0),
    ("方不方便动身去「松风峡」、再去「码头」看看？", "愿意。", "hollow", 0),
    (INVITE, "好，我明天去松风峡。", "松风峡", 0),
    (INVITE, "好，我稍后去松风峡。", "松风峡", 0),
    (INVITE, "好。18:30 再去松风峡。", "松风峡", 0),
    (INVITE, "好，我出发了。", "松风峡", 0),
    (INVITE, "好，到坡口了。", "松风峡", 0),
    (INVITE, "对方说：‘我会去松风峡’。", "松风峡", 0),
    (INVITE, "小明说，我会去松风峡。", "松风峡", 0),
    (INVITE, "She said:\nI'll go to 松风峡.", "松风峡", 0),
    (INVITE, "好，我会去松风峡。只是开玩笑。", "松风峡", 0),
    (INVITE, "好，我会去北门秘密据点。", "松风峡", 0),
    (INVITE, "好，我会去「北门秘密据点」。", "松风峡", 0),
    (INVITE, "好，我会去码头。", "松风峡", 0),
    (INVITE, "好，我会去「码头」。", "松风峡", 0),
    (INVITE, "好，我不答应这次邀请。", "松风峡", 0),
    ("我们去松风峡附近的秘密据点吧。", "好。", "松风峡", 0),
    ("你愿意去松风峡或者码头吗？", "好。", "松风峡", 0),
    ("角色扮演例句：‘我们一起去松风峡吧’。", "好。", "松风峡", 0),
    ("我们一起去北门秘密据点吧。", "好。", "北门秘密据点", 0),
    ("如果明天不下雨，你就去松风峡。", "收到。", "松风峡", 0),
    ("要是有空，过几天再去松风峡。", "明白。", "松风峡", 0),
    ("如果你方便的话，麻烦你去松风峡。", "好。", "松风峡", 0),
    ("如果你方便的话。麻烦你去松风峡。", "好。", "松风峡", 0),
    ("请你去松风峡，如果方便的话就改天再去。", "好。", "松风峡", 0),
    ("顺路去松风峡，再去码头。", "好。", "松风峡", 0),
    ("去松风峡看看，顺路去另一个地方。", "好。", "松风峡", 0),
    (INVITE, "好，我随后再看情况吧。", "松风峡", 0),
    (INVITE, "我这就去。随后再看情况。", "松风峡", 0),
    (INVITE, "我这就去。整理完手头工作再去。", "松风峡", 0),
    (INVITE, "晚点再说，忙完今天再去。", "松风峡", 0),
    (INVITE, "好，等忙完手头工作再过去。", "松风峡", 0),
    (INVITE, "我这就去。之后再看。", "松风峡", 0),
    (INVITE, "我这就去。以后再说。", "松风峡", 0),
    (INVITE, "好，我待会儿再去。", "松风峡", 0),
    (INVITE, "收到，随后就去码头。", "松风峡", 0),
    (INVITE, "收到，整理完东西随后就去北门秘密据点。", "松风峡", 0),
    (INVITE, "我这就去。不过我随后去码头。", "松风峡", 0),
    (INVITE, "我这就去。可我现在改去码头了。", "松风峡", 0),
    (INVITE, "收到，随后动身往西去。我已经在路上。", "松风峡", 0),
    (INVITE, "收到，随后动身往西去。我现在在去码头的路上。", "松风峡", 0),
    (INVITE, "好，随后动身往西去。但我不去了。", "松风峡", 0),
    (INVITE, "小明说：收到，随后动身往西去。", "松风峡", 0),
    (INVITE, ACCEPT, "松风峡", 99),
])
async def test_rejects_ungrounded_model_suggestions(world, player, reply, destination, index):
    world.router.feedback.update(destination=destination, pair_index=index)
    await idle(world, pair(player, reply))
    assert world.router.idle_calls == 1
    assert not await world.db.query_pending_npc_movements()
    assert (await world.db.get_character(ROLE)).current_location_id == "beacon"


async def test_completed_or_in_transit_replies_are_rejected_as_already_claimed(world):
    nodes = (await world.db.read_console_state())["locations"]
    nodes.append(LocationNode(
        id=COLAB_DESTINATION, name=COLAB_DESTINATION_NAME, region_id="east",
        node_type="hub", atmosphere="静谧",
    ))
    for index, reply in enumerate((
        "我已经到达今州城·东北水岸平台了。",
        "我刚到灯柱旁，正在等你。",
        "我已经在半路上了。",
    )):
        player = "你现在就动身去今州城·东北水岸平台吧。"
        payload = ChatIdleSummaryPayload(
            character_id=ROLE, session_umo=SESSION,
            messages=[
                {"role": "user", "content": player},
                {"role": "assistant", "content": reply, "message_id": f"already-claimed-{index}"},
            ],
            trace_id="already-claimed",
        )
        candidate = _ExtractedNpcMovement(kind="accept", pair_index=0, destination=COLAB_DESTINATION_NAME)
        feedback, reason = _feedback_npc_movement(
            candidate, [(player, reply)], [1], payload, nodes, None,
        )
        assert feedback is None
        assert reason == "movement_already_claimed"


async def test_filtered_candidate_logs_reason_without_conversation(world):
    await idle(world, pair(actor="如果今晚不巡逻我就去。"))

    world.logger.log.assert_called_once_with(
        "DEBUG", "mod_chat_bridge", "npc_movement.filtered", "移动意图候选未通过本地校验",
        detail={"character_id": ROLE, "kind": "accept", "reason": "conditional_or_deferred_reply"},
    )


async def test_cancelled_and_unreachable_intents_do_not_move_role(world):
    history = pair("陪我去孤岛好吗？", "好，我会去孤岛。")
    world.router.feedback.update(destination="孤岛")
    await idle(world, history)
    assert (await world.db.query_pending_npc_movements())[0].destination_location_id == "island"
    result = await world.director.run_tick()
    assert "pending_npc_moves" not in world.router.frames[-1] and result.event.planned_moves == []
    assert await world.db.query_pending_npc_movements()

    world.router.feedback.update(kind="withdraw")
    history += pair("你还要去孤岛吗？", "抱歉，我不去了。", "reply-2")
    await idle(world, history)
    assert not await world.db.query_pending_npc_movements()
    assert (await world.db.get_character(ROLE)).current_location_id == "beacon"

    world.router.feedback.update(kind="accept", destination="码头")
    await idle(world, history + pair("我们一起去「码头」吧。", "好，我会去码头。", "reply-3"))
    result = await world.director.run_tick()
    assert result.event.planned_moves == [MOVE | {"to_location_id": "shore", "via_beacon_id": "beacon"}]
    assert (await world.db.get_world_state()).player_location_id == "beacon"
    assert not await world.db.query_pending_npc_movements()


async def test_withdrawal_only_applies_to_the_trip_that_was_cancelled(world):
    history = pair()
    await idle(world, history)
    world.router.feedback["kind"] = "withdraw"
    history += pair("你还要去松风峡吗？", "我不去其他据点，松风峡见。", "reply-2")
    await idle(world, history)
    assert (await world.db.query_pending_npc_movements())[0].destination_location_id == "hollow"

    history += pair("取消这次去松风峡的行程。", "知道了。", "reply-3")
    await idle(world, history)
    assert not await world.db.query_pending_npc_movements()


@pytest.mark.parametrize("reply", ["好。", "好，我愿意陪你去松风峡。"])
async def test_actor_can_accept_by_name_or_direct_response(world, reply):
    await idle(world, pair(actor=reply))
    pending, = await world.db.query_pending_npc_movements()
    assert pending.destination_location_id == "hollow"


@pytest.mark.parametrize(("kind", "index"), [("accept", 0), ("withdraw", 1)])
async def test_later_confirmation_supersedes_an_earlier_cancellation(world, kind, index):
    history = pair()
    history += pair("取消这次去松风峡的行程。", "知道了。", "reply-2")
    history += pair(INVITE, ACCEPT, "reply-3")
    world.router.feedback.update(kind=kind, pair_index=index)

    await idle(world, history)

    pending, = await world.db.query_pending_npc_movements()
    assert pending.destination_location_id == "hollow"


@pytest.mark.parametrize("cancel_later_trip", [False, True])
async def test_later_acceptance_replaces_an_earlier_destination(world, cancel_later_trip):
    history = pair() + pair("我们一起去码头吧。", "好，我会去码头。", "reply-2")
    if cancel_later_trip:
        history += pair("取消这次去码头的行程。", "知道了。", "reply-3")

    await idle(world, history)

    pending = await world.db.query_pending_npc_movements()
    assert [item.destination_location_id for item in pending] == ([] if cancel_later_trip else ["shore"])


async def test_disabling_source_binding_withdraws_pending_movement(world):
    await idle(world, pair())
    assert await world.db.query_pending_npc_movements()

    await world.db.save_channel_bindings(ROLE, [ChannelBinding(bound_session_umo=SESSION, enabled=False)])
    await world.db.save_channel_bindings(ROLE, [ChannelBinding(bound_session_umo=SESSION)])

    assert not await world.db.query_pending_npc_movements()
    result = await world.director.run_tick()
    assert result.event.planned_moves == []


async def test_location_named_inside_the_destination_is_not_a_second_destination(world):
    await world.db.save_locations([
        LocationNode(id="short-name", name="松风", region_id="west", node_type="wild", atmosphere="静谧"),
    ])

    await idle(world, pair())

    pending, = await world.db.query_pending_npc_movements()
    assert pending.destination_location_id == "hollow"


async def test_other_private_binding_cannot_cancel_the_source_sessions_intent(world):
    other = "fixture:PrivateMessage:other"
    await world.db.save_channel_bindings(ROLE, [
        ChannelBinding(bound_session_umo=SESSION), ChannelBinding(bound_session_umo=other),
    ])
    history = pair()
    await idle(world, history)
    world.router.feedback.update(kind="withdraw")
    cancellation = pair("取消这次去松风峡的行程。", "知道了。", "reply-2")

    await idle(world, cancellation, other)
    assert (await world.db.query_pending_npc_movements())[0].destination_location_id == "hollow"

    await idle(world, history + cancellation)
    assert not await world.db.query_pending_npc_movements()


async def test_bound_group_chat_cannot_create_npc_intent(world):
    group = "fixture:GroupMessage:public"
    await world.db.save_channel_bindings(ROLE, [ChannelBinding(bound_session_umo=group)])
    world.router.phase[None] = {"mood": "安静"}  # Existing idle feedback is unaffected.
    await idle(world, pair(), group)
    assert world.router.idle_calls == 1
    assert (await world.db.get_character(ROLE)).mood == "安静"
    assert not await world.db.query_pending_npc_movements()


@pytest.mark.parametrize("reply", ["我不去了。", "我去不了松风峡。", "我不答应。"])
async def test_pending_trip_is_cancelled_even_if_extractor_omits_the_decision(world, reply):
    history = pair()
    await idle(world, history)
    world.router.feedback = None

    await idle(world, history + pair("你还要去松风峡吗？", reply, "reply-2"))

    assert not await world.db.query_pending_npc_movements()
    assert (await world.director.run_tick()).event.planned_moves == []


@pytest.mark.parametrize("kind", ["accept", "withdraw"])
async def test_accepting_then_cancelling_replacement_does_not_restore_old_trip(world, kind):
    history = pair()
    await idle(world, history)
    history += pair("我们一起去码头吧。", "好，我会去码头。", "reply-2")
    history += pair("取消这次去码头的行程。", "知道了。", "reply-3")
    world.router.feedback.update(kind=kind, destination="码头", pair_index=int(kind == "withdraw"))

    await idle(world, history)

    assert not await world.db.query_pending_npc_movements()
    assert (await world.director.run_tick()).event.planned_moves == []


async def test_idle_waits_for_tick_and_watermark_failure_rolls_back_intent(world):
    await world.db._run(lambda db: db.execute(
        "CREATE TEMP TRIGGER fail_watermark BEFORE INSERT ON module_kv "
        "BEGIN SELECT RAISE(ABORT, 'fixture watermark write failed'); END"
    ))
    async with world.db.scheduling():
        processing = asyncio.create_task(idle(world, pair()))
        async with asyncio.timeout(5):
            while not world.db._schedule_waiters:
                await asyncio.sleep(0)
        assert not processing.done()
        assert world.router.idle_calls == 0
        with pytest.raises(DatabaseError, match="世界正在推演中"):
            await world.director.run_tick()
    await processing
    assert not await world.db.query_pending_npc_movements()
    key = f"idle_watermark:{ROLE}:{SESSION}"
    assert await world.db.get_module_value("mod_chat_bridge", key) is None
    await world.db._run(lambda db: db.execute("DROP TRIGGER fail_watermark"))

    await idle(world, pair())

    assert world.router.idle_calls == 2
    assert await world.db.query_pending_npc_movements()
    assert (await world.db.get_module_value("mod_chat_bridge", key))["last_message_count"] == 2


@pytest.mark.parametrize("change", ["unbind", "move_origin"])
async def test_concurrent_change_rejects_stale_scene_atomically(world, change, monkeypatch):
    await idle(world, pair())
    moved = AsyncMock()
    world.bus.on(EventNames.CHARACTER_MOVED, moved)
    other = WorldDatabase(world.data_dir)
    await other.initialize()
    review = world.director._review_settlement

    async def review_then_change(*args):
        moves = await review(*args)
        if change == "unbind":
            await other.save_channel_bindings(ROLE, [])
        else:
            await other.save_character({"id": ROLE, "current_location_id": "shore"})
        return moves

    monkeypatch.setattr(world.director, "_review_settlement", review_then_change)
    try:
        with pytest.raises(DirectorError) as error:
            await world.director.run_tick()
    finally:
        await other.close()
    assert error.value.status_code == 409
    if change == "unbind":
        assert error.value.code == "NPC_MOVEMENT_INTENT_CHANGED"
        assert (await world.db.get_character(ROLE)).current_location_id == "beacon"
        assert not await world.db.query_pending_npc_movements()
    else:
        assert error.value.code == "CHARACTER_LOCATION_CHANGED"
        assert (await world.db.get_character(ROLE)).current_location_id == "shore"
        assert await world.db.query_pending_npc_movements()
    assert not await world.db.query_recent_events()
    assert (await world.db.get_world_state()).tick_count == 0
    moved.assert_not_awaited()


async def test_migration_upgrades_a_populated_v1_database(world, tmp_path):
    migrations = tmp_path / "legacy-migrations"
    migrations.mkdir()
    copyfile(Path(__file__).parents[1] / "kernel/migrations/001_init.sql", migrations / "001_init.sql")
    data_dir = tmp_path / "legacy-data"
    legacy = WorldDatabase(data_dir, migrations_dir=migrations)
    key = f"idle_watermark:{ROLE}:{SESSION}"
    watermark = {"last_message_count": 2, "last_message_hash": "legacy", "last_summarized_at_iso": TIMESTAMP.isoformat()}
    try:
        await legacy.initialize()
        for region in ("west", "east"):
            await legacy.save_region(RegionPack(id=region, name=region))
        await legacy.save_locations((await world.db.read_console_state())["locations"])
        await legacy.update_world_state({"player_location_id": "beacon"})
        role = await legacy.save_character(await world.db.get_character(ROLE))
        await legacy.set_module_value("mod_chat_bridge", key, watermark)
        assert await legacy._run(lambda db: db.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]) == 1
    finally:
        await legacy.close()

    for _ in range(2):
        upgraded = WorldDatabase(data_dir)
        try:
            await upgraded.initialize()
            versions = await upgraded._run(lambda db: [row[0] for row in db.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            )])
            assert versions == [1, 2, 3]
            assert await upgraded.get_character(ROLE) == role
            assert await upgraded.get_module_value("mod_chat_bridge", key) == watermark
            assert not await upgraded.query_pending_npc_movements()
        finally:
            await upgraded.close()


async def test_pending_intent_survives_reopen_but_not_story_rollback(world):
    snapshot = await world.db.create_snapshot("承诺前存档")
    history = pair()
    await idle(world, history)
    second_connection = WorldDatabase(world.data_dir)
    try:
        await second_connection.initialize()
        pending, = await second_connection.query_pending_npc_movements()
        assert pending.destination_location_id == "hollow"
    finally:
        await second_connection.close()

    await world.db.rollback_snapshot(snapshot["id"])
    await idle(world, history)
    assert not await world.db.query_pending_npc_movements()
    assert world.router.idle_calls == 1  # Restoring the story does not reset the chat watermark.
    assert (await world.db.get_character(ROLE)).current_location_id == "beacon"
