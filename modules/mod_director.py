"""世界导演。模型提出剧情，角色知情范围、移动权限和落盘由引擎裁决。"""

import asyncio
import json
from copy import deepcopy
from random import Random
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

if '.' in __package__:
    from ..kernel.clock import WorldClock, advance_weather
    from ..kernel.console_service import ConsoleError, MESSAGES, redact, require
    from ..kernel.contracts import EventNames, PLAYER_ID, RouteSpec
    from ..kernel.database import is_reachable
    from ..kernel.models import ChannelBinding, LocationNode, SecretDiary, WorldEvent, WorldState, UIPanelSpec
    from .base import WorldModule
else:
    from kernel.clock import WorldClock, advance_weather
    from kernel.console_service import ConsoleError, MESSAGES, redact, require
    from kernel.contracts import EventNames, PLAYER_ID, RouteSpec
    from kernel.database import is_reachable
    from kernel.models import ChannelBinding, LocationNode, SecretDiary, WorldEvent, WorldState, UIPanelSpec
    from modules.base import WorldModule


class Output(BaseModel):
    model_config = ConfigDict(extra='forbid')


class SimulationError(ConsoleError):
    """宿主可按 trace_id 关联；演练的诊断只留在当前调用，不记入持久日志。"""

    def __init__(self, trace_id, timed_out):
        super().__init__('INTERNAL_ERROR', 500)
        self.diagnostic = dict(level='ERROR', trace_id=trace_id, message='世界推演超时' if timed_out else '世界推演失败')


class Frame(Output):
    location_id: str
    participants: list[str] = Field(min_length=1, max_length=6)
    scene_mode: Literal['in_person', 'remote']
    title: str
    rounds: int = Field(default=4, ge=4, le=6)


class Turn(Output):
    action: str
    dialogue: str


class Dynamics(Output):
    short_term_goal: str | None = None
    aftermath_hook: str | None = None
    current_activity: str | None = None
    mood: str | None = None
    energy: int | None = Field(None, ge=0, le=100)
    mood_score: int | None = Field(None, ge=0, le=100)
    resonance_stability: int | None = Field(None, ge=0, le=100)
    inner_monologue: str | None = None
    current_outfit: str | None = None


class Delta(Output):
    source_id: str
    target_id: str
    affection_delta: int
    trust_delta: int


class ArcUpdate(Output):
    id: str
    progress: int = Field(ge=0, le=100)
    current_beat: str


class Settlement(Output):
    arc_update: ArcUpdate | None = None
    summary: str
    is_public: bool
    is_milestone: bool
    character_updates: dict[str, Dynamics] = Field(default_factory=dict)
    relation_deltas: list[Delta] = Field(default_factory=list)
    suggest_contact: bool = False
    image_scene_hint: str = ''


def selected(row, fields):
    return {k: row[k] for k in fields.split() if k in row}


def memories(rows, budget=1500):
    result = []
    for row in rows:
        text = str(row.get('summary') or row.get('content') or '')[:min(200, budget)]
        result.append(text)
        budget -= len(text)
        if budget <= 0:
            break
    return result


def prompt_context(context, limit=8000):
    """先保留各层首项，再轮流补充，防止一张长地图或一层记忆挤掉其他来源。"""
    def shorten(value):
        if isinstance(value, dict):
            return {k: shorten(v) for k, v in value.items()}
        if isinstance(value, list):
            return [shorten(v) for v in value]
        return value[:600] if isinstance(value, str) else value

    def encoded(value):
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'))

    lists = {k: iter(v) for k, v in context.items() if isinstance(v, list)}
    result = {}
    for key, value in context.items():
        if isinstance(value, dict):
            # 角色知情范围内部也有列表。为它单独保留空间，避免超长认知词挤掉亲历记忆。
            result[key] = json.loads(prompt_context(value, min(3200, limit)))
        else:
            result[key] = [] if key in lists else shorten(value)
    remaining = limit - len(encoded(result))
    while lists and remaining > 0:
        for key in tuple(lists):
            item = next(lists[key], None)
            if item is None:
                del lists[key]
                continue
            value = shorten(item)
            cost = len(encoded(value)) + 1
            if cost <= remaining:
                result[key].append(value)
                remaining -= cost
    return encoded(result)


