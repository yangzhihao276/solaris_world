"""主动文字联系、现实墙钟节流和送达记录查询。"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from random import uniform
from typing import Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .base import WorldModule

if "." in __package__:
    from ..kernel import contracts, models
    from ..kernel.channels.base import resolve_target_binding, select_target_binding
    from ..kernel.clock import HeartbeatSchedule, WorldClock
    from ..kernel.database import DatabaseError, WorldDatabase
    from ..kernel.event_bus import EventBus
    from ..kernel.llm_router import LlmRouter, LlmRouterError
    from ..kernel.logger import REDACTED, sanitize_value
    from ..kernel.registry import Registry
else:
    from kernel import contracts, models
    from kernel.channels.base import resolve_target_binding, select_target_binding
    from kernel.clock import HeartbeatSchedule, WorldClock
    from kernel.database import DatabaseError, WorldDatabase
    from kernel.event_bus import EventBus
    from kernel.llm_router import LlmRouter, LlmRouterError
    from kernel.logger import REDACTED, sanitize_value
    from kernel.registry import Registry


class ConversationManager(Protocol):
    """宿主借出的 AstrBot 会话接口，卡带只调用成对写入。"""

    async def get_curr_conversation_id(self, unified_msg_origin: str) -> str | None: ...

    async def new_conversation(self, unified_msg_origin: str) -> str: ...

    async def add_message_pair(
        self, cid: str, user_message: dict[str, str], assistant_message: dict[str, str],
    ) -> None: ...


class _ActorMessage(BaseModel):
    """让模型在句意自然收束处断开，每一段都能独立投递。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    segments: list[str] = Field(min_length=2, max_length=3)

    @field_validator("segments")
    @classmethod
    def _validate_segments(cls, segments: list[str]) -> list[str]:
        cleaned = [segment.strip() for segment in segments]
        if any(not segment or len(segment) > 500 for segment in cleaned):
            raise ValueError("每段须为 1 至 500 字的角色私聊正文")
        return cleaned


@dataclass
class _Delivery:
    """一次主动联系共享一份送达结果，配额按首段确认送达时间归属。"""

    character_id: str
    delivered: list[str] = field(default_factory=list)
    first_sent_at: datetime | None = None
    answered: bool = False
    failures: list[str] = field(default_factory=list)


