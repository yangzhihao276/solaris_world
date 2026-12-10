"""世界状态、内容包与声明模型。

实体保留未知顶层字段以便旧版本读写新数据。卡带新增数据应使用
ext[模组名]，避免与核心字段相撞。存储入口验证完整对象及引用关系，
HTTP 投影单独负责脱敏、别名转换和派生字段。
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Final, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# 模型是依赖底层。这些共享值也由 kernel.contracts 对外提供。
CONTRACT_VERSION: Final = "2.0"
PLAYER_ID: Final = "player"
DEFAULT_LOCATION_ID: Final = "1253813533678555136"
MIN_LLM_TIMEOUT_SECONDS: Final = 15
MAX_LLM_TIMEOUT_SECONDS: Final = 600
ASSET_URL_PREFIX: Final = "asset://"
ASSET_NAME_HASH_LENGTH: Final = 16
ASSET_NAME_PATTERN: Final = re.compile(
    rf"[0-9a-f]{{{ASSET_NAME_HASH_LENGTH}}}\.(?:png|jpg|webp)"
)

ClockMode = Literal["realtime", "accelerated", "paused"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]
PersonaMode = Literal["takeover", "append"]
RelationStage = Literal["stranger", "acquaintance", "trusted", "close", "bonded"]
SceneMode = Literal["in_person", "remote"]
SettingType = Literal["bool", "int", "float", "string", "text", "select", "time"]
TodoStatus = Literal["pending", "completed", "cancelled"]

Score = Annotated[int, Field(ge=0, le=100)]
NonNegativeInt = Annotated[int, Field(ge=0)]


def _iso_offset(value: str) -> timedelta:
    """校验 ISO 日期时间并取得时区偏移，保留原始字符串供持久化。"""
    try:
        offset = datetime.fromisoformat(value).utcoffset()
    except ValueError:
        offset = None
    if offset is None:
        raise ValueError("时间须为带时区的 ISO-8601 日期时间")
    return offset


def _asset_url(value: str) -> str:
    """检验引用形状；是否存在及文件访问由素材服务处理。"""
    if not value:
        return value
    if value.startswith(ASSET_URL_PREFIX):
        name = value[len(ASSET_URL_PREFIX):]
        if ASSET_NAME_PATTERN.fullmatch(name):
            return value
        raise ValueError("本地素材引用须使用 asset:// 加规范素材名")
    url = urlsplit(value)
    if url.scheme in ("http", "https") and url.hostname and not any(
        char.isspace() for char in value
    ):
        return value
    raise ValueError("素材须为 HTTP(S) 外链、规范本地引用或空字符串")


class ExtensibleModel(BaseModel):
    """核心字段严格校验，并保留未知字段及命名空间扩展数据。"""

    model_config = ConfigDict(extra="allow", strict=True, allow_inf_nan=False)
    ext: dict[str, Any] = Field(default_factory=dict)


class WorldState(ExtensibleModel):
    """一次完整的世界状态，区分游戏时间和现实调度配置。"""

    # Pydantic 2.0 默认保留整个 model_ 前缀，缩小范围以保留契约字段 model_routes。
    model_config = ConfigDict(protected_namespaces=("model_validate", "model_dump"))

    schema_version: str = CONTRACT_VERSION
    world_time_iso: str
    clock_mode: ClockMode = "realtime"
    speed_multiplier: float = Field(1.0, ge=1.0, le=48.0)
    tick_interval_minutes: int = Field(90, ge=5, le=1440)
    tick_count: NonNegativeInt = 0
    # 序幕结算和该标记同事务；标记不代表消息已送达。
    prologue_completed: bool = False
    debug_mode: bool = False
    log_level: LogLevel = "INFO"
    dry_run_mode: bool = False

    # 巡航只扩大现实心跳间隔；实际间隔和巡航状态由时钟派生。
    low_power_enabled: bool = True
    low_power_idle_hours: int = Field(48, gt=0)
    low_power_multiplier: float = Field(3.0, ge=1.0, le=48.0)
    last_player_activity_at_iso: str = ""

    global_weather: str = "clear"
    # 只有内容包导入层具备节点索引，可在缺失默认地点时选择安全锚点。
    player_location_id: str = DEFAULT_LOCATION_ID
    quiet_hours_start: str = Field("01:00", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    quiet_hours_end: str = Field("08:30", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    max_proactive_per_day: int = Field(4, ge=0, le=30)
    max_images_per_day: int = Field(2, ge=0, le=15)
    proactive_cooldown_minutes: int = Field(120, ge=5, le=1440)
    max_unanswered_proactive: int = Field(2, ge=1, le=5)
    chat_idle_summary_minutes: int = Field(10, ge=1, le=120)

    llm_timeout_seconds: int = Field(120, ge=MIN_LLM_TIMEOUT_SECONDS, le=MAX_LLM_TIMEOUT_SECONDS)
    # 空字符串表示沿用 AstrBot 所选模型；用途键可随卡带扩展。
    model_routes: dict[str, str] = Field(default_factory=lambda: {
        "director": "",
        "actor": "",
        "compiler": "",
    })
    enabled_modules: dict[str, bool] = Field(default_factory=lambda: {
        "mod_world_packs": True,
        "mod_director": True,
        "mod_chat_bridge": True,
        "mod_proactive": True,
        "mod_visual_nai": True,
        "mod_content_compiler": True,
    })
    module_settings: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @field_validator("world_time_iso")
    @classmethod
    def _world_timezone(cls, value: str) -> str:
        """世界时钟统一保留东八区偏移。"""
        if _iso_offset(value) != timedelta(hours=8):
            raise ValueError("世界时间必须使用 +08:00 时区")
        return value

    @field_validator("last_player_activity_at_iso")
    @classmethod
    def _activity_time(cls, value: str) -> str:
        """空值表示首次巡航起算点尚未建立。"""
        if value:
            _iso_offset(value)
        return value

    @model_validator(mode="after")
    def _check_modes(self) -> Self:
        """校验完整状态组合；补丁的归一化由控制台服务处理。"""
        if self.clock_mode == "realtime" and self.speed_multiplier != 1.0:
            raise ValueError("现实同步模式的世界时间倍率必须为 1.0")
        if self.dry_run_mode and not self.debug_mode:
            raise ValueError("启用演练须先开启开发者调试模式")
        return self


class LocationNode(ExtensibleModel):
    """可跨区连通的拓扑节点，坐标以百分比归一化。"""

    id: str
    region_id: str
    name: str
    subtitle: str = ""
    x: float = Field(50.0, ge=0.0, le=100.0)
    y: float = Field(50.0, ge=0.0, le=100.0)
    node_type: str = "landmark"
    atmosphere: str
    neighbors: list[str] = Field(default_factory=list)
    danger_level: int = Field(0, ge=0, le=5)
    current_weather: str | None = None  # 空值表示跟随世界天气。
    tacet_anomaly: bool = False
    locked_fields: list[str] = Field(default_factory=list)


class RegionPack(ExtensibleModel):
    """携带主题、底图、地点列表与来源信息的大区档案。"""

    id: str
    name: str
    theme_accent: str = "#d4af37"
    theme_secondary: str = "#2fb8a6"
    background_image_url: str = ""
    description: str = ""
    locations: list[LocationNode] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    locked_fields: list[str] = Field(default_factory=list)

    _validate_background = field_validator("background_image_url")(_asset_url)


class ChannelBinding(ExtensibleModel):
    """角色的通道配置；发信时按本次选中的绑定取用凭据。"""

    channel_type: str = "vocechat_dm"
    enabled: bool = True
    is_primary: bool = False
    bot_uid: int | None = None
    # 持久化仍需保留凭据，API 边界按契约掩码，实例 repr 隐去此字段。
    api_key: str = Field("", repr=False)
    target_id: str = ""
    bound_session_umo: str = ""
    persona_mode: PersonaMode = "takeover"


class TargetBindingRef(BaseModel):
    """图文共用的不可变目标标识，仅含复核目的地所需字段。"""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    channel_type: str
    bot_uid: int | None
    target_id: str
    bound_session_umo: str

    @classmethod
    def from_binding(cls, binding: ChannelBinding) -> Self:
        """逐项投影目标，避免把通道凭据或扩展信息带入广播。"""
        return cls(
            channel_type=binding.channel_type,
            bot_uid=binding.bot_uid,
            target_id=binding.target_id,
            bound_session_umo=binding.bound_session_umo,
        )


class VisualProfile(ExtensibleModel):
    """数据驱动的头像、光环和穿搭信息，适用于任意角色。"""

    danbooru_name_hint: str
    danbooru_tag: str = ""
    avatar_url: str = ""
    signature_traits: str = ""
    halo_mode: str = "none"
    default_outfit: str = ""
    current_outfit: str = ""
    wardrobe: dict[str, str] = Field(default_factory=dict)

    _validate_avatar = field_validator("avatar_url")(_asset_url)


class CharacterProfile(ExtensibleModel):
    """角色静态档案、可回滚的剧情动态态和运行通道绑定。"""

    id: str
    name: str
    title: str = ""
    active_tier: str = "resident"
    origin_type: str = "native"
    origin_world: str = "索拉里斯-3"
    arrival_context: str = ""
    world_knowledge: list[str] = Field(default_factory=list)
    personality: str
    stage_guidelines: dict[str, str] = Field(default_factory=dict)
    cross_world_hooks: str = ""
    schedule_hints: dict[str, str] = Field(default_factory=dict)
    visual: VisualProfile

    current_location_id: str = DEFAULT_LOCATION_ID
    mood: str = "calm"
    mood_score: Score = 60
    energy: Score = 80
    resonance_stability: Score = 85
    current_activity: str = ""
    inner_monologue: str = ""
    short_term_goal: str = ""
    aftermath_hook: str = ""

    channel_bindings: list[ChannelBinding] = Field(default_factory=list)
    locked_fields: list[str] = Field(default_factory=list)

    @field_validator("channel_bindings")
    @classmethod
    def _single_enabled_primary(cls, bindings: list[ChannelBinding]) -> list[ChannelBinding]:
        """限制单角色启用主绑定数；会话冲突由持久化事务统一裁决。"""
        if sum(binding.enabled and binding.is_primary for binding in bindings) > 1:
            raise ValueError("同一角色只能启用一个主通道绑定")
        return bindings


class RelationEdge(ExtensibleModel):
    """有向好感与信任；玩家作为目标，角色互评分别存放。"""

    source_id: str
    target_id: str
    updated_at: str
    stage: RelationStage = "stranger"
    affection: Score = 0
    trust: Score = 0
    tags: list[str] = Field(default_factory=list)
    latest_impression: str = ""

    @model_validator(mode="after")
    def _check_endpoints(self) -> Self:
        """拒绝反向玩家边及自环；角色是否存在由存储层检查。"""
        if self.source_id == PLAYER_ID or self.source_id == self.target_id:
            raise ValueError("关系须从角色指向玩家或另一名角色")
        return self


class WorldEvent(ExtensibleModel):
    """可持久化的世界事件；移动计划与结算结果分别记录。"""

    id: str
    tick_id: NonNegativeInt
    world_time_iso: str
    region_id: str
    location_id: str
    scene_mode: SceneMode = "in_person"
    planned_moves: list[dict[str, Any]] = Field(default_factory=list)
    category: str
    title: str
    summary: str
    participants: list[str] = Field(default_factory=list)
    # 按约定记录 speaker_id、speaker_name、action、dialogue，供剧场回放。
    mini_scene: list[dict[str, Any]] = Field(default_factory=list)
    state_changes: dict[str, Any] = Field(default_factory=dict)
    is_milestone: bool = False
    is_public: bool = False
    trace: dict[str, Any] = Field(default_factory=dict)

    @field_validator("mini_scene")
    @classmethod
    def _check_dialogue(cls, turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """校验每轮剧场的四个核心文本字段，允许附带额外信息。"""
        required = ("speaker_id", "speaker_name", "action", "dialogue")
        for index, turn in enumerate(turns):
            if any(not isinstance(turn.get(field), str) for field in required):
                raise ValueError(f"剧场第 {index + 1} 轮须提供完整的发言者、动作和台词")
        return turns

    @model_validator(mode="after")
    def _check_scene_moves(self) -> Self:
        """远程连线无移动计划，实际结算还需核验同区可达性。"""
        if self.scene_mode == "remote" and self.planned_moves:
            raise ValueError("远程连线场景不能包含移动计划")
        return self


class StoryArc(ExtensibleModel):
    """持续推进的暗线；状态开放，进度保持在百分比范围内。"""

    id: str
    title: str
    premise: str
    status: str
    progress: Score = 0
    involved_characters: list[str] = Field(default_factory=list)
    current_beat: str = ""
    next_foreshadowing: str = ""
    locked_fields: list[str] = Field(default_factory=list)


class SecretDiary(ExtensibleModel):
    """仅归所属角色可见的私密日记，查询端负责知情隔离。"""

    id: str
    character_id: str
    world_date: str
    title: str
    content: str
    hidden_emotion: str = ""
    created_at: str

    @field_validator("world_date")
    @classmethod
    def _check_world_date(cls, value: str) -> str:
        """日记归属标准的游戏日，与现实写入时间分开。"""
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError("游戏日须采用 YYYY-MM-DD 格式")
        return value


class PlayerTodo(ExtensibleModel):
    """玩家和角色的约定，可用结构化游戏时间表达截止日期。"""

    id: str
    character_id: str
    content: str
    due_hint: str = ""
    due_time_iso: str | None = None
    status: TodoStatus = "pending"
    source_summary: str = ""
    created_at: str

    @field_validator("due_time_iso")
    @classmethod
    def _check_due_time(cls, value: str | None) -> str | None:
        """有明确期限才校验 ISO 时间；空值供玩家清除期限。"""
        if value is not None:
            _iso_offset(value)
        return value


_IntentLocationId = Annotated[str, Field(min_length=1, max_length=200)]
_IntentSourceHash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class NpcMovementFeedback(BaseModel):
    """已核对私聊原话和地图的内部动作，不属于玩家待办。"""

    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    kind: Literal["accept", "withdraw"]
    destination_location_id: _IntentLocationId | None
    source_message_hash: _IntentSourceHash

    @model_validator(mode="after")
    def _accept_requires_destination(self) -> Self:
        if self.kind == "accept" and self.destination_location_id is None:
            raise ValueError("接受邀请须指定目的地")
        return self


class NpcMovementIntent(BaseModel):
    """待导演考虑的 NPC 行程；无路径、聊天原文或已执行承诺。"""

    character_id: str
    destination_location_id: _IntentLocationId
    source_message_hash: _IntentSourceHash = Field(exclude=True, repr=False)


class PlayerProfile(ExtensibleModel):
    """唯一的玩家身份和家园锚点，家园引用由业务入口校验。"""

    id: str = Field(PLAYER_ID, frozen=True)
    name: str
    identity_title: str = ""
    bio: str = ""
    home_location_id: str = DEFAULT_LOCATION_ID
    appearance_hint: str = ""
    notes: str = ""

    @field_validator("id")
    @classmethod
    def _fixed_player_id(cls, value: str) -> str:
        """玩家身份固定使用全局玩家标识。"""
        if value != PLAYER_ID:
            raise ValueError("玩家档案须使用全局玩家标识")
        return value


class SettingFieldSpec(BaseModel):
    """声明七种控件之一；模型选择统一交给模型用途清单。"""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    key: str
    label: str = Field(min_length=1)  # 卡带作者填写面向玩家的中文名称。
    description: str = ""
    field_type: SettingType
    default: Any = None
    options: list[dict[str, str]] = Field(default_factory=list)
    min_val: float | None = None
    max_val: float | None = None

    @field_validator("options")
    @classmethod
    def _check_options(cls, options: list[dict[str, str]]) -> list[dict[str, str]]:
        """下拉项固定以 value 标记存储值、以 label 标记显示名。"""
        if any(option.keys() != {"value", "label"} for option in options):
            raise ValueError("设置选项须包含 value 和 label 两项")
        return options


class UIPanelSpec(BaseModel):
    """卡带面板的导航及加载信息，前端依据登记顺序装配。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str
    title: str
    icon: str
    order: int = 100
    module_js: str
    badge_key: str = ""


class LogRecord(BaseModel):
    """结构化日志行；日志实现须在落盘及发布前递归脱敏。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    ts_iso: str
    level: LogLevel
    module: str
    trace_id: str = ""
    event: str
    message: str
    detail: dict[str, Any] = Field(default_factory=dict)
    traceback: str = ""