def movement(frame, cast, nodes):
    if frame.location_id not in nodes or len(set(frame.participants)) != len(frame.participants):
        raise ValueError('场景或出场名单无效')
    moves = []
    for cid in frame.participants:
        if cid not in cast or cid == PLAYER_ID:
            raise ValueError('出场角色不可用')
        start, end = cast[cid]['current_location_id'], frame.location_id
        if frame.scene_mode == 'remote' or start == end:
            continue
        move = dict(character_id=cid, from_location_id=start, to_location_id=end)
        if not is_reachable(nodes, start, end):
            beacon = next((key for key, node in nodes.items() if node['node_type'] == 'beacon'
                           and is_reachable(nodes, start, end, key)), None)
            if beacon is None:
                raise ValueError('现场不可达')
            move['via_beacon_id'] = beacon
        moves.append(move)
    return moves


class DirectorModule(WorldModule):
    id = 'mod_director'
    name = '世界导演'
    description = '推演世界事件、角色剧场与跨日记忆'
    route_namespace = 'director'

    def __init__(self, db, router, *, bus=None, registry=None, clock=None, logger=None, rng=None,
                 timeout_seconds=180, reschedule=None, write_pair=None):
        super().__init__()
        self.db, self.router = db, router
        self.bus = bus or db.event_bus
        self.registry, self.logger = registry, logger or router.logger
        self.schedule_lock = db.schedule_lock
        self.clock = clock or WorldClock(tick_running=self.schedule_lock.locked)
        self.rng = rng or Random()
        self.timeout_seconds = timeout_seconds
        self.reschedule, self.write_pair = reschedule, write_pair

    async def _cast(self):
        return {c['id']: c for c in await self.db.list_entities('characters') if c['active_tier'] != 'dormant'}

    async def _nodes(self):
        return {n['id']: n for n in await self.db.list_entities('locations')}

    async def _generate(self, purpose, schema, instruction, context, trace, dry):
        prompt = '\n'.join((instruction, '只返回符合下列结构的 JSON，不代玩家发言、移动或承诺。',
                            json.dumps(schema.model_json_schema(), ensure_ascii=False),
                            prompt_context(context)))
        result = await self.router.call_structured(purpose, prompt, schema, trace_id=trace, dry_run=dry)
        return result.value

    async def _scope(self, char, summaries):
        # 不把导演的全局事件、其他人的心声或伏笔带入角色请求。事件只投影可观察的摘要。
        cid = char['id']
        return dict(world_knowledge=char['world_knowledge'],
                    L1=memories(await self.db.query_character_visible_events(cid, 6)),
                    public_L2=memories(summaries), private_L2=memories(await self.db.query_character_diaries(cid)),
                    L3=memories(await self.db.query_character_milestones(cid)),
                    blind_spots='未知其他世界背景、他人日记及幕后伏笔。未获得的信息只能询问。')

    async def _day_close(self, advance, cast):
        # 一次跨多个世界日仍只对整个区间压缩一次。公开查询只取公开摘要；每篇手记
        # 独立按本人参与者索引读取，既不读取他人日记，也不混入新世界日的事件。
        start, end = advance.ended_world_date, advance.new_world_date
        async def digest(cid=None):
            rows = await self.db.query_day_memories(start, end, cid)
            return '；'.join(text[:160] for text in rows) or '这一日没有留下新的事件记录。'
        summary = dict(world_date=start, summary=await digest())
        diaries = []
        for cid, char in cast.items():
            if char['active_tier'] == 'main':
                diaries.append(dict(id=uuid4().hex, character_id=cid, world_date=start, title=f'{start} 手记',
                                    content=await digest(cid), hidden_emotion=char['mood'], created_at=advance.wall_at_iso))
        return dict(summary=summary, diaries=diaries, label=f'{start} 日结')

    async def _pipeline(self, world, advance, trace, dry, *, drop=None, prologue=False, commit_options=None):
        cast, nodes = await self._cast(), await self._nodes()
        if not cast or not nodes:
            return None, None
        rng = deepcopy(self.rng) if dry else self.rng
        weather, forecast = advance_weather(WorldState.model_validate(world),
            [LocationNode.model_validate(node) for node in nodes.values()], rng=rng)
        local_weather = {node.id: {k: getattr(node, k) for k in ('current_weather','tacet_anomaly')
                                   if getattr(node, k) != nodes[node.id][k]} for node in forecast}
        stamp = advance.world_time_iso
        recent = await self.db.query_recent_events(8)
        summaries = await self.db.query_daily_summaries(stamp[:10])
        arcs = [selected(a, 'id title progress current_beat next_foreshadowing involved_characters')
                for a in await self.db.list_entities('story_arcs') if a['status'] == 'active']
        category = ('prologue' if prologue else 'god_drop' if drop else
                    rng.choices(['daily', 'social', 'crisis'], [70, 20, 10])[0])
        context = dict(category=category, global_weather=weather, world_time_iso=stamp, L1=memories(recent), L2=memories(summaries),
                       L3=memories(await self.db.director_milestones(world['player_location_id'])),
                       avoid=[selected(e, 'location_id title category') for e in recent[:5]], story_arcs=arcs,
                       todos=[selected(t, 'character_id content due_time_iso') for t in await self.db.query_due_todos(stamp)],
                       characters=[selected(c, 'id name current_location_id short_term_goal aftermath_hook') for c in cast.values()],
                       locations=[selected(n, 'id region_id node_type neighbors') for n in nodes.values()], god_drop=drop)
        frame = await self._generate('director', Frame, '定场。避开近期地点与主题重复。序幕由暗线发信者开启加密终端；空投在指定地点发生。', context, trace, dry)
        if prologue:
            opening = next((a for a in arcs if a['id'] == 'prologue_arrival'), None)
            if not opening or not opening['involved_characters']:
                raise ValueError('序幕缺少发信角色')
            sender = opening['involved_characters'][0]
            if sender not in cast:
                return None, None
            frame = frame.model_copy(update=dict(participants=[sender], scene_mode='remote',
                                    location_id=cast[sender]['current_location_id'], title=opening['title']))
        if drop:
            frame = frame.model_copy(update=dict(location_id=drop['location_id'], title=drop['title']))
        plans = movement(frame, cast, nodes)
        tick = world['tick_count'] + 1
        base = dict(location_id=frame.location_id, participants=frame.participants, scene_mode=frame.scene_mode,
                    tick_id=tick, trace_id=trace)
        region = nodes[frame.location_id]['region_id']
        if not dry:
            await self.bus.publish(EventNames.WORLD_SCENE_FRAMED, dict(base, region_id=region, planned_moves=plans, category=category))
        actors = {}
        edges = await self.db.list_entities('relations')
        for cid in frame.participants:
            char = cast[cid]
            stages = {e['target_id']: e['stage'] for e in edges if e['source_id'] == cid}
            actors[cid] = dict(character=selected(char, 'id name personality short_term_goal aftermath_hook'),
                               character_knowledge_scope=await self._scope(char, summaries),
                               relationships={target: dict(stage=stages.get(target, 'stranger'),
                                   guideline=char['stage_guidelines'].get(stages.get(target, 'stranger'), ''))
                                   for target in [*frame.participants, PLAYER_ID] if target != cid})
        lines = []
        for index in range(max(frame.rounds, len(frame.participants))):
            cid = frame.participants[index % len(frame.participants)]
            context = dict(actors[cid], location_id=frame.location_id, scene_mode=frame.scene_mode,
                           world_time_iso=stamp, scene=selected(nodes[frame.location_id], 'name atmosphere')
                           if frame.scene_mode == 'in_person' else '仅能观察终端收到的联络',
                           heard=[selected(line, 'speaker_name dialogue action') for line in lines],
                           occasion='终端加密频段首次试探联络' if prologue else category,
                           observable_drop=drop and selected(drop, 'title description'))
            turn = await self._generate('actor', Turn, '仅写此角色当下可观察的一次行动和发言。按关系尺度独立判断，可拒绝或协商；不复述私密日记。', context, trace, dry)
            lines.append(dict(speaker_id=cid, speaker_name=cast[cid]['name'], **turn.model_dump()))
        if not dry:
            await self.bus.publish(EventNames.WORLD_SCENE_PLAYED, dict(base, mini_scene=lines))
        changes = await self._generate('director', Settlement, '依据回放拟结算。只写出场者的动态态和有向关系，公开摘要只能包含公开事实。',
                                       dict(frame=frame.model_dump(), mini_scene=lines, category=category,
                                            active_arcs=[selected(a, 'id current_beat progress') for a in arcs]), trace, dry)
        if changes.arc_update and not any(a['id'] == changes.arc_update.id for a in arcs):
            raise ValueError('暗线不在当前活动列表中')
        updates = {k: v.model_dump(exclude_none=True) for k, v in changes.character_updates.items()}
        deltas = [e.model_dump() for e in changes.relation_deltas]
        if len({(e.source_id, e.target_id) for e in changes.relation_deltas}) != len(deltas):
            raise ValueError('同一场景不可重复结算关系边')
        if set(updates) - set(frame.participants) or any(e['source_id'] not in frame.participants or
                e['target_id'] not in [*frame.participants, PLAYER_ID] or e['source_id'] == e['target_id'] for e in deltas):
            raise ValueError('结算包含场外角色')
        # 重读起点与图，拒绝模型调用期间发生的变更；写事务内数据库再复核一次。
        if movement(frame, await self._cast(), await self._nodes()) != plans:
            raise ValueError('定场后位置已改变')
        event = WorldEvent(id=('preview-' if dry else '') + uuid4().hex, tick_id=tick, world_time_iso=stamp,
                           region_id=region, location_id=frame.location_id, scene_mode=frame.scene_mode,
                           category=category, title=frame.title, participants=frame.participants, mini_scene=lines,
                           planned_moves=plans, summary=changes.summary, is_public=changes.is_public and not prologue,
                           is_milestone=changes.is_milestone or prologue, state_changes=dict(character_updates=updates, relation_deltas=deltas),
                           trace=dict(trace_id=trace, steps=['framed', 'played', 'settled'], turns=len(lines))).model_dump()
        if not dry:
            day_close = await self._day_close(advance, cast) if advance.day_changed else None
            async def committed():
                await self.bus.publish(EventNames.WORLD_EVENT_COMMITTED, dict(event_id=event['id'], trace_id=trace,
                    **selected(event, 'tick_id region_id location_id category participants is_public is_milestone summary')))
                if day_close:
                    await self.bus.publish(EventNames.WORLD_DAY_ENDED, dict(ended_world_date=advance.ended_world_date,
                        new_world_date=advance.new_world_date, skipped_days=advance.skipped_days, trace_id=trace))
            await self.db.commit_event_with_moves(event, plans, updates, deltas, trace_id=trace, schedule_locked=True,
                day_close=day_close, after_commit=committed, local_weather=local_weather,
                world_updates=dict(tick_count=tick, world_time_iso=stamp, global_weather=weather),
                arc_update=changes.arc_update and changes.arc_update.model_dump(), **(commit_options or {}))
        return event, changes

    async def setup(self):
        if self.registry:
            self.registry.register_module(self)
            self.cleanup.callback(self.registry.modules.unregister, self.id)

    def ui_panels(self):
        return [UIPanelSpec(id='chronicle', title='世界编年史', icon='book', order=20, module_js='./js/panels/chronicle.js')]

    def llm_purposes(self):
        return [dict(key='director', label='世界导演', desc='定场与剧情结算'),
                dict(key='actor', label='角色演绎', desc='角色对白与主动联系')]

    async def _activity(self):
        world = await self.db.update_world_state(last_player_activity_at_iso=self.clock.now().isoformat())
        if self.reschedule:
            await self.reschedule(self.clock.next_heartbeat(world))

    @staticmethod
    def _view(event, debug):
        data = selected(WorldEvent.model_validate(event).model_dump(), 'id tick_id world_time_iso region_id location_id scene_mode category title summary participants state_changes is_milestone is_public ext')
        data['dialogues'] = [selected(line, 'speaker_id speaker_name action dialogue') for line in event['mini_scene']]
        data['planned_moves'] = [selected(move, 'character_id from_location_id to_location_id via_beacon_id') for move in event.get('planned_moves', [])]
        if debug and event.get('trace'):
            data['trace'] = event['trace']
        return redact(data)

    async def _suggest(self, event, changes, world, trace, force):
        if not (force or changes.suggest_contact) or self.clock.quiet_hours_active(world):
            return
        if await self.db.count_proactive_today(now=self.clock.now()) >= world.max_proactive_per_day:
            return
        for cid in event['participants']:
            char = await self.db.get_entity('characters', cid)
            if not char or char['active_tier'] == 'dormant' or not any(b['enabled'] for b in char['channel_bindings']):
                continue
            if self.clock.cooldown_remaining_minutes(world, await self.db.last_proactive_sent_at(cid)):
                continue
            if await self.db.count_unanswered_proactive(cid) >= world.max_unanswered_proactive:
                continue
            await self.bus.publish(EventNames.WORLD_PROACTIVE_REQUESTED, dict(character_id=cid, event_id=event['id'],
                reason=event['summary'], urgency='high' if event['category']=='crisis' else 'normal', trace_id=trace,
                dry_run=False, suggest_image=bool(changes.image_scene_hint), image_scene_hint=changes.image_scene_hint))
            break

    async def _deliver(self, event, trace):
        cid = event['participants'][0]
        char = await self.db.get_entity('characters', cid)
        channels = {c['channel_type'] for c in self.registry.channels.declarations() if c['enabled']} if self.registry else set()
        bindings = [ChannelBinding.model_validate(b) for b in char['channel_bindings'] if b['enabled'] and b['target_id']
                    and b['channel_type'] in channels and (b['channel_type'] != 'vocechat_dm' or b['api_key'])]
        status, reason = 'skipped', '没有可发送的绑定'
        try:
            if bindings and char['active_tier'] != 'dormant':
                binding = next((b for b in bindings if b.is_primary), bindings[0])
                text = event['mini_scene'][0]['dialogue']
                status, reason = 'failed', '序幕未确认送达'
                if await self.registry.channels.get(binding.channel_type).send_text(binding, text):
                    status, reason = 'sent', '序幕已送达'
                    if self.write_pair and binding.bound_session_umo:
                        await self.write_pair(binding.bound_session_umo, f"[系统情境：索拉里斯加密终端收到来自{char['name']}的新联络]", text)
        except Exception:
            if status == 'sent':
                reason = '序幕已送达，会话回写失败'
        finally:
            # 超时取消也登记已知送达状态。序幕事件和标记已先提交，不因网络结果回滚。
            await self.db.record_proactive_log(cid, event_id=event['id'], status=status, reason=reason,
                                               trace_id=trace, sent_at_iso=self.clock.now().isoformat())
        return status

    async def run_tick(self, force_proactive=False, god_drop=None, dry_run=None):
        return await self._run(force=force_proactive, drop=god_drop, dry=dry_run)

    async def _run(self, *, force=False, drop=None, dry=None, action=None, player=False):
        # locked() 到 acquire() 之间无让出点。冲突立即拒绝，绝不在恢复读档后补跑。
        require(not self.schedule_lock.locked(), 'TICK_IN_PROGRESS', 409)
        async with self.schedule_lock:
            deadline = asyncio.get_running_loop().time() + self.timeout_seconds
            trace = uuid4().hex
            try:
                state = await asyncio.wait_for(self.db.get_world_state(), self.timeout_seconds)
            except asyncio.TimeoutError:
                # 尚未读到全局演练开关，诊断只存在本次调用中。
                raise SimulationError(trace, True) from None
            world = WorldState.model_validate(state)
            require(not (force or dry or action == 'reset') or world.debug_mode, 'DEBUG_MODE_REQUIRED', 403)
            if action == 'reset':
                await self.db.update_world_state(prologue_completed=False)
                await self._activity()
                return dict(action=action, prologue_completed=False)
            if action == 'trigger':
                require(not world.prologue_completed, 'PROLOGUE_ALREADY_COMPLETED', 409)
            preview = bool(dry or world.dry_run_mode)
            worker = asyncio.create_task(self._round(world, trace, preview, force, drop, action, player, deadline))
            try:
                done, _ = await asyncio.wait({worker}, timeout=max(0, deadline - asyncio.get_running_loop().time()))
                if not done:
                    raise asyncio.TimeoutError
                return worker.result()
            except Exception as exc:
                failure = SimulationError(trace, isinstance(exc, asyncio.TimeoutError))
                if not preview:
                    self.logger.log('ERROR', self.id, 'director.failed', failure.diagnostic['message'], trace_id=trace)
                raise failure from None
            finally:
                # 只向执行任务取消一次。即使宿主重发取消，也持锁等候 SQLite 线程及用量写入收尾。
                if not worker.done():
                    worker.cancel()
                    while not worker.done():
                        try:
                            await asyncio.shield(worker)
                        except asyncio.CancelledError:
                            continue
                        except Exception:
                            break
                if not worker.cancelled():
                    worker.exception()

    async def _round(self, world, trace, dry, force, drop, action, player, deadline):
        queue = [] if action or drop else (await self.db.get_module_kv(self.id, 'god_drops') or [])
        if queue:
            drop = queue[0]
        advance = self.clock.advance(world)
        if not dry:
            await self.bus.publish(EventNames.WORLD_TICK_BEFORE, dict(trace_id=trace, tick_id=world.tick_count+1,
                                   world_time_iso=advance.world_time_iso, god_drop=drop))
        event, changes = await self._pipeline(world.model_dump(), advance, trace, dry, drop=drop, prologue=bool(action),
                           commit_options=dict(clock_advance=advance, deadline=deadline, queued_drop_id=queue[0]['id'] if queue else None))
        delivery = None
        if event and not dry:
            if action:
                delivery = await self._deliver(event, trace)
            else:
                await self._suggest(event, changes, world, trace, force)
        if player and not dry:
            await self._activity()
        view = self._view(event, world.debug_mode) if event else None
        if action:
            result = dict(action=action, prologue_completed=bool(event and not dry))
            if event:
                result.update(event=view, delivery_status='dry_run' if dry else delivery)
            return result
        return dict(tick_count=event['tick_id'] if event and not dry else world.tick_count,
                    dry_run=dry, preview_only=dry, event=view, trace_id=trace)

    async def _request(self, path, args):
        if path == 'tick':
            require(args.keys() <= {'dry_run','force_proactive'} and all(type(v) is bool for v in args.values()))
            return await self._run(force=args.get('force_proactive', False), dry=args.get('dry_run'), player=True)
        if path == 'prologue':
            action = args.get('action', 'trigger')
            require(args.keys() <= {'action'} and action in ('trigger','reset'))
            return await self._run(action=action, player=True)
        if path == 'god_drop':
            require(args.keys() <= {'title','description','location_id','trigger_now'})
            require(all(isinstance(args.get(k), str) and args[k].strip() for k in ('title','description')))
            require(type(args.get('trigger_now', False)) is bool)
            loc = args.get('location_id', (await self.db.get_world_state())['player_location_id'])
            require(isinstance(loc, str) and loc.strip())
            require(await self.db.get_entity('locations', loc), 'LOCATION_NOT_FOUND', 404)
            drop = dict(id=uuid4().hex, location_id=loc, **selected(args, 'title description'))
            result = dict(queued_id=drop['id'], triggered=args.get('trigger_now', False))
            if result['triggered']:
                result['tick_result'] = await self._run(drop=drop, player=True)
            else:
                await self.db.enqueue_god_drop(drop)
                await self._activity()
            return result
        diaries = path == 'diaries'
        filters = {'character_id'} if diaries else {'region_id','category','character_id','milestone_only'}
        require(args.keys() <= filters | {'page','page_size'})
        options = {k:v for k,v in args.items() if k in filters}
        if 'milestone_only' in options:
            flag = options['milestone_only']
            require(type(flag) is bool or flag in ('true','false'))
            options['milestone_only'] = flag is True or flag == 'true'
        require(all(isinstance(v,str) and v.strip() for k,v in options.items() if k != 'milestone_only'))
        def number(key, default):
            value = args.get(key, default)
            require(type(value) is int or (isinstance(value,str) and value.isascii() and value.isdigit() and len(value)<4300))
            return int(value)
        page, size = number('page', 1), number('page_size', 20)
        require(page>=1 and 1<=size<=100)
        if diaries:
            require('character_id' in options)
            require(await self.db.get_entity('characters', options['character_id']), 'CHARACTER_NOT_FOUND', 404)
        result = await self.db.director_page(diaries, page, size, **options)
        debug = (await self.db.get_world_state())['debug_mode']
        result['items'] = [SecretDiary.model_validate(row).model_dump(include=set(SecretDiary.model_fields))
                           if diaries else self._view(row, debug) for row in result['items']]
        return result

    def web_routes(self):
        def route(method, path):
            async def handle(params, body):
                try:
                    require(not (body if method == 'GET' else params))
                    return 200, redact(await self._request(path, params if method=='GET' else body))
                except ConsoleError as exc:
                    return exc.status_code, dict(code=exc.code, message=MESSAGES.get(exc.code, '序幕已经完成'))
            return RouteSpec(method=method, path=path, handler=handle)
        return [route('POST','tick'), route('POST','god_drop'), route('POST','prologue'),
                route('GET','events'), route('GET','diaries')]
