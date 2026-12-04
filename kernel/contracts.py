"""微内核与卡带共用的事件、路由和能力接口。

本模块只冻结数据形状和调用方式。事件分发、能力注册、网络访问以及
HTTP 响应包裹均由对应实现承担。
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final, Literal, Protocol, TypedDict, get_args, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .models import (
    ASSET_NAME_HASH_LENGTH as ASSET_NAME_HASH_LENGTH,
    ASSET_NAME_PATTERN as ASSET_NAME_PATTERN,
    ASSET_URL_PREFIX as ASSET_URL_PREFIX,
    CONTRACT_VERSION as CONTRACT_VERSION,
    PLAYER_ID as PLAYER_ID,
    ChannelBinding,
    ClockMode,
    LogLevel,
    NonNegativeInt,
    PersonaMode,
    RelationStage,
    SceneMode,
    Score,
    TargetBindingRef as TargetBindingRef,
)

# 开放字符串的推荐值用于内置能力与显示；自定义值仍可通过模型校验。
ORIGIN_TYPES: Final = ("native", "visitor")
ACTIVE_TIERS: Final = ("main", "resident", "cameo", "dormant")
WEATHER_TYPES: Final = ("clear", "cloudy", "rain", "retroact_rain", "tacet_storm")
LOCATION_TYPES: Final = ("hub", "landmark", "wild", "beacon", "safehouse")
EVENT_CATEGORIES: Final = ("daily", "social", "crisis", "arc", "prologue", "god_drop")
# 固定集合从核心类型取得，保持数据校验和能力声明的顺序一致。
RELATION_STAGES: Final = get_args(RelationStage)
CLOCK_MODES: Final = get_args(ClockMode)

JsonObject = dict[str, Any]
AssetMimeType = Literal["image/png", "image/jpeg", "image/webp"]


class AssetUploadRequest(TypedDict):
    """素材上传入参；Base64 大小、文件名、格式与魔数由素材服务核验。"""

    filename: str
    mime_type: AssetMimeType
    data_base64: str


class AssetUploadResult(TypedDict):
    """上传结果；素材名用短哈希，完整哈希用于比对内容和识别碰撞。"""

    asset_name: str
    asset_url: str
    content_hash: str
    size_bytes: int


class AssetReadQuery(TypedDict):
    """读取素材只接收素材名，由素材服务校验名称和目录边界。"""

    name: str


class AssetReadResult(TypedDict):
    """素材读取结果；文件名是素材名，图片以 data URL 交付。"""

    filename: str
    mime_type: AssetMimeType
    content_hash: str
    size_bytes: int
    data_url: str


class EventNames:
    """标准事件名称；各发布方和订阅方统一引用这些常量。"""

    WORLD_BOOTED: Final = "world.booted"
    WORLD_TICK_BEFORE: Final = "world.tick.before"
    WORLD_SCENE_FRAMED: Final = "world.scene.framed"
    WORLD_SCENE_PLAYED: Final = "world.scene.played"
    WORLD_EVENT_COMMITTED: Final = "world.event.committed"
    WORLD_PROACTIVE_REQUESTED: Final = "world.proactive.requested"
    WORLD_MEDIA_REQUESTED: Final = "world.media.requested"
    WORLD_DAY_ENDED: Final = "world.day.ended"
    CHAT_BEFORE_LLM: Final = "chat.before_llm"
    CHAT_IDLE_SUMMARY: Final = "chat.idle_summary"
    CHARACTER_MOVED: Final = "character.moved"
    RELATION_CHANGED: Final = "relation.changed"


class _EventPayload(BaseModel):
    """标准载荷严格检查布尔、整数、字典和列表元素等类型。"""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class WorldBootedPayload(_EventPayload):
    """装配和初始化完成后的通知，可附当次已加载卡带。"""

    world_time_iso: str
    tick_count: NonNegativeInt
    loaded_modules: list[str] = Field(default_factory=list)


class WorldTickBeforePayload(_EventPayload):
    """一次心跳开始前的纯通知；订阅返回值不回填状态。"""

    tick_id: NonNegativeInt
    world_time_iso: str
    trace_id: str
    god_drop: JsonObject | None = None
    dry_run: bool = False


class WorldSceneFramedPayload(_EventPayload):
    """导演定场结果；计划移动尚未落盘。"""

    tick_id: NonNegativeInt
    region_id: str
    location_id: str
    scene_mode: SceneMode
    participants: list[str]
    trace_id: str
    planned_moves: list[JsonObject] = Field(default_factory=list)
    category: str = "daily"


class WorldScenePlayedPayload(_EventPayload):
    """剧场生成结果，供日志与扩展观察。"""

    tick_id: NonNegativeInt
    location_id: str
    participants: list[str]
    mini_scene: list[JsonObject]
    trace_id: str
    scene_mode: SceneMode = "in_person"


class WorldEventCommittedPayload(_EventPayload):
    """原子提交成功后通知；公开性由发布方明确标注。"""

    event_id: str
    tick_id: NonNegativeInt
    region_id: str
    location_id: str
    category: str
    participants: list[str]
    is_public: bool
    trace_id: str
    is_milestone: bool = False
    summary: str = ""


class WorldProactiveRequestedPayload(_EventPayload):
    """建议主动联系；接收方再检查现实配额、勿扰和收件绑定。"""

    character_id: str
    event_id: str
    reason: str
    urgency: Literal["low", "normal", "high"]
    dry_run: bool
    trace_id: str
    suggest_image: bool = False
    image_scene_hint: str = ""
    target_binding_index: NonNegativeInt | None = None


class WorldMediaRequestedPayload(_EventPayload):
    """媒体生成请求；已锁定的图文目标需携带索引及无密钥引用。"""

    character_id: str
    event_id: str
    media_type: str
    scene_hint: str
    dry_run: bool
    trace_id: str
    channel_type: str = "vocechat_dm"
    caption_hint: str = ""
    target_binding_index: NonNegativeInt | None = None
    target_binding_ref: TargetBindingRef | None = None

    @model_validator(mode="after")
    def _check_binding_pair(self) -> WorldMediaRequestedPayload:
        """独立媒体请求可无锁定目标；两项齐备才可复核图文目标。"""
        if (self.target_binding_index is None) != (self.target_binding_ref is None):
            raise ValueError("目标绑定索引与目标引用须同时提供或同时省略")
        return self


class WorldDayEndedPayload(_EventPayload):
    """世界日结通知；一次跨多日仍只发一次。"""

    ended_world_date: str
    new_world_date: str
    skipped_days: NonNegativeInt
    trace_id: str
    dry_run: bool = False


class ChatBeforeLLMPayload(_EventPayload):
    """拦截链完成后的纯通知，只广播四项必填和两项可选元数据。"""

    model_config = ConfigDict(extra="forbid")

    character_id: str
    session_umo: str
    persona_mode: PersonaMode
    is_face_to_face: bool
    location_id: str = ""
    trace_id: str = ""


class ChatIdleSummaryPayload(_EventPayload):
    """闲置后提交待检查问答；增量筛选由聊天卡带完成。"""

    character_id: str
    session_umo: str
    messages: list[JsonObject]
    trace_id: str
    idle_minutes: int = 10
    conversation_id: str | None = None


class CharacterMovedPayload(_EventPayload):
    """角色位置原子变更后由存储层单点发出。"""

    character_id: str
    from_location_id: str
    to_location_id: str
    source_module: str
    event_id: str = ""
    trace_id: str = ""


class RelationChangedPayload(_EventPayload):
    """关系提交成功后的通知，携带实际数值及变动。"""

    source_id: str
    target_id: str
    old_stage: str
    new_stage: str
    affection: Score
    trust: Score
    affection_delta: int
    trust_delta: int
    source_module: str
    trace_id: str = ""


# 显式登记全部标准载荷，避免注册过程覆盖内核契约。
PAYLOAD_MODELS: Final[Mapping[str, type[BaseModel]]] = MappingProxyType({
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
})


@dataclass(frozen=True)
class PromptInterceptContext:
    """仅供已命中启用绑定的 Prompt 拦截链使用的只读上下文。"""

    character_id: str
    session_umo: str
    persona_mode: PersonaMode
    is_face_to_face: bool
    location_id: str = ""
    trace_id: str = ""


@runtime_checkable
class PromptInterceptor(Protocol):
    """接收前一阶段的系统 Prompt 并返回下一阶段文本。"""

    id: str
    priority: int  # 注册表按降序调度，同优先级按注册顺序。

    async def intercept_system_prompt(self, ctx: PromptInterceptContext, system_prompt: str) -> str:
        """仅改写传入文本；宿主在拦截链结束后发布一次通知。"""
        ...


RouteHandler = Callable[[JsonObject, JsonObject], Awaitable[tuple[int, JsonObject]]]


class RouteSpec(BaseModel):
    """相对卡带命名空间的路由，由薄壳拼接 URL 并统一校验调试门禁。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    method: Literal["GET", "POST"]
    path: str
    handler: RouteHandler
    description: str = ""
    require_debug: bool = False

    @field_validator("path")
    @classmethod
    def _relative_path(cls, path: str) -> str:
        """只接收独立路径段，允许像 location/save 这样的层级。"""
        if any(segment in ("", ".", "..") for segment in path.split("/")) or any(
            char in "\\:?#" or char.isspace() or not char.isprintable() for char in path
        ):
            raise ValueError("卡带路由须填写无前导斜杠的相对子路径")
        return path

    @field_validator("handler")
    @classmethod
    def _async_handler(cls, handler: RouteHandler) -> RouteHandler:
        """薄壳可直接等待异步函数、绑定方法或异步可调用对象。"""
        if not (inspect.iscoroutinefunction(handler) or inspect.iscoroutinefunction(handler.__call__)):
            raise ValueError("卡带路由的 handler 须为异步调用")
        return handler


