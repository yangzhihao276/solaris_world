"""持久化实体与 Manifest 声明。内核只解释契约字段，卡带按模块名读写 ext。"""

from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


Score = Annotated[int, Field(ge=0, le=100)]
Stage = Literal['stranger', 'acquaintance', 'trusted', 'close', 'bonded']
SceneMode = Literal['in_person', 'remote']
PersonaMode = Literal['takeover', 'append']
LogLevel = Literal['DEBUG', 'INFO', 'WARNING', 'ERROR']
WallTime = Annotated[str, Field(pattern=r'^(?:[01][0-9]|2[0-3]):[0-5][0-9]$')]


class ExtensibleModel(BaseModel):
    """保留旧存档中的未知键。新扩展写入 ext[模块名]；世界扩展按 story/runtime 区分读档策略。"""

    model_config = ConfigDict(extra='allow')
    ext: dict[str, Any] = Field(default_factory=dict)


class WorldState(ExtensibleModel):
    schema_version: str = '2.0'
    world_time_iso: str
    clock_mode: Literal['realtime', 'accelerated', 'paused'] = 'realtime'
    speed_multiplier: float = Field(1.0, ge=1, le=48)
    tick_interval_minutes: int = Field(90, ge=5, le=1440)
    tick_count: int = 0
    prologue_completed: bool = False
    debug_mode: bool = False
    log_level: LogLevel = 'INFO'
    dry_run_mode: bool = False
    low_power_enabled: bool = True
    low_power_idle_hours: int = Field(48, gt=0)
    low_power_multiplier: float = Field(3.0, ge=1, le=48)
    last_player_activity_at_iso: str = ''
    global_weather: str = 'clear'
    player_location_id: str = 'jinzhou_safehouse'
    quiet_hours_start: WallTime = '01:00'
    quiet_hours_end: WallTime = '08:30'
    max_proactive_per_day: int = Field(4, ge=0, le=30)
    max_images_per_day: int = Field(2, ge=0, le=15)
    proactive_cooldown_minutes: int = Field(120, ge=5, le=1440)
    max_unanswered_proactive: int = Field(2, ge=1, le=5)
    chat_idle_summary_minutes: int = Field(10, ge=1, le=120)
    model_routes: dict[str, str] = Field(default_factory=lambda: dict.fromkeys(('director', 'actor', 'compiler'), ''))
    enabled_modules: dict[str, bool] = Field(default_factory=lambda: dict.fromkeys((
        'mod_world_packs', 'mod_director', 'mod_chat_bridge', 'mod_content_compiler',
        'mod_proactive', 'mod_visual_nai',
    ), True))
    module_settings: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @field_validator('world_time_iso')
    @classmethod
    def validate_world_time(cls, value: str) -> str:
        if datetime.fromisoformat(value).utcoffset() != timedelta(hours=8):
            raise ValueError('世界时间须包含 +08:00 时区')
        return value

    @model_validator(mode='after')
    def gate_dry_run(self):
        if not self.debug_mode:
            self.dry_run_mode = False
        return self


class LocationNode(ExtensibleModel):
    id: str
    region_id: str
    name: str
    subtitle: str = ''
    x: float = Field(50.0, ge=0, le=100)
    y: float = Field(50.0, ge=0, le=100)
    node_type: str = 'landmark'
    atmosphere: str
    neighbors: list[str] = Field(default_factory=list)
    danger_level: int = Field(0, ge=0, le=5)
    current_weather: str | None = None
    tacet_anomaly: bool = False
    locked_fields: list[str] = Field(default_factory=list)


class RegionPack(ExtensibleModel):
    id: str
    name: str
    theme_accent: str = '#d4af37'
    theme_secondary: str = '#2fb8a6'
    background_image_url: str = ''
    description: str = ''
    locations: list[LocationNode] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    locked_fields: list[str] = Field(default_factory=list)


class ChannelBinding(ExtensibleModel):
    channel_type: str = 'vocechat_dm'
    enabled: bool = True
    is_primary: bool = False
    bot_uid: int | None = None
    api_key: str = Field('', repr=False)
    target_id: str = ''
    bound_session_umo: str = ''
    persona_mode: PersonaMode = 'takeover'


