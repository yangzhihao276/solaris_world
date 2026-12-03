"""主动联系卡带。宿主注入会话回写和心跳重排，通道仅接收本次绑定。"""

import asyncio
from datetime import date, datetime, time, timedelta
import json
from random import uniform
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

if '.' in __package__:
    from ..kernel.clock import WorldClock
    from ..kernel.console_service import ConsoleError, MESSAGES, redact, require
    from ..kernel.contracts import EventNames, PLAYER_ID, RouteSpec, TargetBindingRef
    from ..kernel.models import ChannelBinding, WorldState
    from .base import WorldModule
else:
    from kernel.clock import WorldClock
    from kernel.console_service import ConsoleError, MESSAGES, redact, require
    from kernel.contracts import EventNames, PLAYER_ID, RouteSpec, TargetBindingRef
    from kernel.models import ChannelBinding, WorldState
    from modules.base import WorldModule


class ContactText(BaseModel):
    segments: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]] = Field(min_length=2, max_length=3)


def after_quiet(world, at):
    start, end = map(time.fromisoformat, (world.quiet_hours_start, world.quiet_hours_end))
    current = at.time()
    if start <= current < end or start > end and (current >= start or current < end):
        day = at.date() + timedelta(days=int(start > end and current >= start))
        return datetime.combine(day, end, at.tzinfo)
    return at


