"""控制台协议边界。宿主只需传入短路径、Query 或 JSON，并按返回状态包装响应。"""

import asyncio
from datetime import datetime, timedelta, timezone
from inspect import isawaitable
from math import ceil, isfinite
import json
import re
from time import monotonic
from uuid import uuid4

from aiohttp import ClientError
from pydantic import BaseModel, ValidationError

from . import models
from .assets import AssetError
from .contracts import PLAYER_ID
from .database import DatabaseError
from .logger import LogError, _DiagnosticRecord, _ASSIGN, _BEARER, _MASK, _PREFIX, _PRIVATE_KEY, _PRIVATE_TEXT, _SECRET_KEY


_ABSENT = object()
CLOCK = set('clock_mode speed_multiplier tick_interval_minutes low_power_enabled low_power_idle_hours low_power_multiplier'.split())
SETTINGS = CLOCK | set('debug_mode log_level dry_run_mode quiet_hours_start quiet_hours_end max_proactive_per_day max_images_per_day proactive_cooldown_minutes max_unanswered_proactive chat_idle_summary_minutes model_routes'.split())
# 方法、允许的必填和可选字段；所有路由共用一处入参边界。
ROUTES = {
    'manifest': ('GET', '', ''), 'bootstrap': ('GET', '', ''), 'status': ('GET', '', ''),
    'clock': ('POST', '', ' '.join(CLOCK)), 'player/move': ('POST', 'location_id', ''),
    'settings/save': ('POST', '', 'world_settings player_profile enabled_modules module_settings'),
    'snapshots': ('GET', '', ''), 'snapshots/create': ('POST', 'label', ''),
    'snapshots/restore': ('POST', 'snapshot_id', ''), 'snapshots/delete': ('POST', 'snapshot_id', ''),
    'assets/upload': ('POST', 'filename mime_type data_base64', ''), 'assets/get': ('GET', 'name', ''),
    'debug/channel/test': ('POST', 'character_id', 'binding_index send_handshake'),
    'debug/llm/test': ('POST', 'purpose', ''), 'debug/logs': ('GET', '', 'level module trace_id keyword limit'),
    'debug/logs/export': ('GET', '', ''), 'debug/logs/clear': ('POST', '', 'archive'),
}
MESSAGES = {
    'INVALID_REQUEST': '请求参数无效', 'INVALID_CLOCK_CONFIG': '时钟配置无效', 'INVALID_SETTINGS': '设置无效',
    'LOCATION_NOT_FOUND': '地点不存在', 'SNAPSHOT_NOT_FOUND': '存档不存在', 'AUTO_SNAPSHOT_PROTECTED': '自动存档受保护',
    'TICK_IN_PROGRESS': '世界正在推演中，请稍候片刻再操作', 'INVALID_ASSET': '图片格式或内容无效',
    'INVALID_ASSET_NAME': '素材名称无效', 'ASSET_NOT_FOUND': '素材不存在', 'ASSET_HASH_COLLISION': '素材名称冲突',
    'INVALID_BINDING_INDEX': '请选择启用的通道绑定', 'CHARACTER_NOT_FOUND': '角色不存在', 'INVALID_LLM_PURPOSE': '模型用途未注册',
    'DEBUG_MODE_REQUIRED': '请先在设置中心开启「开发者调试模式」后再执行此操作', 'MODULE_DISABLED': '卡带已停用',
    'SESSION_BINDING_CONFLICT': '会话绑定冲突', 'ROUTE_NOT_FOUND': '接口不存在', 'INTERNAL_ERROR': '服务内部异常，请查看调试日志',
}


class ConsoleError(ValueError):
    def __init__(self, code, status_code=400):
        self.code = code
        self.status_code = status_code


def require(condition, code='INVALID_REQUEST', status=400):
    if not condition:
        raise ConsoleError(code, status)


def pick(row, fields):
    return {key: row[key] for key in fields.split()}