class VisualProfile(ExtensibleModel):
    danbooru_name_hint: str
    danbooru_tag: str = ''
    avatar_url: str = ''
    signature_traits: str = ''
    halo_mode: str = 'none'
    default_outfit: str = ''
    current_outfit: str = ''
    wardrobe: dict[str, str] = Field(default_factory=dict)


class CharacterProfile(ExtensibleModel):
    id: str
    name: str
    title: str = ''
    active_tier: str = 'resident'
    origin_type: str = 'native'
    origin_world: str = '索拉里斯-3'
    arrival_context: str = ''
    world_knowledge: list[str] = Field(default_factory=list)
    personality: str
    stage_guidelines: dict[str, str] = Field(default_factory=dict)
    cross_world_hooks: str = ''
    schedule_hints: dict[str, str] = Field(default_factory=dict)
    visual: VisualProfile
    current_location_id: str = 'jinzhou_safehouse'
    mood: str = 'calm'
    mood_score: Score = 60
    energy: Score = 80
    resonance_stability: Score = 85
    current_activity: str = ''
    inner_monologue: str = ''
    short_term_goal: str = ''
    aftermath_hook: str = ''
    channel_bindings: list[ChannelBinding] = Field(default_factory=list)
    locked_fields: list[str] = Field(default_factory=list)

    @field_validator('channel_bindings')
    @classmethod
    def validate_bindings(cls, bindings: list[ChannelBinding]) -> list[ChannelBinding]:
        if sum(b.enabled and b.is_primary for b in bindings) > 1:
            raise ValueError('每个角色最多启用一个主绑定')
        keys = [(b.channel_type, b.bound_session_umo) for b in bindings if b.bound_session_umo]
        if len(keys) != len(set(keys)):
            raise ValueError('同一角色的通道与会话绑定重复')
        return bindings


class RelationEdge(ExtensibleModel):
    source_id: str
    target_id: str
    stage: Stage
    affection: Score
    trust: Score
    tags: list[str] = Field(default_factory=list)
    latest_impression: str
    updated_at: str

    @field_validator('source_id')
    @classmethod
    def require_character_source(cls, value: str) -> str:
        if value == 'player':
            raise ValueError('玩家只能作为关系边的目标')
        return value


class SceneLine(ExtensibleModel):
    speaker_id: str
    speaker_name: str
    action: str
    dialogue: str


class WorldEvent(ExtensibleModel):
    id: str
    tick_id: int
    world_time_iso: str
    region_id: str
    location_id: str
    scene_mode: SceneMode = 'in_person'
    planned_moves: list[dict] = Field(default_factory=list)
    category: str
    title: str
    summary: str
    participants: list[str]
    mini_scene: list[SceneLine]
    state_changes: dict[str, Any]
    is_milestone: bool
    is_public: bool = False
    trace: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode='after')
    def validate_moves(self):
        if self.scene_mode == 'remote' and self.planned_moves:
            raise ValueError('远程剧场不能移动角色')
        return self


class StoryArc(ExtensibleModel):
    id: str
    title: str
    premise: str
    status: str
    progress: Score
    involved_characters: list[str]
    current_beat: str
    next_foreshadowing: str
    locked_fields: list[str] = Field(default_factory=list)


class SecretDiary(ExtensibleModel):
    id: str
    character_id: str
    world_date: str
    title: str
    content: str
    hidden_emotion: str
    created_at: str


class PlayerTodo(ExtensibleModel):
    id: str
    character_id: str
    content: str
    due_hint: str
    due_time_iso: str | None = None
    status: str
    source_summary: str
    created_at: str


class PlayerProfile(ExtensibleModel):
    id: str = 'player'
    name: str
    identity_title: str
    bio: str
    home_location_id: str
    appearance_hint: str
    notes: str


class SettingFieldSpec(BaseModel):
    key: str
    label: str = Field(min_length=1)
    description: str = ''
    field_type: Literal['bool', 'int', 'float', 'string', 'text', 'select', 'time']
    default: Any = None
    options: list[dict[str, str]] = Field(default_factory=list)
    min_val: float | None = None
    max_val: float | None = None


class UIPanelSpec(BaseModel):
    id: str
    title: str
    icon: str
    order: int = 100
    module_js: str
    badge_key: str = ''


class LogRecord(BaseModel):
    ts_iso: str
    level: LogLevel
    module: str
    trace_id: str
    event: str
    message: str
    detail: dict[str, Any] = Field(default_factory=dict)
    traceback: str = ''