class ProactiveModule(WorldModule):
    id = 'mod_proactive'
    name = '主动联系'
    description = '按角色绑定、现实配额与回复节奏发送主动私聊'
    route_namespace = 'proactive'

    def __init__(self, db, router, *, registry, bus=None, clock=None, logger=None,
                 write_pair=None, conversation_mgr=None, reschedule=None, sleep=asyncio.sleep):
        super().__init__()
        self.db, self.router, self.registry = db, router, registry
        self.bus = bus or db.event_bus
        self.clock, self.logger = clock or WorldClock(), logger or router.logger
        self.write_pair, self.conversation_mgr = write_pair, conversation_mgr
        self.reschedule, self.sleep = reschedule, sleep
        # 全员共用日配额。一次核验、实际发送和入账串行，两个角色不能同时花掉最后一份。
        self.delivery_lock = asyncio.Lock()
        self.ledger_lock = asyncio.Lock()
        self.pending_character = None
        self.pending_answered = False
        self.subscribed = False

    async def setup(self):
        self.registry.register_module(self)
        self.cleanup.callback(self.registry.modules.unregister, self.id)
        try:
            self.register_routes(self.bus)
        except BaseException:
            await self.teardown()
            raise

    def register_routes(self, bus):
        if self.subscribed:
            return
        for name, handler in ((EventNames.CHAT_BEFORE_LLM, self._reply),
                              (EventNames.WORLD_PROACTIVE_REQUESTED, self._requested)):
            bus.on(name, handler)
            self.cleanup.callback(bus.off, name, handler)
        self.subscribed = True
        self.cleanup.callback(setattr, self, 'subscribed', False)

    def llm_purposes(self):
        return [dict(key='actor', label='角色演绎', desc='角色对白与主动联系')]

    async def _reply(self, notice):
        # 玩家可能在分段间隔中回复。只锁账本，不让模型延迟或通道等待阻塞心跳恢复。
        async with self.ledger_lock:
            if self.pending_character == notice.character_id:
                self.pending_answered = True
            await self.db.mark_proactive_answered(notice.character_id)
        if self.reschedule:
            await self.clock.player_activity(self.db.update_world_state, self.reschedule)
        else:
            await self.db.update_world_state(last_player_activity_at_iso=self.clock.now().isoformat())

    def _binding(self, char, index):
        enabled = {c['channel_type'] for c in self.registry.channels.declarations() if c['enabled']}
        first = None
        for i, raw in enumerate(char['channel_bindings']):
            if index is not None and i != index:
                continue
            b = ChannelBinding.model_validate(raw)
            if not (b.enabled and b.channel_type in enabled and b.target_id.strip() and b.bound_session_umo.strip()):
                continue
            if b.channel_type == 'vocechat_dm' and not (b.target_id.isascii() and b.target_id.isdecimal() and b.api_key.strip()):
                continue
            adapter = self.registry.channels.get(b.channel_type)
            if not callable(getattr(adapter, 'send_text', None)):
                continue
            candidate = i, b, adapter
            if b.is_primary or index is not None:
                return candidate
            if first is None:
                first = candidate
        return first

    async def _gate(self, world, cid):
        if self.clock.quiet_hours_active(world):
            return '当前处于勿扰时段'
        if await self.db.count_proactive_today('text', self.clock.now()) >= world.max_proactive_per_day:
            return '今日文字配额已用尽'
        if self.clock.cooldown_remaining_minutes(world, await self.db.last_proactive_sent_at(cid)):
            return '角色仍在冷却中'
        if await self.db.count_unanswered_proactive(cid) >= world.max_unanswered_proactive:
            return '角色连续未回复次数已达上限'
        return ''

    async def _record(self, p, status, reason, summary='', at=None):
        await self.db.record_proactive_log(p.character_id, status=status, reason=reason, summary=summary,
            event_id=p.event_id, trace_id=redact(p.trace_id), sent_at_iso=(at or self.clock.now()).isoformat())
        self.logger.log('WARNING' if status == 'failed' else 'INFO', self.id, 'proactive.delivery', reason,
                        detail=dict(status=status, summary=summary), trace_id=redact(p.trace_id))

    async def _pair(self, umo, name, delivered):
        anchor = f'[系统情境：索拉里斯加密终端收到来自{name}的新联络]'
        text = '\n'.join(delivered)
        if self.write_pair:
            await self.write_pair(umo, anchor, text)
        else:
            mgr = self.conversation_mgr
            cid = await mgr.get_curr_conversation_id(umo) or await mgr.new_conversation(umo)
            await mgr.add_message_pair(umo, cid, anchor, text)

    async def _requested(self, p):
        async with self.delivery_lock:
            if await self.db.already_delivered(p.character_id, p.event_id, 'text'):
                return
            media = await self._contact(p)
        if media:
            await self.bus.publish(EventNames.WORLD_MEDIA_REQUESTED, media)

    async def _contact(self, p):
        world = WorldState.model_validate(await self.db.get_world_state())
        if p.dry_run or world.dry_run_mode:
            return
        char = await self.db.get_entity('characters', p.character_id)
        if not char or char['active_tier'] == 'dormant':
            return await self._record(p, 'skipped', '角色不存在或已休眠')
        target = self._binding(char, p.target_binding_index)
        if target is None:
            return await self._record(p, 'skipped', '指定绑定不可发送' if p.target_binding_index is not None else '没有合格绑定')
        reason = await self._gate(world, p.character_id)
        if reason:
            return await self._record(p, 'skipped', reason)
        index, binding, adapter = target
        ref_fields = set(TargetBindingRef.model_fields)
        binding_ref = binding.model_dump(include=ref_fields)
        relation = await self.db.get_entity('relations', p.character_id, PLAYER_ID)
        stage = (relation or {}).get('stage', 'stranger')
        context = {k: char[k] for k in ('name', 'personality', 'current_activity', 'mood')}
        context.update(stage=stage, guideline=char['stage_guidelines'].get(stage, ''), reason=p.reason, urgency=p.urgency)
        prompt = '按当前关系阶段向玩家发起联络，只输出 JSON，segments 为两到三段简短角色原话。\n' + json.dumps(redact(context), ensure_ascii=False)
        try:
            result = await self.router.call_structured('actor', prompt, ContactText, trace_id=p.trace_id)
        except Exception:
            return await self._record(p, 'failed', '角色文字生成失败')
        # 推理可能跨入勿扰或遇到配置更新。首段发出前复核现实门槛，绝不重选目的地。
        world = WorldState.model_validate(await self.db.get_world_state())
        if world.dry_run_mode:
            return
        reason = await self._gate(world, p.character_id)
        if reason:
            return await self._record(p, 'skipped', reason)
        delivered, failed = [], []
        at = None
        binding_revoked = False
        segments = result.value.segments
        try:
            for i, segment in enumerate(segments, 1):
                if i > 1:
                    await self.sleep(uniform(1, 3))
                # 推理及分段等待期间可能撤销绑定。仅复核已锁定的索引与身份。
                latest = await self.db.get_entity('characters', p.character_id)
                current = self._binding(latest, index) if latest and latest['active_tier'] != 'dormant' else None
                if not current or current[2] is not adapter or current[1].model_dump(include=ref_fields) != binding_ref:
                    binding_revoked = True
                    break
                try:
                    ok = await adapter.send_text(current[1], segment)
                except Exception:
                    # 上游异常可能含目标、密钥或正文，只记录失败段号，继续尝试余段。
                    ok = False
                if ok:
                    delivered.append(segment)
                    self.pending_character = p.character_id
                    at = self.clock.now()
                else:
                    failed.append(str(i))
        finally:
            # 取消或部分失败也按实际确认送达的片段成对回写，整次联系只入账一次。
            reason = '文字已送达' if delivered else '文字未送达'
            if failed:
                reason += '，第' + '、'.join(failed) + '段发送失败'
            if binding_revoked:
                reason += '，原绑定已失效'
            elif len(delivered) + len(failed) < len(segments):
                reason += '，发送中断'
            status = 'sent' if delivered else 'skipped' if binding_revoked and not failed else 'failed'
            try:
                if delivered:
                    await self._pair(binding.bound_session_umo, char['name'], delivered)
            except Exception:
                reason += '，会话回写失败'
            finally:
                async with self.ledger_lock:
                    try:
                        await self._record(p, status, reason, f'联络文字已送达 {len(delivered)}/{len(segments)} 段', at)
                        if self.pending_answered:
                            await self.db.mark_proactive_answered(p.character_id)
                    finally:
                        self.pending_character = None
                        self.pending_answered = False
        if delivered and p.suggest_image and not binding_revoked:
            return dict(character_id=p.character_id, event_id=p.event_id, media_type='image', dry_run=False,
                        scene_hint=redact(p.image_scene_hint), trace_id=p.trace_id, channel_type=binding.channel_type,
                        target_binding_index=index, target_binding_ref=binding_ref)

    async def _logs(self, query):
        require(query.keys() <= {'page', 'page_size', 'wall_date', 'status', 'character_id'})
        filters = dict(query)
        def number(key, default):
            raw = filters.pop(key, default)
            require(type(raw) is int or isinstance(raw, str) and raw.isascii() and raw.isdecimal() and len(raw) < 20)
            require(int(raw) >= 1)
            return int(raw)
        page, size = number('page', 1), number('page_size', 20)
        require(size <= 100)
        if 'status' in filters:
            require(filters['status'] in ('sent', 'failed', 'skipped', 'dry_run'))
        if 'character_id' in filters:
            require(isinstance(filters['character_id'], str) and filters['character_id'].strip())
        if 'wall_date' in filters:
            try:
                require(date.fromisoformat(filters['wall_date']).isoformat() == filters['wall_date'])
            except (ValueError, TypeError):
                raise ConsoleError('INVALID_REQUEST') from None
        rows = await self.db.query_proactive_logs(**filters)
        items = []
        for row in rows[(page-1)*size:page*size]:
            items.append(redact({k: row[k] for k in ('id','character_id','kind','status','reason','summary','sent_at_iso','wall_date')} |
                                dict(event_id=row['event_id'] or '', trace_id=row['trace_id'] or '',
                                     answered=bool(row['answered']), is_dry_run=bool(row['is_dry_run']))))
        return dict(items=items, total=len(rows))

    async def _quota(self, query):
        require(not query)
        world = WorldState.model_validate(await self.db.get_world_state())
        now = self.clock.now()
        clock = WorldClock(lambda: now)
        used = await self.db.count_proactive_today('text', now)
        characters = []
        for char in await self.db.list_entities('characters'):
            if char['active_tier'] != 'main' or not any(b['enabled'] for b in char['channel_bindings']):
                continue
            cid = char['id']
            last = await self.db.last_proactive_sent_at(cid)
            remaining = clock.cooldown_remaining_minutes(world, last)
            unanswered = await self.db.count_unanswered_proactive(cid)
            earliest = now
            if remaining:
                earliest = datetime.fromisoformat(last) + timedelta(minutes=world.proactive_cooldown_minutes)
            if used >= world.max_proactive_per_day:
                earliest = max(earliest, datetime.combine(now.date()+timedelta(days=1), time(), now.tzinfo))
            blocked = unanswered >= world.max_unanswered_proactive or world.max_proactive_per_day == 0
            characters.append(dict(character_id=cid, consecutive_unreplied=unanswered, unreplied_limit=world.max_unanswered_proactive,
                cooldown_remaining_minutes=remaining, next_allowed_at_iso=None if blocked else after_quiet(world, earliest).isoformat()))
        return dict(quiet_hours_active=clock.quiet_hours_active(world), text_used=used, text_limit=world.max_proactive_per_day,
                    image_used=await self.db.count_proactive_today('image', now), image_limit=world.max_images_per_day, characters=characters)

    def web_routes(self):
        def route(path, read):
            async def handle(params, body):
                try:
                    require(not body)
                    return 200, await read(params)
                except ConsoleError as exc:
                    return exc.status_code, dict(code=exc.code, message=MESSAGES[exc.code])
            return RouteSpec(method='GET', path=path, handler=handle)
        return [route('logs', self._logs), route('quota', self._quota)]
