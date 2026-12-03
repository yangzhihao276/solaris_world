"""公共事件、路由与能力插槽。事件是通知，订阅者返回值不参与状态或 Prompt 改写。"""

from collections.abc import Awaitable, Callable
from inspect import iscoroutinefunction
from typing import Any, Literal, Protocol, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .models import ChannelBinding, PersonaMode, SceneMode, Stage

CONTRACT_VERSION = '2.0'
PLAYER_ID = 'player'
# 以下值供设置页提示和内容包作者参考；除关系阶段与时钟外，卡带可引入新值。
ORIGIN_TYPES = ('native', 'visitor')
ACTIVE_TIERS = ('main', 'resident', 'cameo', 'dormant')
RELATION_STAGES = get_args(Stage)
CLOCK_MODES = ('realtime', 'accelerated', 'paused')
WEATHER_TYPES = ('clear', 'cloudy', 'rain', 'retroact_rain', 'tacet_storm')
NODE_TYPES = ('hub', 'landmark', 'wild', 'beacon', 'safehouse')
EVENT_CATEGORIES = ('daily', 'social', 'crisis', 'arc', 'prologue', 'god_drop')


class EventNames:
    WORLD_BOOTED = 'world.booted'
    WORLD_TICK_BEFORE = 'world.tick.before'
    WORLD_SCENE_FRAMED = 'world.scene.framed'
    WORLD_SCENE_PLAYED = 'world.scene.played'
    WORLD_EVENT_COMMITTED = 'world.event.committed'
    WORLD_PROACTIVE_REQUESTED = 'world.proactive.requested'
    WORLD_MEDIA_REQUESTED = 'world.media.requested'
    WORLD_DAY_ENDED = 'world.day.ended'
    CHAT_BEFORE_LLM = 'chat.before_llm'
    CHAT_IDLE_SUMMARY = 'chat.idle_summary'
    CHARACTER_MOVED = 'character.moved'
    RELATION_CHANGED = 'relation.changed'


class WorldBootedPayload(BaseModel):
    world_time_iso: str
    tick_count: int
    loaded_modules: list[str] = Field(default_factory=list)


class WorldTickBeforePayload(BaseModel):
    tick_id: int
    world_time_iso: str
    trace_id: str
    god_drop: dict | None = None
    dry_run: bool = False


class WorldSceneFramedPayload(BaseModel):
    tick_id: int
    region_id: str
    location_id: str
    scene_mode: SceneMode
    participants: list[str]
    trace_id: str
    planned_moves: list[dict] = Field(default_factory=list)
    category: str = 'daily'


class WorldScenePlayedPayload(BaseModel):
    tick_id: int
    location_id: str
    participants: list[str]
    mini_scene: list[dict]
    trace_id: str
    scene_mode: SceneMode = 'in_person'


class WorldEventCommittedPayload(BaseModel):
    event_id: str
    tick_id: int
    region_id: str
    location_id: str
    category: str
    participants: list[str]
    is_public: bool
    trace_id: str
    is_milestone: bool = False
    summary: str = ''


class WorldProactiveRequestedPayload(BaseModel):
    character_id: str
    event_id: str
    reason: str
    urgency: Literal['low', 'normal', 'high']
    dry_run: bool
    trace_id: str
    suggest_image: bool = False
    image_scene_hint: str = ''
    target_binding_index: int | None = Field(None, ge=0)


class TargetBindingRef(BaseModel):
    """允许广播的目标身份。消费端复核索引和身份后再从当前绑定取密钥。"""

    model_config = ConfigDict(extra='forbid')
    channel_type: str
    bot_uid: int | None
    target_id: str
    bound_session_umo: str


class WorldMediaRequestedPayload(BaseModel):
    character_id: str
    event_id: str
    media_type: str
    scene_hint: str
    dry_run: bool
    trace_id: str
    channel_type: str = 'vocechat_dm'
    caption_hint: str = ''
    target_binding_index: int | None = Field(None, ge=0)
    target_binding_ref: TargetBindingRef | None = None

    @model_validator(mode='after')
    def require_complete_target(self):
        if (self.target_binding_ref is None) != (self.target_binding_index is None):
            raise ValueError('配图目标的绑定索引与身份引用须同时提供')
        return self


