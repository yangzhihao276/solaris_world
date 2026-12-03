"""AstrBot 插件入口。路由和生命周期由宿主管理，世界状态由内核持有。"""
import asyncio
import json
from contextlib import suppress
from dataclasses import asdict
from .kernel.models import WorldState
from importlib import import_module
from pathlib import Path
from uuid import uuid4

import aiohttp
from astrbot.api.star import Context, Star
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from astrbot.api.web import json_response, request
from starlette.responses import Response

from .kernel.assets import AssetManager
from .kernel.channels.vocechat_dm import VoceChatDMChannel
from .kernel.clock import WorldClock
from .kernel.console_service import ConsoleService, ROUTES, MESSAGES
from .kernel.contracts import EventNames
from .kernel.database import WorldDatabase
from .kernel.event_bus import EventBus
from .kernel.llm_router import LLMRouter, Provider, ProviderReply
from .kernel.logger import StructuredLogger, encode_log_page
from .kernel.registry import Registry, PromptInterceptContext

PLUGIN = 'astrbot_plugin_solaris_world'
ROOT = Path(__file__).resolve().parent


class SolarisWorld(Star):
    def __init__(self, context: Context, config):
        super().__init__(context)
        self.config = config
        self.data_root = ROOT.parent.parent
        self.registry = Registry()
        self.modules = []
        self.active = set()
        self.tasks = set()
        self.handlers = set()
        self.idle = {}
        self.wake = asyncio.Event()
        self.pair_lock = asyncio.Lock()
        self.lifecycle = asyncio.Lock()
        self.ready = False
        self.stopping = False
        self.pending_closers = []
        self.log = self.db = self.pool = None

    async def initialize(self):
        async with self.lifecycle:
            if self.ready or self.stopping or not self.config.get('enabled', True):
                return
            try:
                await self._assemble()
                self.ready = True
                await self._start_timers()
            except BaseException:
                await self._shutdown()
                raise

    async def _assemble(self):
        directory = self.data_root / 'plugin_data' / PLUGIN
        self.log = StructuredLogger(directory, self.logger)
        self.bus = EventBus(self.log)
        self.db = WorldDatabase(directory, self.bus)
        await self.db.initialize()
        world = await self.db.get_world_state()
        self.log.set_log_level(world['log_level'])
        self.clock = WorldClock(tick_running=self.db.schedule_lock.locked)
        self.assets = AssetManager(directory)
        self.router = LLMRouter(self.db, self.log, self._provider)
        self.pool = aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())
        VoceChatDMChannel(self.config.get('vocechat_base_url', 'http://127.0.0.1:3000'),
                          session=self.pool, logger=self.log).register(self.registry)
        for module_id, kwargs in self._dependencies().items():
            unit = import_module(f'.modules.{module_id}', __package__)
            cls, = [v for v in vars(unit).values() if isinstance(v, type) and getattr(v, 'id', None) == module_id]
            module = cls(**kwargs)
            self.modules.append(module)  # setup 中途抛错时仍须释放已取得的资源。
            if world['enabled_modules'].get(module_id, True):
                await module.setup()
                self.active.add(module.id)
            else:
                self.registry.register_module(module, enabled=False)
        self.console = ConsoleService(self.registry, self.db, self.log, self.assets, providers=self._providers,
                                      sessions=self._sessions, clock_status=self.clock.clock_status,
                                      llm_probe=self.router.test_purpose)
        for path, (method, _, _) in ROUTES.items():
            self._mount(method, path, path)
        for module in self.modules:
            for route in module.web_routes():
                self._mount(route.method, f'mod/{module.route_namespace}/{route.path}', route.description)
        await self.bus.publish(EventNames.WORLD_BOOTED, dict(world_time_iso=world['world_time_iso'],
                               tick_count=world['tick_count'], loaded_modules=[m.id for m in self.modules
                               if world['enabled_modules'].get(m.id, True)]))

    def _dependencies(self):
        common = dict(db=self.db, registry=self.registry, clock=self.clock)
        actor = dict(**common, router=self.router, bus=self.bus)
        return dict(mod_world_packs=dict(**common, packs_dir=ROOT / 'world_packs', assets=self.assets, logger=self.log),
                    mod_director=dict(**actor, logger=self.log, write_pair=self._write_pair, reschedule=self._reschedule), mod_chat_bridge=actor,
                    mod_proactive=dict(**actor, logger=self.log, write_pair=self._write_pair, reschedule=self._reschedule),
                    mod_visual_nai=dict(**common, logger=self.log, write_pair=self._write_pair, generate_one=self._nai(),
                        astrbot_data_dir=self.data_root, danbooru_cache_path=self.config.get('danbooru_cache_path')),
                    mod_content_compiler=dict(database=self.db, registry=self.registry, llm_router=self.router))

    async def _provider(self, key):
        client = self.context.get_provider_by_id(key) if key else self.context.get_using_provider()
        if client is None:
            return None
        async def send(prompt):
            response = await client.text_chat(prompt=prompt)
            usage = response.usage
            return ProviderReply(response.completion_text, dict(prompt_tokens=usage.input, completion_tokens=usage.output, total_tokens=usage.total) if usage else None, client.get_model())
        return Provider(client.meta().id, send)

    def _providers(self):
        return [dict(id=p.meta().id, label=p.meta().id, driver_type=p.meta().type)
                for p in self.context.get_all_providers()]

    def _nai(self):
        for plugin in self.context.get_all_stars():
            if plugin.name == 'astrbot_plugin_nai_image' and plugin.activated:
                return getattr(plugin.star_cls, '_generate_one', None)
        return None

    async def _write_pair(self, umo, anchor, text):
        manager = self.context.conversation_manager
        # 同一会话的首次主动文字与序幕可能并发，创建和成对追加共用临界区。
        async with self.pair_lock:
            cid = await manager.get_curr_conversation_id(umo) or await manager.new_conversation(umo)
            await manager.add_message_pair(cid, {'role': 'user', 'content': anchor},
                                           {'role': 'assistant', 'content': text})

    @staticmethod
    def _voce_dm(umo, platform_name):
        parts = umo.split(':', 2)
        return len(parts) == 3 and parts[1] == 'FriendMessage' and 'vocechat' in platform_name.lower()

    async def _sessions(self):
        sessions = {}
        for conv in await self.context.conversation_manager.get_conversations():
            umo = conv.user_id
            platform = self.context.get_platform_inst(umo.partition(':')[0])
            if platform and self._voce_dm(umo, platform.meta().name):
                sessions.setdefault(umo, dict(session_umo=umo, channel_type='vocechat_dm', label=umo))
        return list(sessions.values())

    async def _bindings(self):
        return {b['bound_session_umo']: (char, b) for char in await self.db.list_entities('characters')
                for b in char['channel_bindings'] if b['enabled'] and b['channel_type'] == 'vocechat_dm'
                and b['bound_session_umo']}

    @filter.on_llm_request(priority=-10)
    async def on_llm_request(self, event: AstrMessageEvent, req: ProviderRequest):
        umo = event.unified_msg_origin
        if not self.ready or not self._voce_dm(umo, event.get_platform_name()):
            return
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            match = (await self._bindings()).get(umo)
            if not match:
                return
            char, binding = match
            world = await self.db.get_world_state()
            location = char['current_location_id']
            ctx = PromptInterceptContext(char['id'], umo, binding['persona_mode'],
                                         world['player_location_id'] == location, location, uuid4().hex)
            for interceptor in self.registry.get_prompt_interceptors():
                try:
                    prompt = await interceptor.intercept_system_prompt(ctx, req.system_prompt)
                    if not isinstance(prompt, str):
                        raise TypeError
                    req.system_prompt = prompt
                except Exception:
                    self._error('prompt.failure', '角色提示拦截失败', trace_id=ctx.trace_id)
            await self.bus.publish(EventNames.CHAT_BEFORE_LLM, asdict(ctx))
            if 'mod_proactive' not in self.active:
                await self.clock.player_activity(self.db.update_world_state, self._reschedule)
            stamp = self.clock.now().isoformat()
            await self.db.set_module_kv('assembly', f'idle:{char["id"]}:{umo}', stamp)
            self._schedule_idle(char['id'], umo, stamp, world)
        finally:
            self.tasks.discard(task)

    def _spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        def done(completed):
            self.tasks.discard(completed)
            if not completed.cancelled() and completed.exception():
                self._error('task.failure')
        task.add_done_callback(done)
        return task

    def _schedule_idle(self, character, umo, stamp, world):
        old = self.idle.pop(umo, None)
        if old:
            old.cancel()
        if self.ready and 'mod_chat_bridge' in self.active:
            deadline = self.clock.chat_idle_deadline(WorldState.model_validate(world), stamp)
            self.idle[umo] = self._spawn(self._idle_after(character, umo, deadline))

    async def _restore_idle(self):
        world = await self.db.get_world_state()
        for umo, (char, _) in (await self._bindings()).items():
            stamp = await self.db.get_module_kv('assembly', f'idle:{char["id"]}:{umo}')
            if stamp:
                self._schedule_idle(char['id'], umo, stamp, world)

    async def _idle_after(self, character, umo, deadline):
        try:
            await asyncio.sleep(max(0, (deadline - self.clock.now()).total_seconds()))
            match = (await self._bindings()).get(umo)
            if not match or match[0]['id'] != character or 'mod_chat_bridge' not in self.active:
                return
            manager = self.context.conversation_manager
            cid = await manager.get_curr_conversation_id(umo)
            conv = await manager.get_conversation(umo, cid) if cid else None
            consumed = False
            if conv:
                messages = json.loads(conv.history)
                # 会话 ID 参与水位哈希，即使新会话恰好有相同文本也可以检测切换。
                history = [dict(m, conversation_id=cid) for m in messages]
                minutes = (await self.db.get_world_state())['chat_idle_summary_minutes']
                await self.bus.publish(EventNames.CHAT_IDLE_SUMMARY, dict(character_id=character, session_umo=umo,
                                       messages=history, idle_minutes=minutes, trace_id=uuid4().hex))
                mark = await self.db.get_module_kv('mod_chat_bridge', f'idle_watermark:{character}:{umo}')
                consumed = bool(mark and mark['last_message_count'] == len(history))
            if self.idle.get(umo) is asyncio.current_task():
                if consumed:
                    await self.db.set_module_kv('assembly', f'idle:{character}:{umo}', None)
                elif self.ready:
                    # 模型失败或末条回答尚未入库，按正常闲置周期重查。保留原时间供重启恢复。
                    world = await self.db.get_world_state()
                    next_due = self.clock.chat_idle_deadline(WorldState.model_validate(world), self.clock.now())
                    self.idle[umo] = self._spawn(self._idle_after(character, umo, next_due))
        finally:
            if self.idle.get(umo) is asyncio.current_task():
                self.idle.pop(umo)

    async def _reschedule(self, deadline):
        self.wake.set()

    async def _start_timers(self):
        await self._restore_idle()
        if self.config.get('auto_start_heartbeat', True):
            async with self.db.schedule_lock:
                world = await self.db.get_world_state()
                due = self.clock.advance(world).catch_up_due and 'mod_director' in self.active
                # 补跑由导演原子提交时钟与合并日结，不能提前消费跨日边界。
                if not due:
                    await self.clock.align(world, self.db.update_world_state)
            self._spawn(self._heartbeat(due))

    async def _heartbeat(self, due):
        while self.ready:
            self.wake.clear()
            world = await self.db.get_world_state()
            deadline = self.clock.next_heartbeat(world)
            if not due:
                timeout = (deadline - self.clock.now()).total_seconds() if deadline else None
                try:
                    await asyncio.wait_for(self.wake.wait(), timeout)
                    continue
                except asyncio.TimeoutError:
                    pass
            due = False
            if deadline and 'mod_director' in self.active:
                try:
                    await self.registry.modules.get('mod_director').run_tick()
                except Exception:
                    self._error('heartbeat.failure')

    async def _sync_modules(self):
        for row in self.registry.modules.declarations():
            module = self.registry.modules.get(row['id'])
            if row['enabled'] == (module.id in self.active):
                continue
            self.registry.modules.unregister(module.id)
            if row['enabled']:
                await module.setup()
                self.active.add(module.id)
            else:
                await module.teardown()
                self.active.discard(module.id)
                self.registry.register_module(module, enabled=False)

    def _mount(self, method, path, description):
        async def handler():
            if not self.ready:
                return json_response(dict(status='error', code='ENGINE_STOPPED', message='引擎已停止'), status_code=503)
            task = asyncio.current_task()
            self.tasks.add(task)
            try:
                if method == 'GET':
                    query = dict(request.query.items())
                    if path == 'debug/logs' and query.get('limit', '').isdigit() and len(query['limit']) <= 9:
                        query['limit'] = int(query['limit'])
                    args = {'query': query}
                else:
                    # 解析失败交给统一入参校验；不能把损坏的 JSON 当作空对象执行推演。
                    args = {'body': await request.json(default=None)}
                if path == 'settings/save':
                    async with self.lifecycle:
                        status, data = await self.console.handle(method, 'console/' + path, **args)
                        if status == 200:
                            await self._sync_modules()
                else:
                    status, data = await self.console.handle(method, 'console/' + path, **args)
                if status == 200 and path in ('settings/save', 'clock', 'player/move', 'snapshots/restore'):
                    self.wake.set()
                    if path == 'settings/save':
                        await self._restore_idle()
                if status == 200:
                    stamp = self.clock.now().isoformat()
                    if path == 'debug/logs':
                        return Response(encode_log_page(data, stamp), media_type='application/json')
                    data = dict(status='ok', data=data, server_time_iso=stamp)
                return json_response(data, status_code=status)
            except Exception:
                self._error('api.failure')
                return json_response(dict(status='error', code='INTERNAL_ERROR', message=MESSAGES['INTERNAL_ERROR']), status_code=500)
            finally:
                self.tasks.discard(task)
        self.handlers.add(handler)
        self.context.register_web_api(f'/{PLUGIN}/console/{path}', handler, [method], description or path)

    def _error(self, event, message='宿主操作失败，请检查插件日志', *, trace_id=None):
        trace_id = trace_id or uuid4().hex
        try:
            self.log.log('ERROR', 'assembly', event, message, trace_id=trace_id)
        except Exception:
            # 插件日志不可写时仍须返回固定错误或继续拦截链；宿主日志也只记录固定文案和关联号。
            with suppress(Exception):
                self.logger.error('%s [%s] trace_id=%s', message, event, trace_id)

    async def terminate(self):
        async with self.lifecycle:
            await self._shutdown()

    async def _close_resources(self, closers):
        for close in closers:
            try:
                await close()
            except Exception:
                self.pending_closers.append(close)
                self.logger.error('世界引擎资源关闭失败，将重试释放')

    async def _shutdown(self):
        if self.stopping:
            pending, self.pending_closers = self.pending_closers, []
            await self._close_resources(pending)
            return
        self.stopping, self.ready = True, False
        for task in self.tasks.copy():
            task.cancel()
        if self.tasks:
            await asyncio.wait(self.tasks.copy(), timeout=5)
        # 刚恢复的闲置任务可能在首次运行前被取消，此时协程的 finally 不会执行。
        self.idle.clear()
        routes = self.context.registered_web_apis
        routes[:] = [row for row in routes if row[1] not in self.handlers]
        self.handlers.clear()
        channels = []
        for entry in self.registry.channels.declarations():
            key = entry['channel_type']
            channels.append(self.registry.channels.get(key))
            self.registry.channels.unregister(key)
        closers = [m.teardown for m in reversed(self.modules)] + [c.close for c in channels]
        if self.pool:
            closers.append(self.pool.close)
        if self.db:
            closers.append(self.db.close)
        await self._close_resources(closers)
        # 先让其余资源完成清理，再给失败项一次机会；持续失败的留给下次 terminate。
        if self.pending_closers:
            pending, self.pending_closers = self.pending_closers, []
            await self._close_resources(pending)
        for module in self.modules:
            # 停用卡带只有壳层登记的声明，没有 setup 对应的撤销回调。
            self.registry.modules.unregister(module.id)
        self.active.clear()
        if self.log:
            self.log.close()
