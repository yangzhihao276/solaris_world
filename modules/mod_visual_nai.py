"""NAI 配图卡带。生成插件、会话管理器和发送通道均由宿主借给本模块。"""

import asyncio
import inspect
import json
import os
import re
from datetime import date
from pathlib import Path

if '.' in __package__:
    from ..kernel.assets import _format as image_format
    from ..kernel.clock import WorldClock
    from ..kernel.contracts import EventNames, RouteSpec, TargetBindingRef, WorldMediaRequestedPayload
    from ..kernel.logger import _text as redact
    from ..kernel.models import ChannelBinding
    from .base import WorldModule
else:
    from kernel.assets import _format as image_format
    from kernel.clock import WorldClock
    from kernel.contracts import EventNames, RouteSpec, TargetBindingRef, WorldMediaRequestedPayload
    from kernel.logger import _text as redact
    from kernel.models import ChannelBinding
    from modules.base import WorldModule


class MediaDecision(Exception):
    """只携带本模块定义的中文原因，避免将上游异常、路径或授权信息送进日志。"""

    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status


def _tag(cache_path, visual):
    explicit = visual['danbooru_tag'].strip()
    hint = visual['danbooru_name_hint'].strip()
    fallback = explicit or hint
    try:
        with cache_path.open(encoding='utf-8-sig') as stream:
            entries = json.load(stream)
    except (OSError, ValueError):
        return fallback

    # 接受按查询词索引的缓存和记录数组。先精确匹配显式标签，再查名称，
    # 不模糊匹配短名字，以免误用另一个角色的外貌。未收录时仍使用角色档案。
    def norm(text):
        return ' '.join(text.replace('_', ' ').casefold().split())

    if isinstance(entries, dict):
        for container in ('entries', 'items', 'cache', 'characters', 'data'):
            if isinstance(entries.get(container), (dict, list)):
                entries = entries[container]
                break
    rows = entries.items() if isinstance(entries, dict) else enumerate(entries if isinstance(entries, list) else [])
    lookup = {}
    for key, row in rows:
        if isinstance(row, str):
            tag, names = row, [key]
        elif isinstance(row, dict):
            tag = row.get('danbooru_tag') or row.get('tag') or row.get('tag_name') or row.get('name')
            names = [key, row.get('name'), row.get('name_zh'), row.get('danbooru_name_hint')]
            if isinstance(row.get('aliases'), list):
                names.extend(row['aliases'])
        else:
            continue
        if isinstance(tag, str) and tag.strip():
            for name in [tag, *names]:
                if isinstance(name, str) and name.strip():
                    lookup.setdefault(norm(name), tag.strip())
    return lookup.get(norm(explicit)) or lookup.get(norm(hint)) or fallback