@runtime_checkable
class AsyncCloseable(Protocol):
    """适配器及持有外部连接的客户端遵循的清理接口。"""

    async def close(self) -> None:
        """幂等释放自有资源，允许半初始化，借用资源由其拥有者关闭。"""
        ...


class ChannelCheckResult(TypedDict):
    """通道探测结果，中文详情在返回前完成脱敏。"""

    ok: bool
    latency_ms: int
    detail_zh: str


@runtime_checkable
class ChannelAdapter(AsyncCloseable, Protocol):
    """按类型共享的通道；每次调用显式接收绑定以隔离角色凭据。"""

    channel_type: str
    label: str
    desc: str
    supports_image: bool

    async def send_text(self, binding: ChannelBinding, text: str) -> bool:
        """按指定绑定投递文本，返回是否实际送达。"""
        ...

    async def send_image(
        self, binding: ChannelBinding, image_bytes: bytes, filename: str, caption: str = ""
    ) -> bool:
        """按指定绑定投递图片，返回是否实际送达。"""
        ...

    async def health_check(self, binding: ChannelBinding) -> ChannelCheckResult:
        """探测连通性和鉴权，默认不发送消息。"""
        ...

    async def send_test_handshake(self, binding: ChannelBinding) -> ChannelCheckResult:
        """按用户显式操作发送握手测试。"""
        ...