class WorldDayEndedPayload(BaseModel):
    ended_world_date: str
    new_world_date: str
    skipped_days: int
    trace_id: str
    dry_run: bool = False


class ChatBeforeLLMPayload(BaseModel):
    """薄壳完成 Prompt 拦截链后发布，仅传会话元数据。"""

    model_config = ConfigDict(extra='forbid')
    character_id: str
    session_umo: str
    persona_mode: PersonaMode
    is_face_to_face: bool
    location_id: str = ''
    trace_id: str = ''


class ChatIdleSummaryPayload(BaseModel):
    character_id: str
    session_umo: str
    messages: list[dict]
    trace_id: str
    idle_minutes: int = 10


class CharacterMovedPayload(BaseModel):
    character_id: str
    from_location_id: str
    to_location_id: str
    source_module: str
    event_id: str = ''
    trace_id: str = ''


class RelationChangedPayload(BaseModel):
    source_id: str
    target_id: str
    old_stage: str
    new_stage: str
    affection: int
    trust: int
    affection_delta: int
    trust_delta: int
    source_module: str
    trace_id: str = ''


PAYLOAD_MODELS: dict[str, type[BaseModel]] = {
    EventNames.WORLD_BOOTED: WorldBootedPayload,
    EventNames.WORLD_TICK_BEFORE: WorldTickBeforePayload,
    EventNames.WORLD_SCENE_FRAMED: WorldSceneFramedPayload,
    EventNames.WORLD_SCENE_PLAYED: WorldScenePlayedPayload,
    EventNames.WORLD_EVENT_COMMITTED: WorldEventCommittedPayload,
    EventNames.WORLD_PROACTIVE_REQUESTED: WorldProactiveRequestedPayload,
    EventNames.WORLD_MEDIA_REQUESTED: WorldMediaRequestedPayload,
    EventNames.WORLD_DAY_ENDED: WorldDayEndedPayload,
    EventNames.CHAT_BEFORE_LLM: ChatBeforeLLMPayload,
    EventNames.CHAT_IDLE_SUMMARY: ChatIdleSummaryPayload,
    EventNames.CHARACTER_MOVED: CharacterMovedPayload,
    EventNames.RELATION_CHANGED: RelationChangedPayload,
}


RouteHandler = Callable[[dict[str, Any], dict[str, Any]], Awaitable[tuple[int, dict[str, Any]]]]


class RouteSpec(BaseModel):
    """卡带只提供命名空间内的相对路径。薄壳负责拼接、调试门禁和 HTTP 包裹。"""

    method: Literal['GET', 'POST']
    path: str
    handler: RouteHandler
    description: str = ''
    require_debug: bool = False

    @field_validator('path')
    @classmethod
    def validate_path(cls, value: str) -> str:
        if any(part in ('', '.', '..') for part in value.split('/')) or any(c in value for c in '\\:?#%'):
            raise ValueError('路由须为命名空间内的相对子路径')
        return value

    @field_validator('handler')
    @classmethod
    def validate_handler(cls, handler: RouteHandler) -> RouteHandler:
        if not (iscoroutinefunction(handler) or iscoroutinefunction(getattr(handler, '__call__', None))):
            raise ValueError('路由处理器须为异步函数')
        return handler


class ChannelAdapter(Protocol):
    """同类型共享连接；每次调用从 binding 读取身份与凭据，不在适配器缓存。"""

    async def send_text(self, binding: ChannelBinding, text: str) -> bool: ...
    async def send_image(self, binding: ChannelBinding, image_bytes: bytes, filename: str, caption: str = '') -> bool: ...
    async def health_check(self, binding: ChannelBinding) -> bool: ...
    async def send_test_handshake(self, binding: ChannelBinding) -> bool: ...
    async def close(self) -> None:
        """幂等关闭自有连接；借用的宿主会话由拥有者关闭。"""
        ...


class MediaProvider(Protocol):
    """按媒体类型注册，生成结果由绑定所属通道投递。"""

    async def generate(self, request: WorldMediaRequestedPayload) -> bytes: ...
    async def close(self) -> None: ...


class ContentSource(Protocol):
    """按采集源注册，将来源材料转换为供编译器读取的文本。"""

    async def fetch(self, source: str) -> str: ...
    async def close(self) -> None: ...