class VisualNaiModule(WorldModule):
    id = 'mod_visual_nai'
    route_namespace = 'visual_nai'
    name = 'NAI 视觉配图'
    description = '结合角色现况生成现场照片并投递到锁定会话'

    def __init__(self, db, registry, *, bus=None, logger, clock=None, generate_one=None,
                 write_pair=None, conversation_mgr=None, danbooru_cache_path=None, astrbot_data_dir=None, style=None, size=None):
        super().__init__()
        self.db, self.registry = db, registry
        self.bus, self.logger = bus or db.event_bus, logger
        self.clock = clock or WorldClock()
        self.generate_one, self.write_pair = generate_one, write_pair
        self.conversation_mgr = conversation_mgr
        self.style, self.size = style, size
        # 安装位置为 data/plugins/<本插件>/modules/本文件；覆盖路径可以单独注入。
        root = Path(astrbot_data_dir or os.environ.get('ASTRBOT_DATA_DIR') or Path(__file__).resolve().parents[3])
        self.cache_path = Path(danbooru_cache_path) if danbooru_cache_path else root / 'plugin_data' / 'astrbot_plugin_danbooru_lookup' / 'cache.json'
        self._delivery_lock = asyncio.Lock()
        self._subscribed = False
        self._registered = False

    async def setup(self):
        if self._registered:
            return
        try:
            self.registry.register_module(self)
            self.cleanup.callback(self.registry.modules.unregister, self.id)
            self.registry.register_media_provider('nai_image', self, label=self.name, desc=self.description, media_types=['image'])
            self._registered = True
            self.cleanup.callback(self.registry.media_providers.unregister, 'nai_image')
            self.register_routes(self.bus)
        except BaseException:
            await self.teardown()
            raise

    def register_routes(self, bus):
        if not self._subscribed:
            handler = bus.on(EventNames.WORLD_MEDIA_REQUESTED, self.deliver)
            self.cleanup.callback(bus.off, EventNames.WORLD_MEDIA_REQUESTED, handler)
            self._subscribed = True

    async def teardown(self):
        await super().teardown()
        self._registered = self._subscribed = False
        # 宿主可在回调等待生成时卸载；等待本次发送决策收尾后才归还借用资源。
        async with self._delivery_lock:
            pass

    async def close(self):
        await self.teardown()

    async def _scene(self, request, char, world):
        visual = char['visual']
        node = await self.db.get_entity('locations', char['current_location_id']) or {}
        location = node.get('name') or char['current_location_id']
        weather = node.get('current_weather') or world['global_weather']
        tag = await asyncio.to_thread(_tag, self.cache_path, visual)
        outfit = visual['current_outfit'] or visual['default_outfit']
        outfit = visual['wardrobe'].get(outfit, outfit)
        halo = {'none': 'no halo', 'always': 'visible halo', 'subtle_reactive': 'faint reactive halo'}.get(visual['halo_mode'], visual['halo_mode'])
        brief = ' '.join((request.scene_hint.strip() or location).split())[:160]
        prompt = ', '.join(filter(None, (tag, visual['signature_traits'], outfit, halo, location, weather, request.scene_hint)))
        return prompt, brief

    async def _image(self, prompt):
        if self.generate_one is None:
            raise MediaDecision('failed', 'NAI 生图插件未启用')
        candidates = dict(prompt=prompt, style=self.style, size=self.size, apply_outfit=False)
        try:
            sig = inspect.signature(self.generate_one)
            variadic = any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values())
            kwargs = {}
            for key, value in candidates.items():
                p = sig.parameters.get(key)
                if p is None and not variadic:
                    continue
                if p and p.kind not in (p.KEYWORD_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_KEYWORD):
                    continue
                # 未配置画风和尺寸时保留插件的默认值。
                if value is None and p and p.default is not p.empty:
                    continue
                kwargs[key] = value
            if 'prompt' not in kwargs:
                raise TypeError
            sig.bind(**kwargs)
        except Exception:
            # 描述符或包装器也可能在读取 __signature__ 时失败；此时不能试调用。
            raise MediaDecision('failed', 'NAI 生成接口签名不兼容') from None
        try:
            reply = await self.generate_one(**kwargs)
        except TypeError:
            raise MediaDecision('failed', 'NAI 生成接口调用类型错误') from None
        except Exception:
            raise MediaDecision('failed', 'NAI 生成运行失败') from None
        # 宿主可能返回图片本身，或 (图片, 说明)。说明可能含原始请求，绝不透传。
        if isinstance(reply, tuple) and len(reply) == 2:
            reply = reply[0]
        if reply is None:
            raise MediaDecision('failed', 'NAI 未生成图片')
        if isinstance(reply, (str, Path)):
            try:
                reply = await asyncio.to_thread(Path(reply).read_bytes)
            except (OSError, ValueError):
                raise MediaDecision('failed', 'NAI 归档图片读取失败') from None
        if not isinstance(reply, bytes) or not image_format(reply):
            raise MediaDecision('failed', 'NAI 返回的图片格式无效')
        return reply

    async def generate(self, request: WorldMediaRequestedPayload) -> bytes:
        """媒体插槽仅负责生成；事件入口负责配额、发送及会话回写。"""
        world = await self.db.get_world_state()
        if request.media_type != 'image' or request.dry_run or world['dry_run_mode']:
            raise MediaDecision('skipped', '当前请求无需生成图片')
        char = await self.db.get_entity('characters', request.character_id)
        if not char:
            raise MediaDecision('skipped', '角色不存在')
        prompt, _ = await self._scene(request, char, world)
        return await self._image(prompt)

    def _target(self, char, channel, index, ref):
        channels = self.registry.channels.declarations()
        if not (any(c['channel_type'] == channel and c['enabled'] and c['supports_image'] for c in channels)
                and callable(getattr(self.registry.channels.get(channel), 'send_image', None))):
            raise MediaDecision('skipped', '目标通道未启用或不支持发图')
        bindings = (char or {}).get('channel_bindings', [])
        indices = [index] if index is not None else sorted(range(len(bindings)), key=lambda i: not bindings[i]['is_primary'])
        for i in indices:
            if not 0 <= i < len(bindings):
                break
            b = ChannelBinding.model_validate(bindings[i])
            if not (b.enabled and b.channel_type == channel and b.target_id.strip() and b.bound_session_umo.strip()):
                continue
            if channel == 'vocechat_dm' and not (b.api_key.strip() and b.target_id.isascii() and b.target_id.isdecimal()):
                continue
            identity = TargetBindingRef(**b.model_dump(include=set(TargetBindingRef.model_fields)))
            if ref is None or ref == identity:
                return i, identity, b
        raise MediaDecision('skipped', '目标绑定已失效或身份不匹配')

    async def _check_quota(self, world):
        if await self.db.count_proactive_today('image', now=self.clock.now()) >= world['max_images_per_day']:
            raise MediaDecision('skipped', '现实日全局发图配额已用尽')

    async def deliver(self, request: WorldMediaRequestedPayload):
        if request.media_type != 'image':
            return
        # 对所有角色串行结算全局图片配额；不持有导演调度锁或数据库事务等待网络。
        async with self._delivery_lock:
            if request.target_binding_ref and not request.dry_run and await self.db.already_delivered(request.character_id, request.event_id, 'image'):
                return dict(status='skipped', reason='此事件的图片已经送达')
            world = await self.db.get_world_state()
            dry = request.dry_run or world['dry_run_mode']
            brief = ''
            try:
                char = await self.db.get_entity('characters', request.character_id)
                if not char:
                    raise MediaDecision('skipped', '角色不存在')
                prompt, brief = await self._scene(request, char, world)
                await self._check_quota(world)
                index, ref, _ = self._target(char, request.channel_type, request.target_binding_index, request.target_binding_ref)
                if dry:
                    return dict(status='dry_run', scene_hint_preview=redact(brief), reason='只读预览')
                image = await self._image(prompt)
                # 跨越生成回调后重新验证。允许同身份轮换密钥，禁止重新选择主绑定。
                world = await self.db.get_world_state()
                if world['dry_run_mode']:
                    return dict(status='dry_run', scene_hint_preview=redact(brief), reason='只读预览')
                await self._check_quota(world)
                char = await self.db.get_entity('characters', request.character_id)
                _, _, binding = self._target(char, request.channel_type, index, ref)
                adapter = self.registry.channels.get(request.channel_type)
                caption = request.caption_hint.strip() or f'这是我拍到的现场：{brief.rstrip("。！？")}。'
                try:
                    sent = await adapter.send_image(binding, image, 'scene.' + image_format(image), caption)
                except Exception:
                    sent = False
                if not sent:
                    raise MediaDecision('failed', '目标通道未能送达图片')
                status, reason = 'sent', '图片已送达'
            except MediaDecision as exc:
                status, reason = exc.status, str(exc)
            if dry:
                return dict(status='dry_run', reason=reason, scene_hint_preview=redact(brief))
            pair = None
            if status == 'sent':
                anchor = f"[系统情境：{char['name']}发来一张现场照片：{brief}]"
                pair = (binding.bound_session_umo, anchor, caption)
            # 通道确认后，即使宿主取消此次事件，也先完成账本与成对回写再释放配额锁。
            task = asyncio.create_task(self._record(request, status, reason, brief, self.clock.now(), pair))
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise
            return dict(status=status, reason=reason)

    async def _record(self, request, status, reason, brief, when, pair):
        trace = redact(request.trace_id)
        preview = redact(brief)[:120]
        row = await self.db.record_proactive_log(
            redact(request.character_id), kind='image', status=status, event_id=redact(request.event_id),
            trace_id=trace, sent_at_iso=when, reason=reason, summary=preview)
        fallback = '' if status == 'sent' else reason
        await self.db.set_module_kv(self.id, str(row), dict(scene_hint_preview=preview, fallback_reason=fallback))
        self.logger.log('INFO' if status == 'sent' else 'WARNING', self.id, 'image.delivery', reason,
                        trace_id=trace, detail=dict(status=status, log_id=row))
        if pair is None:
            return
        try:
            if self.write_pair is not None:
                await self.write_pair(*pair)
            else:
                umo, anchor, caption = pair
                mgr = self.conversation_mgr
                cid = await mgr.get_curr_conversation_id(umo) or await mgr.new_conversation(umo)
                await mgr.add_message_pair(umo, cid, anchor, caption)
        except Exception:
            self.logger.log('WARNING', self.id, 'image.context_failed', '图片已送达，会话成对回写失败', trace_id=trace)

    async def _logs(self, params, body):
        try:
            if params.keys() - {'status', 'character_id', 'wall_date', 'page', 'page_size'}:
                raise ValueError
            filters = {k: params[k] for k in ('status', 'wall_date', 'character_id') if k in params}
            if not all(isinstance(v, str) for v in filters.values()):
                raise ValueError
            if 'status' in filters and filters['status'] not in ('sent', 'skipped', 'failed', 'dry_run'):
                raise ValueError
            if 'wall_date' in filters and date.fromisoformat(filters['wall_date']).isoformat() != filters['wall_date']:
                raise ValueError
            def positive(key, default):
                value = str(params.get(key, default))
                if not re.fullmatch(r'[0-9]+', value) or int(value) < 1:
                    raise ValueError
                return int(value)
            page, size = positive('page', 1), positive('page_size', 20)
            if size > 100:
                raise ValueError
        except ValueError:
            return 400, dict(code='INVALID_REQUEST', message='查询状态、日期或分页参数无效')
        rows = await self.db.query_proactive_logs(kind='image', **filters)
        items = []
        for row in rows[(page - 1) * size:page * size]:
            meta = await self.db.get_module_kv(self.id, str(row['id'])) or {}
            item = {k: redact(v) if isinstance(v, str) else v for k, v in row.items()}
            item.update(is_dry_run=bool(row['is_dry_run']), answered=bool(row['answered']),
                        scene_hint_preview=redact(meta.get('scene_hint_preview', ''))[:120],
                        fallback_reason=redact(meta.get('fallback_reason', row['reason'] if row['status'] in ('failed', 'skipped') else '')))
            items.append(item)
        return 200, dict(items=items, total=len(rows))

    def web_routes(self):
        return [RouteSpec(method='GET', path='logs', handler=self._logs, description='查询生图投递与降级记录')]