class ProactiveModule(WorldModule):
    """订阅导演建议和玩家发言，经注册通道发送并维护现实限频。"""

    id = "mod_proactive"
    name = "主动联系"
    description = "控制角色主动联系的发送节奏并记录送达"
    route_namespace = "proactive"

    def __init__(
        self,
        db: WorldDatabase,
        registry: Registry,
        event_bus: EventBus,
        llm_router: LlmRouter,
        *,
        clock: WorldClock | None = None,
        conversation_mgr: ConversationManager | None = None,
        reschedule_heartbeat: Callable[[HeartbeatSchedule], Awaitable[None]] | None = None,
        logger: contracts.LoggerProtocol | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        super().__init__()
        self.db = db
        self.registry = registry
        self.event_bus = event_bus
        self.llm_router = llm_router
        self.clock = clock if clock is not None else WorldClock()
        self._conversation_mgr = conversation_mgr
        self._reschedule_heartbeat = reschedule_heartbeat
        self._logger = logger
        self._sleep = sleep
        self._started = False
        self._tasks: set[asyncio.Task[None]] = set()
        # 多角色共用日配额，必须将检查、投递、入账串在同一个临界区。
        self._send_lock = asyncio.Lock()
        # 玩家回信可以在拟文或片段间隔中处理，只与最终记账互斥。
        self._reply_lock = asyncio.Lock()
        self._delivery: _Delivery | None = None

    def llm_purposes(self) -> list[contracts.LlmPurposeSpec]:
        """与其他卡带共用 actor 路由，单独加载也能出现在模型选择器。"""
        return [{"key": "actor", "label": "角色演绎", "desc": "生成符合关系阶段的角色私聊"}]

    async def setup(self) -> None:
        """启动失败时对称撤销订阅与注册，沿用宿主预先登记的启停状态。"""
        if self._teardown_task is not None:
            raise RuntimeError("主动联系卡带已卸载")
        if self._started:
            return

        self._add_cleanup(self._stop_tasks)
        self._add_cleanup(self._unregister)
        try:
            if self.registry.get_module(self.id) is not self:
                self.registry.register_module(self)
            for event, handler in (
                (contracts.EventNames.WORLD_PROACTIVE_REQUESTED, self._on_requested),
                (contracts.EventNames.CHAT_BEFORE_LLM, self._on_player_reply),
            ):
                # 先登记撤销；即使注入的总线在登记后抛错也能清理。
                self._add_cleanup(lambda event=event, handler=handler: self.event_bus.off(event, handler))
                self.event_bus.on(event, handler)
            self._started = True
        except (Exception, asyncio.CancelledError):
            await self.teardown()
            raise

    def _unregister(self) -> None:
        if self.registry.get_module(self.id) is self:
            self.registry.unregister_module(self.id)

    async def teardown(self) -> None:
        """先阻止新工作，撤销订阅后取消自有任务，借用服务仍由宿主管理。"""
        self._started = False
        await super().teardown()

    async def _stop_tasks(self) -> None:
        tasks = tuple(self._tasks)
        for task in tasks:
            if not task.cancelling():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _run_tracked(self, action: Callable[[], Awaitable[None]]) -> None:
        if not self._started or self.registry.get_module(self.id, enabled_only=True) is not self:
            return

        async def run() -> None:
            await action()

        task = asyncio.create_task(run())
        self._tasks.add(task)
        try:
            # 卸载取消的是卡带任务，不把取消传给总线的其他订阅器。
            await task
        except asyncio.CancelledError:
            caller = asyncio.current_task()
            if self._started or (caller is not None and caller.cancelling()):
                raise
        finally:
            self._tasks.discard(task)

    async def _on_requested(self, request: contracts.WorldProactiveRequestedPayload) -> None:
        await self._run_tracked(lambda: self._process_request(request))

    async def _on_player_reply(self, payload: contracts.ChatBeforeLLMPayload) -> None:
        await self._run_tracked(lambda: self._process_reply(payload))

    async def _process_reply(self, payload: contracts.ChatBeforeLLMPayload) -> None:
        """只更新活动时间和发言角色的真实记录，暂停模式随原状态保留。"""
        async with self._reply_lock:
            at = self.clock.wall_time()
            delivery = self._delivery
            if delivery is not None and delivery.character_id == payload.character_id and delivery.delivered:
                delivery.answered = True
            state = await self.db.update_world_state(self.clock.player_activity_patch(at=at))
            await self.db.mark_proactive_answered(payload.character_id)
        if self._reschedule_heartbeat is not None:
            await self._reschedule_heartbeat(self.clock.heartbeat_schedule(state, at=at))

    def _channel(self, channel_type: str) -> contracts.ChannelAdapter | None:
        return self.registry.get_channel(channel_type, enabled_only=True)

    async def _get_character(self, character_id: str) -> models.CharacterProfile | None:
        try:
            return await self.db.get_character(character_id)
        except DatabaseError as error:
            if error.code == "CHARACTER_NOT_FOUND":
                return None
            raise

    async def _blocked(
        self, state: models.WorldState, character_id: str, at: datetime,
    ) -> str:
        """用同一采样时刻计算勿扰、自然日额度和角色自身的限频。"""
        if self.clock.quiet_hours_active(state, at=at):
            return "当前处于现实勿扰时段"
        counts = await self.db.get_proactive_counts(wall_date=self.clock.wall_date(at=at))
        if counts["text"] >= state.max_proactive_per_day:
            return "当日主动文字配额已用尽"
        person = await self.db.get_character_proactive_state(character_id)
        if person["consecutive_unreplied"] >= state.max_unanswered_proactive:
            return "该角色连续未回复已达上限"
        if self.clock.proactive_cooldown_remaining_minutes(state, person["last_sent_at_iso"], at=at):
            return "该角色尚在主动联系冷却期"
        return ""

    async def _process_request(self, request: contracts.WorldProactiveRequestedPayload) -> None:
        dry_run = request.dry_run
        try:
            async with self._send_lock:
                state = await self.db.get_world_state()
                dry_run = dry_run or state.dry_run_mode
                if not request.character_id.strip():
                    return
                target = await self._prepare(request, state, dry_run)
            # 总线顺序等待下游。释放文字配额锁后再发布，允许下游回查或处理回信。
            if target is not None and request.suggest_image and self._started:
                index, binding_ref = target
                await self.event_bus.publish(
                    contracts.EventNames.WORLD_MEDIA_REQUESTED,
                    contracts.WorldMediaRequestedPayload(
                        character_id=request.character_id, event_id=request.event_id,
                        media_type="image", scene_hint=request.image_scene_hint, dry_run=False,
                        trace_id=request.trace_id, channel_type=binding_ref.channel_type,
                        target_binding_index=index, target_binding_ref=binding_ref,
                    ),
                )
        except Exception:
            # 演练连错误日志也不落盘；正式流程的意外异常由总线用固定文案隔离。
            if not dry_run:
                raise

    async def _prepare(
        self, request: contracts.WorldProactiveRequestedPayload, state: models.WorldState, dry_run: bool,
    ) -> tuple[int, contracts.TargetBindingRef] | None:
        character = await self._get_character(request.character_id)
        if character is None or character.active_tier == "dormant":
            if not dry_run:
                await self._record(request, "skipped", "角色不存在或已休眠")
            return None

        index, reason = select_target_binding(character.channel_bindings, self._channel, request.target_binding_index)
        if index is not None:
            reason = await self._blocked(state, character.id, self.clock.wall_time())
        if index is None or reason:
            if not dry_run:
                await self._record(request, "skipped", reason, character=character)
            return None
        if not dry_run and self._conversation_mgr is None:
            await self._record(request, "skipped", "宿主会话回写服务不可用", character=character)
            return None

        binding_ref = contracts.TargetBindingRef.from_binding(character.channel_bindings[index])
        try:
            segments = await self._generate(request, character, binding_ref.bound_session_umo, dry_run)
        except LlmRouterError as error:
            if not dry_run:
                await self._record(request, "failed", error.detail_zh, character=character)
            return None
        if dry_run:
            return None

        sent = await self._deliver(request, character, index, binding_ref, segments)
        return (index, binding_ref) if sent else None

    async def _generate(
        self, request: contracts.WorldProactiveRequestedPayload, character: models.CharacterProfile,
        session_umo: str, dry_run: bool,
    ) -> list[str]:
        """仅给 actor 拟文所需的角色与关系字段，不序列化含绑定的档案。"""
        view = await self.db.read_console_state()
        stage = next(
            (edge.stage for edge in view["relations"]
             if edge.source_id == character.id and edge.target_id == models.PLAYER_ID),
            "stranger",
        )
        context = {
            "角色": character.name, "性格": character.personality, "关系阶段": stage,
            "发言尺度": character.stage_guidelines.get(stage, ""), "心情": character.mood,
            "当前活动": character.current_activity,
            "联络缘由": self._safe_text(request.reason, character), "紧急程度": request.urgency,
        }
        result = await self.llm_router.call_json(
            "actor",
            '按下列剧情资料拟一组发给玩家的私聊。只输出 {"segments": ["第一条", "第二条"]}。'
            "写 2 至 3 条自然承接的短消息，每条独立可读。不要输出角色名、动作旁白或格式说明。\n"
            + json.dumps(context, ensure_ascii=False),
            _ActorMessage, session_umo=session_umo, trace_id=request.trace_id, dry_run=dry_run,
        )
        return result.value.segments

    async def _deliver(
        self, request: contracts.WorldProactiveRequestedPayload, character: models.CharacterProfile,
        index: int, binding_ref: contracts.TargetBindingRef, segments: list[str],
    ) -> bool:
        """锁定索引和目的地，每次发出前复核最新绑定并取用当前密钥。"""
        delivery = self._delivery = _Delivery(character.id)
        blocked = ""
        try:
            for number, segment in enumerate(segments, start=1):
                if number > 1:
                    await self._sleep(uniform(1.0, 3.0))
                state = await self.db.get_world_state()
                if state.dry_run_mode or not self.registry.is_module_enabled(self.id):
                    blocked = "运行设置已停止正式发送"
                    break
                latest = await self._get_character(character.id)
                if latest is None or latest.active_tier == "dormant":
                    blocked = "角色不存在或已休眠"
                    break
                binding, blocked = resolve_target_binding(latest.channel_bindings, index, binding_ref, self._channel)
                if binding is None:
                    break
                at = self.clock.wall_time()
                if delivery.first_sent_at is None:
                    blocked = await self._blocked(state, character.id, at)
                    if blocked:
                        break
                # 数据库查询期间可能进入勿扰时段，出站之前再检查当前墙钟。
                if self.clock.quiet_hours_active(state):
                    blocked = "当前处于现实勿扰时段"
                    break
                channel = self._channel(binding_ref.channel_type)
                if channel is None:
                    blocked = "目标绑定的发送通道不可用"
                    break
                try:
                    delivered = await channel.send_text(binding, segment)
                except Exception:
                    # 上游异常可能带鉴权头、地址或正文，只记片段序号。
                    delivered = False
                if delivered:
                    delivery.delivered.append(segment)
                    if delivery.first_sent_at is None:
                        delivery.first_sent_at = self.clock.wall_time()
                else:
                    delivery.failures.append(f"第 {number} 段未确认送达")
        finally:
            try:
                # 确认至少一段送达后，即使宿主取消剩余片段，历史和配额仍按实际结果提交。
                if delivery.delivered:
                    await self._finish_confirmed(
                        request, character, binding_ref, delivery, len(segments), blocked,
                    )
            finally:
                self._delivery = None

        if delivery.delivered:
            return True
        details = delivery.failures.copy()
        if blocked:
            details.append(blocked)
        await self._record(
            request, "failed" if delivery.failures else "skipped", "；".join(details), character=character,
        )
        return False

    async def _finish_confirmed(
        self, request: contracts.WorldProactiveRequestedPayload, character: models.CharacterProfile,
        binding_ref: contracts.TargetBindingRef, delivery: _Delivery, planned: int, blocked: str,
    ) -> None:
        """已送达的外部副作用需要记账，等待收尾完成后才传播调用方取消。"""
        task = asyncio.create_task(self._commit_delivery(request, character, binding_ref, delivery, planned, blocked))
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
        task.result()
        if cancelled:
            raise asyncio.CancelledError

    async def _commit_delivery(
        self, request: contracts.WorldProactiveRequestedPayload, character: models.CharacterProfile,
        binding_ref: contracts.TargetBindingRef, delivery: _Delivery, planned: int, blocked: str,
    ) -> None:
        text = "\n".join(delivery.delivered)
        details = [f"已送达 {len(delivery.delivered)}/{planned} 段", *delivery.failures]
        if blocked:
            details.append(blocked)
        elif len(delivery.delivered) + len(delivery.failures) < planned:
            details.append("剩余片段未发出")
        if request.reason.strip():
            details.append("导演建议：" + self._safe_text(request.reason, character)[:200])
        # 回信若发生在部分片段送达后、日志落盘前，照样清零这次联系。
        async with self._reply_lock:
            await self._record(
                request, "sent", "；".join(details), character=character, summary=text,
                at=delivery.first_sent_at,
                level="WARNING" if len(delivery.delivered) < planned else "INFO",
            )
            if delivery.answered:
                await self.db.mark_proactive_answered(character.id)
        try:
            manager = self._conversation_mgr
            assert manager is not None
            umo = binding_ref.bound_session_umo
            cid = await manager.get_curr_conversation_id(umo)
            if not cid:
                cid = await manager.new_conversation(umo)
            if not cid:
                raise ValueError("会话创建未返回标识")
            await manager.add_message_pair(
                cid,
                {"role": "user", "content": f"[系统情境：索拉里斯加密终端收到来自{character.name}的新联络]"},
                {"role": "assistant", "content": text},
            )
        except Exception:
            # 文字送达已生效。宿主回写故障单独记录，不撤销已用额度及配图资格。
            self._log(request, "WARNING", "history.failed", "已送达的主动联系未能回写宿主会话", character)

    @staticmethod
    def _safe_text(value: str, character: models.CharacterProfile | None = None) -> str:
        """已知绑定密钥即使无字段名也要遮盖，然后应用通用脱敏。"""
        if character is not None:
            for binding in character.channel_bindings:
                secret = binding.api_key
                if secret:
                    value = value.replace(secret, REDACTED)
        return cast(str, sanitize_value(value))

    async def _record(
        self, request: contracts.WorldProactiveRequestedPayload, status: str, reason: str,
        *, character: models.CharacterProfile | None = None, summary: str = "",
        at: datetime | None = None, level: models.LogLevel = "INFO",
    ) -> None:
        reason = self._safe_text(reason, character)
        await self.db.record_proactive_log(
            request.character_id, kind="text", status=status,
            event_id=self._safe_text(request.event_id, character), reason=reason,
            summary=self._safe_text(summary, character)[:160],
            trace_id=self._safe_text(request.trace_id, character),
            at=at if at is not None else self.clock.wall_time(),
        )
        self._log(request, "WARNING" if status == "failed" else level, f"delivery.{status}", reason, character)

    def _log(
        self, request: contracts.WorldProactiveRequestedPayload, level: models.LogLevel, event: str,
        message: str, character: models.CharacterProfile | None = None,
    ) -> None:
        if self._logger is not None:
            with suppress(Exception):
                self._logger.log(
                    level, self.id, event, message, trace_id=self._safe_text(request.trace_id, character),
                    detail={"character_id": self._safe_text(request.character_id, character)},
                )

    def web_routes(self) -> list[contracts.RouteSpec]:
        """薄壳负责挂载相对路由，控制台统一处理停用门禁和未知异常。"""
        return [
            contracts.RouteSpec(method="GET", path="logs", handler=self._logs, description="查询主动图文记录"),
            contracts.RouteSpec(method="GET", path="quota", handler=self._quota, description="读取现实发送额度"),
        ]

    async def _logs(
        self, query: contracts.JsonObject, body: contracts.JsonObject,
    ) -> tuple[int, contracts.JsonObject]:
        """共用数据库的分页排序与图文记录，允许读取旧演练日志。"""
        try:
            if body or set(query) - {"character_id", "status", "wall_date", "page", "page_size"}:
                raise DatabaseError(400, "INVALID_REQUEST", "主动联系记录的查询参数无效")
            params = dict(query)
            for key, value in query.items():
                if key in {"page", "page_size"}:
                    # 宿主从 URL 读取时会传字符串，校验后交给数据库核对范围。
                    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
                        with suppress(ValueError):
                            value = int(value)
                    if type(value) is int:
                        params[key] = value
                        continue
                elif isinstance(value, str):
                    continue
                raise DatabaseError(400, "INVALID_REQUEST", "主动联系记录的筛选或分页参数无效")
            data = await self.db.query_proactive_logs(**params)
        except DatabaseError as error:
            if error.code != "INVALID_REQUEST":
                raise
            return error.status_code, error.to_error_dict()
        return 200, cast(contracts.JsonObject, sanitize_value(data))

    async def _quota(
        self, query: contracts.JsonObject, body: contracts.JsonObject,
    ) -> tuple[int, contracts.JsonObject]:
        """以现实自然日统计两个独立的送达额度，按角色计算文字限频。"""
        if query or body:
            return 400, {"code": "INVALID_REQUEST", "message": "发送额度接口不接受参数"}
        view = await self.db.read_console_state()
        state: models.WorldState = view["world_state"]
        now = self.clock.wall_time()
        counts = await self.db.get_proactive_counts(wall_date=self.clock.wall_date(at=now))
        characters = []
        for character in view["characters"]:
            if character.active_tier != "main" or not any(binding.enabled for binding in character.channel_bindings):
                continue
            person = await self.db.get_character_proactive_state(character.id)
            last_sent = person["last_sent_at_iso"]
            unreplied = person["consecutive_unreplied"]
            next_at = None
            if unreplied < state.max_unanswered_proactive and state.max_proactive_per_day > 0:
                next_at = self._next_allowed(state, now, last_sent, counts["text"])
            characters.append({
                "character_id": character.id, "consecutive_unreplied": unreplied,
                "unreplied_limit": state.max_unanswered_proactive,
                "cooldown_remaining_minutes": self.clock.proactive_cooldown_remaining_minutes(state, last_sent, at=now),
                "next_allowed_at_iso": next_at.isoformat() if next_at is not None else None,
            })
        return 200, {
            "quiet_hours_active": self.clock.quiet_hours_active(state, at=now),
            "text_used": counts["text"], "text_limit": state.max_proactive_per_day,
            "image_used": counts["image"], "image_limit": state.max_images_per_day,
            "characters": characters,
        }

    def _next_allowed(
        self, state: models.WorldState, now: datetime, last_sent: str | None, text_used: int,
    ) -> datetime:
        """先合并冷却与日切，再将落在勿扰区间内的候选时刻顺延到结束。"""
        candidate = now
        if last_sent:
            last = self.clock.wall_time(datetime.fromisoformat(last_sent))
            candidate = max(candidate, last + timedelta(minutes=state.proactive_cooldown_minutes))
        if text_used >= state.max_proactive_per_day:
            midnight = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=now.tzinfo)
            candidate = max(candidate, midnight)
        if self.clock.quiet_hours_active(state, at=candidate):
            end = datetime.combine(candidate.date(), time.fromisoformat(state.quiet_hours_end), tzinfo=now.tzinfo)
            candidate = end if end > candidate else end + timedelta(days=1)
        return candidate