@dataclass(frozen=True)
class GeneratedMedia:
    """媒体插槽生成的内容；实际投递由调用方执行与记录。"""

    content: bytes
    filename: str
    mime_type: str


@runtime_checkable
class MediaProvider(Protocol):
    """声明可生成的媒体类型，按单次请求取得场景和角色上下文。"""

    provider_id: str
    label: str
    desc: str
    media_types: list[str]

    async def generate(self, request: WorldMediaRequestedPayload) -> GeneratedMedia | None:
        """返回生成结果；无可用媒体时返回空，由调用方决定降级。"""
        ...


@dataclass(frozen=True)
class CollectedContent:
    """供编译器使用的不可信素材及可审阅的来源摘要。"""

    text: str
    source_summary: str


@runtime_checkable
class ContentSource(Protocol):
    """采集插槽声明来源键和输入形态，运行时由调用方传入本次输入。"""

    source_type: str
    label: str
    desc: str
    input_kind: Literal["query", "url", "text"]

    async def collect(self, query_or_url_or_text: str) -> CollectedContent:
        """返回采集正文及来源摘要，交给编译器生成待审草案。"""
        ...


class LlmPurposeSpec(TypedDict):
    """模型用途声明，由注册表合入控制台 Manifest。"""

    key: str
    label: str
    desc: str


class LoggerProtocol(Protocol):
    """总线及其他内核组件使用的结构化日志注入接口。"""

    def log(
        self,
        level: LogLevel,
        module: str,
        event: str,
        message: str,
        *,
        trace_id: str = "",
        detail: JsonObject | None = None,
        traceback: str = "",
    ) -> None:
        """提交日志项；接收实现负责在写入和桥接前脱敏。"""
        ...