def entity(model, row):
    """旧数据按模型补默认值；只递归投影契约字段，ext 内的业务结构留给脱敏边界。"""
    def project(value):
        if isinstance(value, BaseModel):
            return {key: project(getattr(value, key)) for key in type(value).model_fields}
        if isinstance(value, list):
            return [project(item) for item in value]
        return value
    return project(model.model_validate(row))


def world_dto(row):
    data = entity(models.WorldState, row)
    del data['last_player_activity_at_iso']
    if data['clock_mode'] == 'accelerated':
        data['clock_mode'] = 'scaled'
    return data


def player_dto(row):
    # 内容包尚未导入时，首屏仍提供可编辑的完整空档案。
    return entity(models.PlayerProfile, row or dict.fromkeys(('name', 'identity_title', 'bio', 'home_location_id', 'appearance_hint', 'notes'), ''))


def redact(value, *, binding=False, diagnostics=False):
    if diagnostics and type(value) is _DiagnosticRecord:
        return value
    if isinstance(value, dict):
        public = {}
        for key, item in value.items():
            key = redact(key)
            if key == 'api_key' and binding:
                # 客户端回传此占位符时，数据库按绑定身份匹配，不能用数组下标找旧密钥。
                public[key] = '***已配置***' if item else ''
            elif _SECRET_KEY.fullmatch(key) or _PRIVATE_KEY.fullmatch(key):
                public[key] = _MASK
            elif key == 'channel_bindings' and isinstance(item, list):
                public[key] = [redact(b, binding=True) for b in item]
            elif key != 'traceback' or diagnostics:
                public[key] = redact(item, diagnostics=diagnostics)
        return public
    if isinstance(value, list):
        return [redact(item, diagnostics=diagnostics) for item in value]
    if isinstance(value, str):
        value = _PRIVATE_TEXT.sub(_MASK, value)
        return _PREFIX.sub(_MASK, _BEARER.sub(r'\1' + _MASK, _ASSIGN.sub(lambda m: m[1] + _MASK, value)))
    return value


async def call(fn, *args):
    result = fn(*args)
    return await result if isawaitable(result) else result


