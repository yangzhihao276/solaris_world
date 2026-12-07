"""NAI 生图卡带。宿主负责注入插件和会话管理器，通道负责实际投递。"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
from collections.abc import Callable, Iterator
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

from .base import WorldModule

if "." in __package__:
    from ..kernel.channels.base import resolve_target_binding, select_target_binding
    from ..kernel.contracts import (
        ChannelAdapter, EventNames, GeneratedMedia, JsonObject, LoggerProtocol, RouteSpec,
        TargetBindingRef, WorldMediaRequestedPayload,
    )
    from ..kernel.database import DatabaseError, WorldDatabase
    from ..kernel.event_bus import EventBus
    from ..kernel.logger import redact_secrets
    from ..kernel.models import CharacterProfile, SettingFieldSpec, VisualProfile, WorldState
    from ..kernel.registry import Registry
else:
    from kernel.channels.base import resolve_target_binding, select_target_binding
    from kernel.contracts import (
        ChannelAdapter, EventNames, GeneratedMedia, JsonObject, LoggerProtocol, RouteSpec,
        TargetBindingRef, WorldMediaRequestedPayload,
    )
    from kernel.database import DatabaseError, WorldDatabase
    from kernel.event_bus import EventBus
    from kernel.logger import redact_secrets
    from kernel.models import CharacterProfile, SettingFieldSpec, VisualProfile, WorldState
    from kernel.registry import Registry


_WALL_TZ = timezone(timedelta(hours=8))
_CACHE_KEY = "danbooru_cache_path"
_CACHE_FILE = Path("astrbot_plugin_danbooru_lookup") / "cache.json"
_MAX_CACHE_BYTES = 4 * 1024 * 1024
_LOG_FIELDS = (
    "id", "character_id", "event_id", "kind", "status", "reason", "summary",
    "sent_at_iso", "wall_date", "is_dry_run", "answered", "trace_id",
)
_LOG_QUERY_FIELDS = {"character_id", "status", "wall_date", "page", "page_size"}
_WEATHER_PROMPTS = {
    "clear": "clear sky",
    "cloudy": "cloudy sky",
    "rain": "rain, wet surroundings",
    "retroact_rain": "retroact rain, luminous raindrops",
    "tacet_storm": "tacet storm, turbulent sky",
}

# 独立的标准错误诊断出口，避免把演练或未送达图片交给宿主的持久日志处理器。
# 该 logger 不挂在根 logger 下，警告由标准库的终端兜底处理器显示。
_transient_log = logging.Logger(__name__)


class _ConversationManager(Protocol):
    """借用的 AstrBot 会话接口，入参使用 OpenAI 消息字典。"""

    async def get_curr_conversation_id(self, unified_msg_origin: str) -> str | None: ...

    async def new_conversation(self, unified_msg_origin: str) -> str: ...

    async def add_message_pair(
        self, cid: str, user_message: dict[str, str], assistant_message: dict[str, str],
    ) -> None: ...


def _wall_now() -> datetime:
    return datetime.now(_WALL_TZ)


def _preview(text: str, limit: int = 120) -> str:
    """先整段脱敏再压缩、截断，避免截断位置破坏凭据识别。"""
    cleaned = " ".join(redact_secrets(text).split())
    return cleaned if len(cleaned) <= limit else cleaned[:limit - 1] + "…"


def _tag_key(value: str) -> str:
    """索引检索名统一空格、下划线和大小写，保留原标签供 NAI 使用。"""
    return " ".join(value.replace("_", " ").casefold().split())


def _cache_entries(data: object) -> Iterator[tuple[str, JsonObject]]:
    """读取命名映射、条目列表及其常见外层包装，忽略非标签数据。"""
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                yield "", item
    elif isinstance(data, dict):
        for name, value in data.items():
            if name in {"entries", "characters", "tags", "data", "cache"} and isinstance(value, (list, dict)):
                yield from _cache_entries(value)
            elif isinstance(value, str):
                yield name, {"tag": value}
            elif isinstance(value, dict):
                yield name, value


def _read_character_tag(path: Path, visual: VisualProfile) -> str:
    """每次只读打开缓存，损坏或缺失时沿用角色档案中的标签或检索名。"""
    configured = visual.danbooru_tag.strip()
    hint = visual.danbooru_name_hint.strip()
    fallback = configured or hint
    if not fallback:
        return ""
    try:
        with path.open("rb") as cache:
            data = cache.read(_MAX_CACHE_BYTES + 1)
        if len(data) > _MAX_CACHE_BYTES:
            return fallback
        entries = json.loads(data)
        by_hint = ""
        for name, item in _cache_entries(entries):
            tag = next((
                item[key].strip() for key in ("danbooru_tag", "tag", "danbooru_name", "danbooru")
                if isinstance(item.get(key), str) and item[key].strip()
            ), "")
            if not tag:
                continue
            if configured and _tag_key(tag) == _tag_key(configured):
                return tag
            aliases = item.get("aliases")
            names = [name, tag, item.get("name"), item.get("name_zh"), item.get("name_cn"), item.get("query")]
            if isinstance(aliases, list):
                names.extend(aliases)
            keys = {_tag_key(value) for value in names if isinstance(value, str) and value.strip()}
            if hint and not by_hint and _tag_key(hint) in keys:
                by_hint = tag
        # 显式档案标签优先，中文检索名仅在未配置标签时决定匹配条目。
        return configured or by_hint or hint
    except (OSError, ValueError, RecursionError):
        return fallback


def _normalize_media(result: object) -> GeneratedMedia | None:
    """接受宿主返回的图片字节或内核媒体对象，给通道一个安全的本地文件名。"""
    if isinstance(result, tuple) and len(result) == 2:
        result = result[0]
    if isinstance(result, GeneratedMedia):
        content, mime_type = result.content, result.mime_type
    elif isinstance(result, bytes):
        content = result
        if content.startswith(b"\xff\xd8\xff"):
            mime_type = "image/jpeg"
        elif content.startswith(b"RIFF") and content[8:12] == b"WEBP":
            mime_type = "image/webp"
        else:
            mime_type = "image/png"  # 宿主 NAI 插件默认输出 PNG。
    else:
        return None
    extension = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}.get(mime_type)
    if not isinstance(content, bytes) or not content or extension is None:
        return None
    return GeneratedMedia(content=content, filename=f"nai-image.{extension}", mime_type=mime_type)


class VisualNaiModule(WorldModule):
    """构造时借用内核服务、NAI 插件实例或生成回调，以及宿主会话管理器。"""

    id = "mod_visual_nai"
    name = "NAI 视觉"
    description = "只读查找角色标签，生成与当前世界场景相符的配图"
    route_namespace = "visual_nai"
    provider_id = "nai_image"
    label = "NAI 生图"
    desc = description
    media_types = ["image"]

    def __init__(
        self,
        db: WorldDatabase,
        registry: Registry,
        bus: EventBus,
        *,
        nai_generator: object | None = None,
        conversation_mgr: _ConversationManager | None = None,
        logger: LoggerProtocol | None = None,
        now: Callable[[], datetime] = _wall_now,
        danbooru_cache_path: str | Path | None = None,
        style: str | None = None,
        size: str | None = None,
    ) -> None:
        super().__init__()
        self._db = db
        self._registry = registry
        self._bus = bus
        self._nai_generator = nai_generator
        self._conversation_mgr = conversation_mgr
        self._logger = logger
        self._now = now
        self._style = style
        self._size = size
        # 数据库目录为 <AstrBot 数据根>/plugin_data/<本插件>。注入值可复用
        # 薄壳启动配置，运行时 module_settings 优先于启动配置。
        plugin_data = db.db_path.parent.parent
        self._default_cache_path = plugin_data / _CACHE_FILE
        self._startup_cache_path = Path(danbooru_cache_path) if danbooru_cache_path else None
        self._active = False
        self._delivery_lock = asyncio.Lock()

    async def setup(self) -> None:
        """登记卡带、媒体插槽和总线订阅，部分启动失败时逆序清理。"""
        if self._active:
            return
        if self._teardown_task is not None:
            raise RuntimeError("已卸载的视觉卡带须重新实例化")
        try:
            # 宿主可预先登记同一实例并设定启停状态。
            if self._registry.get_module(self.id) is not self:
                self._registry.register_module(self)
            self._add_cleanup(self._unregister_module)
            self._registry.register_media_provider(self)
            self._add_cleanup(self._unregister_provider)
            unsubscribe = self._bus.on(EventNames.WORLD_MEDIA_REQUESTED, self._on_media_requested)
            self._add_cleanup(unsubscribe)
        except BaseException:
            await self.teardown()
            raise
        self._active = True

    def _unregister_module(self) -> None:
        if self._registry.get_module(self.id) is self:
            self._registry.unregister_module(self.id)

    def _unregister_provider(self) -> None:
        if self._registry.get_media_provider(self.provider_id) is self:
            self._registry.unregister_media_provider(self.provider_id)

    async def teardown(self) -> None:
        """停止接收新请求并撤销登记，宿主继续管理借出的插件和通道。"""
        self._active = False
        await super().teardown()

    def settings_schema(self) -> list[SettingFieldSpec]:
        return [
            SettingFieldSpec(
                key=_CACHE_KEY,
                label="Danbooru 缓存路径",
                description="只读读取角色标签。留空时使用启动配置或 AstrBot 插件数据目录中的默认缓存。",
                field_type="string",
                default="",
            ),
        ]

    def web_routes(self) -> list[RouteSpec]:
        return [
            RouteSpec(method="GET", path="logs", handler=self._query_logs, description="查询配图记录"),
        ]

    async def _scene(
        self, state: WorldState, character: CharacterProfile, request: WorldMediaRequestedPayload,
    ) -> tuple[str, str]:
        """用档案、地点与本次事件提示组成正向词及不含标签的情境简述。"""
        self._db.check_map_ready()
        raw_path = state.module_settings.get(self.id, {}).get(_CACHE_KEY)
        override = Path(raw_path.strip()) if isinstance(raw_path, str) and raw_path.strip() else self._startup_cache_path
        cache_path = self._default_cache_path
        if override is not None:
            cache_path = self._default_cache_path.parent.parent / override
        visual = character.visual
        tag = await asyncio.to_thread(_read_character_tag, cache_path, visual)

        # 地图提供地理事实，剧情可独立补充氛围和局部天气。
        locations = (await self._db.read_console_state())["locations"]
        location = next((node for node in locations if node.id == character.current_location_id), None)
        catalog = self._db.map_catalog
        beacon = catalog.get_node(character.current_location_id) if catalog is not None else None
        place = location.name if location else beacon.display_name if beacon else character.current_location_id
        geography = ()
        if beacon is not None:
            geography = (
                beacon.unit, beacon.region, beacon.area_l2, beacon.area_l3, beacon.layer,
                f"楼层 {beacon.floor_id or beacon.level}",
                f"{'反重力' if beacon.is_antigravity else '普通重力'}（类型 {beacon.gravity_type}）",
                beacon.location_description,
            )
        weather = (location.current_weather if location else None) or state.global_weather
        weather_prompt = _WEATHER_PROMPTS.get(weather, weather)
        outfit = visual.current_outfit.strip() or visual.default_outfit.strip()
        outfit = visual.wardrobe.get(outfit, outfit)
        halo = {
            "none": "no halo",
            "always": "halo",
            "subtle_reactive": (
                "thin translucent silver-crimson halo" if character.resonance_stability < 70 else "no halo"
            ),
        }.get(visual.halo_mode, visual.halo_mode)
        hint = request.scene_hint.strip()
        brief = " ".join(hint.split()) or f"{place}的现场"
        prompt = ", ".join(part for part in (
            tag or character.name, visual.signature_traits.strip(), outfit, halo, place,
            *dict.fromkeys((*geography, location.atmosphere if location else "")), weather_prompt, hint,
        ) if part)
        return prompt, brief

    async def preview_prompt(self, request: WorldMediaRequestedPayload) -> str:
        """为演练构建正向词，仅读取世界与标签缓存，不调用宿主生成器。"""
        state = await self._db.get_world_state()
        character = await self._db.get_character(request.character_id)
        prompt, _ = await self._scene(state, character, request)
        return prompt

    async def _generate(self, prompt: str) -> tuple[GeneratedMedia | None, str]:
        """适配宿主可接受的关键字，第三方的原始异常及失败详情不进入日志。"""
        try:
            target = getattr(self._nai_generator, "_generate_one", self._nai_generator)
            if not callable(target):
                return None, "NAI 生图插件未启用或未注入生成回调"
            signature = inspect.signature(target)
        except Exception:
            return None, "无法探测 NAI 生图回调的签名"

        params = signature.parameters
        accepts_kwargs = any(param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values())
        candidates: JsonObject = {
            "prompt": prompt, "style": self._style, "size": self._size, "apply_outfit": False,
        }
        kwargs = {}
        for key, value in candidates.items():
            param = params.get(key)
            if param is None:
                if accepts_kwargs and value is not None:
                    kwargs[key] = value
            elif param.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY):
                # 未指定的可选风格和尺寸留给宿主默认配置。旧签名中的必填槽位接收 None。
                if value is not None or param.default is inspect.Parameter.empty:
                    kwargs[key] = value
        try:
            if "prompt" not in kwargs:
                return None, "NAI 生图回调签名不兼容，无法传入场景提示词"
            signature.bind(**kwargs)
        except TypeError:
            return None, "NAI 生图回调签名不兼容，存在无法提供的必填参数"

        try:
            result = target(**kwargs)
            if inspect.isawaitable(result):
                result = await result
            if isinstance(result, tuple) and len(result) == 2 and result[0] is None:
                return None, "NAI 生图插件未返回图片，生成请求未成功"
            media = _normalize_media(result)
        except TypeError:
            return None, "NAI 生图回调调用时发生类型错误"
        except Exception:
            return None, "NAI 生图回调运行异常"
        return (media, "") if media else (None, "NAI 生图插件返回的图片为空或格式不受支持")

    async def generate(self, request: WorldMediaRequestedPayload) -> GeneratedMedia | None:
        """媒体插槽只生成字节；只有事件投递流程确认送达才记配额。"""
        if request.media_type not in self.media_types or request.dry_run:
            return None
        try:
            state = await self._db.get_world_state()
            if state.dry_run_mode:
                return None
            character = await self._db.get_character(request.character_id)
            prompt, _ = await self._scene(state, character, request)
            media, reason = await self._generate(prompt)
        except DatabaseError as error:
            media, reason = None, error.message
        except Exception:
            media, reason = None, "配图场景准备失败"
        if reason:
            self._diagnose(request, reason)
        return media

    def _get_channel(self, channel_type: str) -> ChannelAdapter | None:
        return self._registry.get_channel(channel_type, enabled_only=True)

    def _can_deliver(self) -> bool:
        return (
            self._active and self._registry.get_media_provider(self.provider_id, enabled_only=True) is self
            and (self._registry.get_module(self.id) is None or self._registry.is_module_enabled(self.id))
        )

    def _wall_time(self) -> datetime:
        value = self._now()
        if value.utcoffset() is None:
            raise ValueError("现实墙钟须带时区")
        return value.astimezone(_WALL_TZ)

    async def _quota_available(self, state: WorldState) -> bool:
        today = self._wall_time().date().isoformat()
        counts = await self._db.get_proactive_counts(wall_date=today)
        return counts["image"] < state.max_images_per_day

    def _diagnose(self, request: WorldMediaRequestedPayload, reason: str, *, transient: bool = False) -> None:
        """仅记录由卡带给出的中文原因，不转发插件异常、原始响应或完整提示词。"""
        message = f"{_preview(reason)}，已送达的文字照常保留"
        with suppress(Exception):
            if self._logger is None or transient:
                _transient_log.warning(message)
            else:
                self._logger.log(
                    "WARNING", self.id, "image.fallback", message, trace_id=redact_secrets(request.trace_id),
                )

    async def _record(
        self,
        request: WorldMediaRequestedPayload,
        status: str,
        reason: str,
        *,
        summary: str = "",
        at: datetime | None = None,
    ) -> None:
        """共用表只记图文基础字段，日志编号关联视觉侧的脱敏摘要及降级原因。"""
        if status != "sent":
            self._diagnose(request, reason)
        log_id = await self._db.record_proactive_log(
            request.character_id, kind="image", status=status, event_id=redact_secrets(request.event_id),
            reason=_preview(reason), summary=_preview(summary), trace_id=redact_secrets(request.trace_id),
            at=at or self._wall_time(),
        )
        if status == "sent" and self._logger is not None:
            with suppress(Exception):
                self._logger.log("INFO", self.id, "image.sent", reason, trace_id=redact_secrets(request.trace_id))
        if log_id is not None:
            await self._db.set_module_value(self.id, f"image_log:{log_id}", {
                "scene_hint_preview": _preview(request.scene_hint),
                "fallback_reason": _preview(reason) if status == "failed" else "",
            })

    async def _write_pair(
        self, request: WorldMediaRequestedPayload, session_umo: str, name: str, brief: str, caption: str,
    ) -> None:
        """只用已实际送达图片的原绑定会话写一对历史消息。"""
        manager = self._conversation_mgr
        if manager is None:
            self._diagnose(request, "图片已送达，但宿主未注入会话管理器，无法回写图片情境")
            return
        try:
            cid = await manager.get_curr_conversation_id(session_umo)
            if not cid:
                cid = await manager.new_conversation(session_umo)
            if not cid:
                raise ValueError("会话创建未返回标识")
            await manager.add_message_pair(
                cid,
                {"role": "user", "content": f"[系统情境：{name}发来一张现场照片：{brief}]"},
                {"role": "assistant", "content": caption},
            )
        except Exception:
            self._diagnose(request, "图片已送达，但宿主会话回写失败")

    async def _on_media_requested(self, request: WorldMediaRequestedPayload) -> None:
        """串行处理本卡带的全局图片配额，避免并发请求争用最后一个名额。"""
        if request.media_type not in self.media_types or not self._can_deliver():
            return
        async with self._delivery_lock:
            if not self._can_deliver():
                return
            try:
                await self._deliver(request)
            except Exception:
                # 读取世界、目标复核或落盘异常不能打断上游已经送达的文字。
                if not request.dry_run:
                    self._diagnose(request, "配图流程遇到世界状态、通道或存储异常", transient=True)

    async def _deliver(self, request: WorldMediaRequestedPayload) -> None:
        state = await self._db.get_world_state()
        if request.dry_run or state.dry_run_mode:
            with suppress(Exception):
                character = await self._db.get_character(request.character_id)
                await self._scene(state, character, request)
            return

        try:
            character = await self._db.get_character(request.character_id)
        except DatabaseError as error:
            if error.code != "CHARACTER_NOT_FOUND":
                raise
            await self._record(request, "skipped", "未找到请求配图的角色")
            return

        index, ref = request.target_binding_index, request.target_binding_ref
        if index is None and ref is None:
            # 独立媒体请求只在此处选择一次。后续检查沿用同一索引和无密钥引用。
            index, reason = select_target_binding(
                character.channel_bindings, self._get_channel, require_image=True, channel_type=request.channel_type,
            )
            if index is None:
                await self._record(request, "skipped", reason)
                return
            ref = TargetBindingRef.from_binding(character.channel_bindings[index])
        if index is None or ref is None:
            await self._record(request, "skipped", "配图目标缺少绑定索引或目标引用")
            return
        if ref.channel_type != request.channel_type:
            await self._record(request, "skipped", "配图请求的通道与已锁定的目标绑定不一致")
            return
        binding, reason = resolve_target_binding(character.channel_bindings, index, ref, self._get_channel, require_image=True)
        if binding is None:
            await self._record(request, "skipped", reason)
            return
        if not await self._quota_available(state):
            await self._record(request, "skipped", "今日现实自然日图片配额已用尽")
            return

        try:
            prompt, brief = await self._scene(state, character, request)
        except DatabaseError as error:
            await self._record(request, "skipped", error.message)
            return
        if not self._can_deliver():
            return
        media, reason = await self._generate(prompt)

        # 生图可能跨日，也可能与控制台修改并行。发送前重读演练开关、配额
        # 和角色绑定；读取绑定后直接调用通道，当前凭据仅随绑定传给适配器。
        state = await self._db.get_world_state()
        if state.dry_run_mode or not self._can_deliver():
            return
        if media is None:
            await self._record(request, "failed", reason)
            return
        if not await self._quota_available(state):
            await self._record(request, "skipped", "发图前复核发现今日图片配额已用尽")
            return
        try:
            latest = await self._db.get_character(request.character_id)
        except DatabaseError as error:
            if error.code != "CHARACTER_NOT_FOUND":
                raise
            await self._record(request, "skipped", "发图前请求角色已不存在")
            return
        if not self._can_deliver():
            return
        binding, reason = resolve_target_binding(latest.channel_bindings, index, ref, self._get_channel, require_image=True)
        if binding is None:
            await self._record(request, "skipped", reason)
            return

        caption = request.caption_hint.strip() or f"这是我拍下的照片，画面里是{brief.rstrip('。！？.!?')}。"
        channel = self._get_channel(binding.channel_type)
        if channel is None:
            await self._record(request, "skipped", "发图前目标通道已停用")
            return
        try:
            delivered = await channel.send_image(binding, media.content, media.filename, caption)
        except Exception:
            delivered = False
        if delivered is not True:
            self._diagnose(request, "图片发送或上传失败，通道未确认图片送达", transient=True)
            return

        # 投递成功后先入账。若存储失败仍回写已经送达的图片，避免因重试而重复推送。
        try:
            await self._record(request, "sent", "图片已送达", summary=caption, at=self._wall_time())
        finally:
            await self._write_pair(request, ref.bound_session_umo, character.name, brief, caption)

    async def _query_logs(self, query: JsonObject, _body: JsonObject) -> tuple[int, JsonObject]:
        """沿用内核的筛选、日期校验及排序，只投影契约公开的图片日志键。"""
        invalid = DatabaseError(400, "INVALID_REQUEST", "图片日志筛选或分页参数无效")
        if query.keys() - _LOG_QUERY_FIELDS:
            raise invalid
        params = dict(query)
        for key in ("character_id", "status", "wall_date"):
            if key in params and not isinstance(params[key], str):
                raise invalid
        for key in ("page", "page_size"):
            if key not in params:
                continue
            value = params[key]
            # AstrBot HTTP 查询参数也可能以十进制文本传入。
            if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
                try:
                    value = int(value)
                except ValueError:
                    raise invalid from None
            if type(value) is not int:
                raise invalid
            params[key] = value
        result = await self._db.query_proactive_logs(kind="image", **params)
        items = []
        for row in result["items"]:
            metadata = await self._db.get_module_value(self.id, f"image_log:{row['id']}")
            metadata = metadata if isinstance(metadata, dict) else {}
            item = {key: redact_secrets(row[key]) if isinstance(row[key], str) else row[key] for key in _LOG_FIELDS}
            for key in ("scene_hint_preview", "fallback_reason"):
                value = metadata.get(key)
                item[key] = _preview(value) if isinstance(value, str) else ""
            items.append(item)
        return 200, {"items": items, "total": result["total"]}