def validate_setting(spec, value):
    kind = spec['field_type']
    if value is None:
        return spec['default'] is None
    if kind in ('int', 'float'):
        return (type(value) in ((int,) if kind == 'int' else (float, int)) and isfinite(value)
                and (spec['min_val'] is None or value >= spec['min_val'])
                and (spec['max_val'] is None or value <= spec['max_val']))
    if kind == 'bool':
        return type(value) is bool
    if not isinstance(value, str):
        return False
    if kind == 'time':
        return bool(re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', value))
    return kind != 'select' or value in {o['value'] for o in spec['options']}


class ConsoleService:
    """每个装配实例共享一个服务。可注入枚举回调、墙钟、调度状态与模型诊断回调。

    llm_probe 对接 M2 的 test_purpose(purpose)，由其选择 Provider、探测并登记实际用量。
    clock_status(world, now) 可由调度器提供当下的 tick_running 和巡航派生字段。
    """
    def __init__(self, registry, database, logger, assets, *, providers=tuple, sessions=tuple,
                 llm_probe=None, clock_status=None, now=None, plugin_version='2.0.0'):
        self.registry, self.db, self.logger, self.assets = registry, database, logger, assets
        self.providers, self.sessions, self.llm_probe = providers, sessions, llm_probe
        self.clock_status, self.plugin_version = clock_status, plugin_version
        self.now = now or (lambda: datetime.now(timezone(timedelta(hours=8))))
        self.idle_start = self.now()
        self.settings_lock = asyncio.Lock()

    async def handle(self, method, path, *, query=_ABSENT, body=_ABSENT):
        """返回 (HTTP 状态, data 或错误包)。门禁先于探测、卡带执行、归档和写数据库。"""
        try:
            require(method in ('GET', 'POST') and (body is _ABSENT if method == 'GET' else query is _ABSENT))
            params = query if method == 'GET' else body
            args = {} if params is _ABSENT else params
            require(isinstance(args, dict))
            require(path.startswith('console/'), 'ROUTE_NOT_FOUND', 404)
            name = path[len('console/'):]
            # SQLite 读视图也可能等待正在执行的恢复事务。入口先识别锁冲突，防止等到恢复后补跑。
            scheduled = name in ('mod/director/tick', 'mod/director/prologue', 'snapshots/restore') or (
                name == 'mod/director/god_drop' and args.get('trigger_now') is True)
            if method == 'POST' and scheduled:
                require(not self.db.schedule_lock.locked(), 'TICK_IN_PROGRESS', 409)
            world = entity(models.WorldState, await self.db.get_world_state())
            if name.startswith('debug/'):
                require(world['debug_mode'], 'DEBUG_MODE_REQUIRED', 403)
            if name.startswith('mod/'):
                status, result = await self._module(method, name, args, world)
                if status == 500:
                    # 卡带可显式处理推演失败：真实执行已经按 trace 记账，纯演练只返回诊断。
                    if name.startswith('mod/director/') and result.get('code') == 'INTERNAL_ERROR':
                        return 500, dict(status='error', code='INTERNAL_ERROR', message=MESSAGES['INTERNAL_ERROR'])
                    raise RuntimeError('卡带内部异常')
                if status != 200:
                    return status, dict(status='error', **pick(redact(result), 'code message'))
                return status, redact(result)
            require(name in ROUTES and ROUTES[name][0] == method, 'ROUTE_NOT_FOUND', 404)
            _, required, optional = ROUTES[name]
            code = {'clock':'INVALID_CLOCK_CONFIG', 'settings/save':'INVALID_SETTINGS', 'assets/upload':'INVALID_ASSET', 'assets/get':'INVALID_ASSET_NAME'}.get(name, 'INVALID_REQUEST')
            require(set(required.split()) <= args.keys() <= set((required + ' ' + optional).split()), code)
            require(all(value is not None for value in args.values()), code)
            require(all(isinstance(args[k], str) and args[k].strip() for k in required.split()), code)
            data = await self._core(name, args, world)
            if name == 'assets/get':
                # data_url 是经 M1.4 校验并按完整哈希确认的图片字节。文本掩码不能改写 Base64。
                return 200, pick(data, 'filename mime_type content_hash size_bytes data_url')
            return 200, redact(data, diagnostics=name.startswith('debug/logs'))
        except (AssetError, DatabaseError, LogError, ConsoleError) as exc:
            status, code = exc.status_code, exc.code
        except Exception:
            status, code = 500, 'INTERNAL_ERROR'
        if status == 500:
            code = 'INTERNAL_ERROR'
            # 不记录请求、异常字符串或上游报文；关联 ID 供宿主定位单次失败。
            try:
                route = path.removeprefix('console/') if isinstance(path, str) else ''
                self.logger.log('ERROR', 'console', 'console.error', MESSAGES[code],
                                detail={'route': route if route in ROUTES else '卡带接口'}, trace_id=uuid4().hex)
            except Exception:
                pass
        return status, dict(status='error', code=code, message=MESSAGES.get(code, '操作失败，请检查当前世界状态'))

    async def _module(self, method, name, args, world):
        for module in self.registry.modules.declarations():
            prefix = 'mod/' + module['route_namespace'] + '/'
            if not name.startswith(prefix):
                continue
            for route in self.registry.modules.get(module['id']).web_routes():
                if route.method != method or prefix + route.path != name:
                    continue
                require(module['enabled'] and world['enabled_modules'].get(module['id'], True), 'MODULE_DISABLED', 409)
                privileged = route.require_debug
                if name == 'mod/director/tick':
                    require(all(type(v) is bool for v in args.values()) and args.keys() <= {'dry_run', 'force_proactive'})
                    privileged |= any(args.values())
                if name == 'mod/director/prologue':
                    privileged |= args.get('action') == 'reset'
                require(not privileged or world['debug_mode'], 'DEBUG_MODE_REQUIRED', 403)
                return await route.handler(args if method == 'GET' else {}, args if method == 'POST' else {})
        raise ConsoleError('ROUTE_NOT_FOUND', 404)

    def _manifest(self, world):
        result = self.registry.manifest()
        for mod in result['modules']:
            mod['enabled'] = mod['enabled'] and world['enabled_modules'].get(mod['id'], True)
        return result

    async def _clock(self, world, now):
        if self.clock_status:
            return pick(await call(self.clock_status, world, now), 'tick_running low_power_mode effective_tick_interval_minutes')
        last = world.get('last_player_activity_at_iso')
        idle = now - (datetime.fromisoformat(last) if last else self.idle_start)
        low = world['low_power_enabled'] and idle.total_seconds()/3600 >= world['low_power_idle_hours']
        interval = world['tick_interval_minutes']
        return dict(tick_running=self.db.schedule_lock.locked(), low_power_mode=low,
                    effective_tick_interval_minutes=min(1440, ceil(interval * world['low_power_multiplier'])) if low else interval)

    def _error_count(self):
        # 只对外暴露错误总数；日志明细仍受服务入口的统一门禁保护。
        return self.logger.query(debug_mode=True, limit=1)['recent_error_count']

    async def _bootstrap(self, world):
        async def rows(table, model):
            return [entity(model, item) for item in await self.db.list_entities(table)]
        regions = await rows('regions', models.RegionPack)
        characters = await rows('characters', models.CharacterProfile)
        bound = {(b['channel_type'], b['bound_session_umo']): c['id'] for c in characters for b in c['channel_bindings'] if b['enabled'] and b['bound_session_umo']}
        sessions = [pick(s, 'session_umo channel_type label') for s in await call(self.sessions)]
        for session in sessions:
            session['bound_character_id'] = bound.get((session['channel_type'], session['session_umo']))
        todos = [t for t in await rows('todos', models.PlayerTodo) if t['status'] == 'pending']
        drafts = await self.db.list_entities('compiler_drafts')
        return dict(world_state=world_dto(world), player_profile=player_dto(await self.db.get_entity('player_profile', PLAYER_ID)),
                    regions=regions, locations=[n for r in regions for n in r['locations']], characters=characters,
                    relations=await rows('relations', models.RelationEdge), active_arcs=[a for a in await rows('story_arcs', models.StoryArc) if a['status'] == 'active'],
                    pending_todos=todos, available_providers=[pick(p, 'id label driver_type') for p in await call(self.providers)], available_sessions=sessions,
                    badges=dict(pending_drafts=sum(d['status'] == 'pending' for d in drafts), pending_todos=len(todos), recent_errors=self._error_count()),
                    llm_usage_today=await self.db.get_llm_usage_today(self.now()))

    async def _core(self, name, args, world):
        if name == 'manifest':
            return self._manifest(world)
        if name == 'bootstrap':
            return await self._bootstrap(world)
        if name == 'status':
            now = self.now()
            events = await self.db.query_recent_events(1)
            return (pick(world, 'tick_count debug_mode world_time_iso global_weather') | await self._clock(world, now)
                    | dict(latest_event_id=events[0]['id'] if events else None, recent_error_count=self._error_count(),
                           today_proactive_count=await self.db.count_proactive_today('text', now), today_image_count=await self.db.count_proactive_today('image', now),
                           llm_usage_today=await self.db.get_llm_usage_today(now)))
        if name in ('clock', 'settings/save'):
            async with self.settings_lock:
                result = await self._settings({'world_settings': args} if name == 'clock' else args)
            return pick(result, 'world_state') if name == 'clock' else result
        if name == 'player/move':
            result = await self.db.move_player(args['location_id'])
            # 移动成功即为显式玩家活动；只更新现实时间，不改暂停状态或世界倍率。
            await self.db.update_world_state(last_player_activity_at_iso=self.now().isoformat())
            return dict(world_state=world_dto(result['world_state']), present_characters=[
                pick(c, 'id name title active_tier current_location_id mood resonance_stability current_activity') | {'visual': pick(c['visual'], 'avatar_url halo_mode')}
                for c in result['present_characters']])
        if name == 'snapshots':
            items = await self.db.list_snapshots()
            items.sort(key=lambda s: (datetime.fromisoformat(s['created_at_iso']), s['id']), reverse=True)
            return {'items': items}
        if name == 'snapshots/create':
            return {'snapshot': await self.db.create_snapshot(args['label'])}
        if name == 'snapshots/restore':
            return await self.db.rollback_snapshot(args['snapshot_id'])
        if name == 'snapshots/delete':
            return await self.db.delete_snapshot(args['snapshot_id'])
        if name.startswith('assets/'):
            fn = self.assets.upload_asset if name == 'assets/upload' else self.assets.get_asset
            return await asyncio.to_thread(fn, **args)
        if name == 'debug/channel/test':
            return await self._channel(args)
        if name == 'debug/llm/test':
            return await self._llm(args['purpose'], world)
        if name == 'debug/logs':
            require(all(type(v) is str or k == 'limit' and type(v) is int for k, v in args.items()))
            return self.logger.query(debug_mode=True, **args)
        if name == 'debug/logs/clear':
            return await asyncio.to_thread(self.logger.clear, debug_mode=True, **args)
        clock = await self._clock(world, self.now())
        result = self.logger.export_diagnostic_pack(world_state=models.WorldState.model_validate(world), plugin_version=self.plugin_version,
                    enabled_modules=[m['id'] for m in self._manifest(world)['modules'] if m['enabled']], **pick(clock, 'low_power_mode effective_tick_interval_minutes'))
        if result['world_state_summary']['clock_mode'] == 'accelerated':
            result['world_state_summary']['clock_mode'] = 'scaled'
        return result

    async def _settings(self, args):
        require(all(isinstance(v, dict) for v in args.values()), 'INVALID_SETTINGS')
        try:
            json.dumps(args, allow_nan=False)
        except (TypeError, ValueError):
            for key in CLOCK & args.get('world_settings', {}).keys():
                value = args['world_settings'][key]
                require(type(value) is not float or isfinite(value), 'INVALID_CLOCK_CONFIG')
            raise ConsoleError('INVALID_SETTINGS') from None
        world = entity(models.WorldState, await self.db.get_world_state())
        patch = dict(args.get('world_settings', {}))
        require(patch.keys() <= SETTINGS, 'INVALID_SETTINGS')
        clock = {k:v for k,v in patch.items() if k in CLOCK}
        mode = clock.get('clock_mode', 'scaled' if world['clock_mode'] == 'accelerated' else world['clock_mode'])
        require(mode in ('realtime', 'scaled', 'paused'), 'INVALID_CLOCK_CONFIG')
        if mode == 'realtime':
            require(clock.get('speed_multiplier', 1) == 1, 'INVALID_CLOCK_CONFIG')
            if 'clock_mode' in clock:
                patch.setdefault('speed_multiplier', 1.0)
        if mode == 'scaled' and 'clock_mode' in clock:
            patch['clock_mode'] = 'accelerated'
        try:
            models.WorldState.model_validate(world | {k:patch[k] for k in CLOCK & patch.keys()}, strict=True)
        except ValidationError:
            raise ConsoleError('INVALID_CLOCK_CONFIG') from None
        require(patch.get('dry_run_mode') is not True or patch.get('debug_mode', world['debug_mode']) is True, 'DEBUG_MODE_REQUIRED', 403)
        manifest = self._manifest(world)
        if 'model_routes' in patch:
            routes = patch['model_routes']
            require(isinstance(routes, dict) and routes.keys() <= {p['key'] for p in manifest['llm_purposes']}, 'INVALID_SETTINGS')
            ids = {p['id'] for p in await call(self.providers)} | {''}
            require(all(isinstance(v, str) and v in ids for v in routes.values()), 'INVALID_SETTINGS')
            patch['model_routes'] = world['model_routes'] | routes
        modules = {m['id']:m for m in manifest['modules']}
        enabled = args.get('enabled_modules', {})
        require(enabled.keys() <= modules.keys() and all(type(v) is bool for v in enabled.values()), 'INVALID_SETTINGS')
        if enabled:
            patch['enabled_modules'] = world['enabled_modules'] | enabled
        settings = args.get('module_settings', {})
        require(settings.keys() <= modules.keys(), 'INVALID_SETTINGS')
        if settings:
            merged = dict(world['module_settings'])
            for key, values in settings.items():
                fields = {f['key']:f for f in modules[key]['settings_schema']}
                require(isinstance(values, dict) and values.keys() <= fields.keys() and all(validate_setting(fields[k], v) for k,v in values.items()), 'INVALID_SETTINGS')
                merged[key] = merged.get(key, {}) | values
            patch['module_settings'] = merged
        profile = args.get('player_profile', {})
        require(profile.keys() <= models.PlayerProfile.model_fields.keys() - {'id'}, 'INVALID_SETTINGS')
        try:
            models.WorldState.model_validate(world | patch, strict=True)
            if profile:
                old = await self.db.get_entity('player_profile', PLAYER_ID)
                merged = player_dto(old) | profile
                models.PlayerProfile.model_validate(merged, strict=True)
                if old is None:
                    profile = merged
        except ValidationError:
            raise ConsoleError('INVALID_SETTINGS') from None
        # 所有组校验完成后，只交给数据库一次。家园存在性校验和两行写入在同一事务中。
        if patch or profile:
            patch['last_player_activity_at_iso'] = self.now().isoformat()
        result = await self.db.save_settings(patch, profile)
        stored = result['world_state']
        self.logger.set_log_level(stored['log_level'])
        for key, value in enabled.items():
            self.registry.modules.set_enabled(key, value)
        return dict(world_state=world_dto(stored), player_profile=player_dto(result['player_profile']), **pick(stored, 'enabled_modules module_settings'))

    async def _channel(self, args):
        require(type(args.get('send_handshake', False)) is bool and type(args.get('binding_index', 0)) is int)
        character = await self.db.get_entity('characters', args['character_id'])
        require(character is not None, 'CHARACTER_NOT_FOUND', 404)
        bindings = [models.ChannelBinding.model_validate(b) for b in character['channel_bindings']]
        enabled = [b for b in bindings if b.enabled]
        if 'binding_index' in args:
            index = args['binding_index']
            require(0 <= index < len(bindings) and bindings[index].enabled, 'INVALID_BINDING_INDEX')
            binding = bindings[index]
        else:
            require(enabled, 'INVALID_BINDING_INDEX')
            binding = next((b for b in enabled if b.is_primary), enabled[0])
        if not any(c['enabled'] and c['channel_type'] == binding.channel_type for c in self.registry.channels.declarations()):
            return dict(ok=False, latency_ms=0, detail_zh='通道不可用')
        adapter = self.registry.channels.get(binding.channel_type)
        start = monotonic()
        try:
            ok = await adapter.health_check(binding)
            if ok and args.get('send_handshake'):
                ok = await adapter.send_test_handshake(binding)
        except (ClientError, OSError, ValueError, asyncio.TimeoutError):
            ok = False
        return dict(ok=bool(ok), latency_ms=int(1000*(monotonic()-start)), detail_zh='通道可用' if ok else '通道探测失败')

    async def _llm(self, purpose, world):
        require(purpose in {p['key'] for p in self._manifest(world)['llm_purposes']}, 'INVALID_LLM_PURPOSE')
        provider = world['model_routes'].get(purpose, '')
        failed = dict(ok=False, provider_id='', latency_ms=0, sample_preview='', detail_zh='模型不可用')
        if self.llm_probe is None:
            return failed
        start = monotonic()
        try:
            result = await call(self.llm_probe, purpose)
        except (ClientError, OSError, ValueError, asyncio.TimeoutError):
            return failed | dict(provider_id=provider, latency_ms=int(1000*(monotonic()-start)), detail_zh='模型探测失败')
        data = pick(result, 'ok provider_id latency_ms sample_preview detail_zh')
        if result.get('usage') is not None:
            data['usage'] = pick(result['usage'], 'prompt_tokens completion_tokens total_tokens')
        return data
