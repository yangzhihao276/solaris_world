# 《索拉里斯世界引擎》v2.0 开放式数据契约与存储规范（DATA_CONTRACT）

> 契约版本：`CONTRACT_VERSION = "2.0"`
> 核心设计哲学：**「核心字段强校验（零 Bug）+ 开放式 `ext` 扩展槽（永不锁死未来新玩法）」**
> 铁律：所有开发会话必须严格遵守本文档的字段名、表名与接口协议，禁止私自重命名核心字段。

---

## 一、开放式类型约定（告别写死枚举！）

> **大白话解释**：以前把天气写死成只有 5 种，以后鸣潮出新天气就报错。现在改为 **「内置推荐值 + 开放字符串」**——核心逻辑认识推荐值，同时允许未来新大区/新卡带自由定义新类型（例如 `"carnival_aurora"` 狂欢节极光、`"black_tide"` 潮蚀），完全不报错！

| 概念（中英文） | 内置推荐值（`constants.py`） | 是否允许扩展自定义值 |
|---|---|---|
| **角色来源** (`origin_type`) | `"native"`（原住民）/ `"visitor"`（异界来客） | 允许 |
| **活跃层级** (`active_tier`) | `"main"`（可私聊主角色）/ `"resident"`（常驻配角）/ `"cameo"`（偶遇配角）/ `"dormant"`（暂离休眠，封存档案与日记不参与推演） | 允许 |
| **关系阶段** (`stage`) | `"stranger"`（初识）/ `"acquaintance"`（熟识）/ `"trusted"`（信任）/ `"close"`（亲密）/ `"bonded"`（羁绊） | 核心 5 档固定顺序，额外标签放 `tags[]` |
| **时间流速模式** (`clock_mode`) | `"realtime"`（现实同步 1x）/ `"accelerated"`（倍速 Nx）/ `"paused"`（暂停） | 核心 3 档 |
| **天气类型** (`weather`) | `"clear"`（晴）/ `"cloudy"`（多云）/ `"rain"`（雨）/ `"retroact_rain"`（溯洄雨）/ `"tacet_storm"`（无音风暴） | **完全开放** |
| **地点类型** (`node_type`) | `"hub"`（主城枢纽）/ `"landmark"`（地标）/ `"wild"`（野外无音区）/ `"beacon"`（跨区中枢信标）/ `"safehouse"`（据点） | **完全开放** |
| **事件分类** (`category`) | `"daily"`（日常）/ `"social"`（社交波澜）/ `"crisis"`（无音区危机）/ `"arc"`（暗线）/ `"prologue"`（序幕）/ `"god_drop"`（造物主空投） | **完全开放**（如未来 `"moment"` 朋友圈、`"gift"` 送礼） |

---

## 二、核心 Pydantic v2 数据模型（`kernel/models.py`）

> 所有实体统一继承自 `ExtensibleModel`：`model_config = ConfigDict(extra="allow")` 且显式带 `ext: dict[str, Any] = Field(default_factory=dict)`，确保未来任何新卡带（背包、贝币、朋友圈、语音、战斗属性等）均可将私有数据安全存放在 `ext["<模组名>"]` 下，**永不破坏旧版本数据**。

### 1. 世界全局状态 `WorldState`
```python
class WorldState(ExtensibleModel):
    schema_version: str = "2.0"
    world_time_iso: str                      # 当前世界时间（ISO-8601 +08:00）
    clock_mode: Literal["realtime", "accelerated", "paused"] = "realtime"
    speed_multiplier: float = Field(1.0, ge=0.5, le=48.0)
    tick_interval_minutes: int = Field(90, ge=5, le=1440)
    tick_count: int = 0
    prologue_completed: bool = False         # 是否已完成第 0 幕序幕破冰
    debug_mode: bool = False                 # 开发者/调试模式（默认关闭保纯净；开启后解锁测试工具、底层Trace与实时日志台）
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"  # 日志记录级别
    dry_run_mode: bool = False               # 演练模式（需开启 debug_mode 生效）：仅后台完整预览，不向手机 VoceChat 真正推送消息/图片
    global_weather: str = "clear"
    player_location_id: str = "jinzhou_safehouse"
    # 防打扰与节奏控制（均可在前端「设置中心」热修改）
    quiet_hours_start: str = "01:00"         # 勿扰开始 (HH:MM)
    quiet_hours_end: str = "08:30"           # 勿扰结束 (HH:MM)
    max_proactive_per_day: int = Field(4, ge=0, le=30)     # 全局每日主动消息总闸（全员合计，防手机轰炸）
    max_images_per_day: int = Field(2, ge=0, le=15)        # 全局每日发图总闸（全员合计，控成本）
    proactive_cooldown_minutes: int = Field(120, ge=5, le=1440)  # 单角色主动冷却（按 character_id 独立计算，不互相连坐）
    max_unanswered_proactive: int = Field(2, ge=1, le=5)   # 单角色连续未回复停发上限（按 character_id 独立计算，不连坐他人）
    # 动态模型路由字典（按用途标签自由扩展！首发3项，未来新卡带可自动注册新用途）
    model_routes: dict[str, str] = Field(default_factory=lambda: {
        "director": "",   # 世界导演与推演模型（空=跟随AstrBot默认）
        "actor": "",      # 角色演绎与主动聊天模型
        "compiler": "",   # 记忆总结与Wiki/视频内容编译模型
    })
    # 各可插拔卡带的启停开关与自由配置
    enabled_modules: dict[str, bool] = Field(default_factory=lambda: {
        "mod_world_packs": True,
        "mod_director": True,
        "mod_chat_bridge": True,
        "mod_proactive": True,
        "mod_visual_nai": True,
        "mod_content_compiler": True,
    })
    module_settings: dict[str, dict[str, Any]] = Field(default_factory=dict)
    ext: dict[str, Any] = Field(default_factory=dict)
```

### 2. 地图大区 `RegionPack` 与地点节点 `LocationNode`
```python
class LocationNode(ExtensibleModel):
    id: str                                  # 全局唯一 ID，如 "jinzhou_panhua"
    region_id: str                           # 所属大区 ID，如 "jinzhou"
    name: str                                # 中文名，如 "攀花饭馆"
    subtitle: str = ""                       # 风味副标题
    x: float = Field(50.0, ge=0.0, le=100.0) # 归一化横坐标 (0~100)
    y: float = Field(50.0, ge=0.0, le=100.0) # 归一化纵坐标 (0~100)
    node_type: str = "landmark"              # hub / landmark / wild / beacon / safehouse / 自定义
    atmosphere: str                          # 场景氛围描写（供导演与视觉提示词）
    neighbors: list[str] = Field(default_factory=list)  # 相邻节点 ID（支持跨区信标直连）
    danger_level: int = Field(0, ge=0, le=5) # 残象危险等级 0~5
    current_weather: str | None = None       # 局部特殊天气（空=跟随全局）
    tacet_anomaly: bool = False              # 是否处于无音区波动（地图红脉冲警示）
    locked_fields: list[str] = Field(default_factory=list)  # 人工锁定字段，重编Wiki不覆盖
    ext: dict[str, Any] = Field(default_factory=dict)

class RegionPack(ExtensibleModel):
    id: str                                  # 如 "jinzhou" / "black_shores"
    name: str                                # 如 "瑝珑 · 今州"
    theme_accent: str = "#d4af37"            # 大区主氛围色（切换大区自动丝滑变色）
    theme_secondary: str = "#2fb8a6"         # 大区辅助点缀色
    background_image_url: str = ""           # 可选自定义大区背景底图（留空则显示默认等高线网格）
    description: str = ""
    locations: list[LocationNode] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    locked_fields: list[str] = Field(default_factory=list)
    ext: dict[str, Any] = Field(default_factory=dict)
```

### 3. 通用通道绑定 `ChannelBinding` + 角色档案 `CharacterProfile`
> **防锁死关键升级**：把 VoceChat 账号从角色字段里解耦成通用 `channel_bindings[]` 列表——现在填 1 条 `vocechat_dm` 私聊通道，未来随时给同一角色再挂一条 `vocechat_group` 群聊通道或 `onebot_qq` 通道，零重构！

```python
class ChannelBinding(ExtensibleModel):
    channel_type: str = "vocechat_dm"        # vocechat_dm / 未来 vocechat_group / onebot_qq
    enabled: bool = True
    bot_uid: int | None = None               # VoceChat 独立 Bot UID
    api_key: str = ""                        # Bot API Key（接口与日志均自动脱敏）
    target_id: str = ""                      # 目标玩家 UID（如 "1"）或未来群组 GID
    bound_session_umo: str = ""              # 绑定的 AstrBot 会话标识（控制台支持下拉点选，严格隔离旧 Bot 与 QQ）
    persona_mode: Literal["takeover", "append"] = "takeover"  # takeover=由索拉里斯全权接管人设(防两头维护) / append=仅追加世界状态卡
    ext: dict[str, Any] = Field(default_factory=dict)
```

> **唯一有效私聊绑定防冲突规则**：同一 `channel_type` 下，同一个非空 `bound_session_umo` 只能启用绑定给 **1 个角色**（同一角色可绑多个不同会话）。保存或启用绑定时在事务内检查唯一性，冲突则保留原绑定并返回 `HTTP 409 SESSION_BINDING_CONFLICT`，彻底防止手滑把同一个聊天框同时绑给两个角色导致抢答。

```python

class VisualProfile(ExtensibleModel):
    danbooru_name_hint: str                  # 对应 Danbooru 322条库中文检索名，如 "调月莉音"
    danbooru_tag: str = ""                   # 如 "rio (blue archive)"
    avatar_url: str = ""                     # 地图与面板头像路径（可选）
    signature_traits: str = ""               # 标志视觉特征（如莉音：黑直长、红瞳、光环若隐若现A）
    halo_mode: str = "none"                  # "none" / "subtle_reactive"(莉音A型) / "always"
    default_outfit: str = ""
    current_outfit: str = ""                 # 当前穿搭（防 NAI 发图瞬移换装）
    wardrobe: dict[str, str] = Field(default_factory=dict)
    ext: dict[str, Any] = Field(default_factory=dict)

class CharacterProfile(ExtensibleModel):
    id: str                                  # 如 "rio" / "jinhsi" / "changli" / "sanhua" / "yangyang" / "yinlin"
    name: str                                # 中文名，如 "调月莉音"
    title: str = ""
    active_tier: str = "resident"            # main / resident / cameo / dormant(暂离休眠)
    origin_type: str = "native"              # native / visitor
    origin_world: str = "索拉里斯-3"
    arrival_context: str = ""                # 穿越/现身契机
    world_knowledge: list[str] = Field(default_factory=list)  # 已解锁的索拉里斯认知词
    personality: str
    stage_guidelines: dict[str, str] = Field(default_factory=dict)  # 5 档关系发言尺度守则
    cross_world_hooks: str = ""              # 跨世界碰撞钩子（如散华视界察觉异界频率）
    schedule_hints: dict[str, str] = Field(default_factory=dict)
    visual: VisualProfile
    # 动态运行态
    current_location_id: str = "jinzhou_safehouse"
    mood: str = "calm"
    mood_score: int = Field(60, ge=0, le=100)
    energy: int = Field(80, ge=0, le=100)
    resonance_stability: int = Field(85, ge=0, le=100)
    current_activity: str = ""
    inner_monologue: str = ""
    # 通用通信通道绑定列表（配角留空，升格为主角色或进群时添加绑定项即可）
    channel_bindings: list[ChannelBinding] = Field(default_factory=list)
    locked_fields: list[str] = Field(default_factory=list)
    ext: dict[str, Any] = Field(default_factory=dict)  # 未来可直接挂 inventory / currency / traits
```

### 4. 关系边、事件、暗线、日记、待办与玩家档案
- **`RelationEdge`**：`source_id`, `target_id`, `stage`, `affection(0~100)`, `trust(0~100)`, `tags[]`, `latest_impression`, `updated_at`, `ext`
  - **唯一原子写入契约（防多卡带双写）**：`mod_director`、`mod_chat_bridge` 等一切卡带严禁直接 `UPDATE relations` 或覆盖角色动态值，必须统一调用 `kernel/database.py` 的原子方法 `apply_relation_delta(source_id, target_id, affection_delta, trust_delta, source_module, ...)`（SQLite `BEGIN IMMEDIATE` 事务内读改写 + 统一广播 `relation.changed`）；
  - **单次变动硬限幅**：导演结算 `affection_delta` / `trust_delta` 强制钳位 `[-12, +12]`，单次聊天闲置反哺更克制钳位 `[-8, +8]`；最终数值钳位 `[0, 100]`；
  - **升档阈值**：`acquaintance(25/25)` → `trusted(50/50)` → `close(72/70)` → `bonded(90/88)`，单次原子写入事务最多升/降 1 档（导演心跳与真诚私聊均按同一规则平稳推进，绝不跳档）。
- **`WorldEvent`**：`id`, `tick_id`, `world_time_iso`, `region_id`, `location_id`, `scene_mode: Literal["in_person", "remote"] = "in_person"`, `planned_moves: list[dict]`, `category`, `title`, `summary`, `participants[]`, `mini_scene: list[{speaker_id, speaker_name, action, dialogue}]`, `state_changes: dict`, `is_milestone: bool`, `is_public: bool = False`, `trace: dict`, `ext`
  - **防瞬移与原子同步硬约束**：`in_person` 场景要求参与者与场景同大区可达（跨区须经 `beacon` 显式写入 `planned_moves`）；结算时在同一个 SQLite 事务内同步写入事件、**先清理旧 `event_participants` 再写入新参与者索引**、并**同时更新 `characters.current_location_id` 列与该行 `data_json` 内的 `current_location_id`**，随后统一广播 `character.moved`。`remote` 场景（终端远程连线）若传入非空 `moves`，数据库原子写入入口直接抛出 `ValueError` 硬拒绝，绝不移动角色。
- **`StoryArc`**：`id`, `title`, `premise`, `status`, `progress(0~100)`, `involved_characters[]`, `current_beat`, `next_foreshadowing`, `locked_fields[]`, `ext`
- **`SecretDiary`**：`id`, `character_id`, `world_date`, `title`, `content`, `hidden_emotion`, `created_at`, `ext`
- **`PlayerTodo`**：`id`, `character_id`, `content`, `due_hint`, `due_time_iso?`, `status`, `source_summary`, `created_at`, `ext`
- **`PlayerProfile`**：`name`, `identity_title`, `bio`, `home_location_id`, `appearance_hint`, `notes`, `ext`

---

## 三、卡带声明式扩展协议（前端自动渲染核心！）

任何新卡带（含首发 6 张卡带和未来新卡带）只需在自己的 `WorldModule` 里返回以下两个轻对象，前端控制台和设置中心就会**自动长出它的界面和配置项**：

```python
class SettingFieldSpec(BaseModel):
    key: str                                 # 如 "daily_moment_limit"
    label: str                               # 中文名称（必填！萌新友好）
    description: str = ""                    # 大白话说明
    field_type: Literal["bool", "int", "float", "string", "text", "select", "time", "provider"]
    default: Any = None
    options: list[dict[str, str]] = []       # [{"value": "...", "label": "中文显示"}]
    min_val: float | None = None
    max_val: float | None = None

class UIPanelSpec(BaseModel):
    id: str                                  # 如 "map" / "chronicle" / "moments"
    title: str                               # 中文菜单标题
    icon: str                                # 内置图标名，如 "compass" / "book" / "users"
    order: int = 100                         # 菜单排序
    module_js: str                           # 相对前端模块路径，如 "./js/panels/chronicle.js"
    badge_key: str = ""                      # 可选：顶部数字角标键名（如待审批草案数）
```

---

## 四、SQLite 数据库与自动版本迁移（`kernel/migrations/001_init.sql`）

路径：`/home/bot/AstrBot/data/plugin_data/astrbot_plugin_solaris_world/world.db`（开启 `PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;`）

- **自动版本迁移表** `schema_migrations(version INT PK, applied_at TEXT)`：未来升级需要加新表时，只需放 `002_xxx.sql`，启动自动按顺序在**单个原子事务内**执行迁移 SQL 并登记版本号（禁止用会隐式自动提交的 `executescript()`），失败整份回滚，**绝不删库重来**！
- **时光机快照与安全读档边界**：
  - `rollback_snapshot(snapshot_id)` 必须**先确认目标快照存在**（不存在直接抛出 `KeyError`/`ValueError`，绝不生成空备份假成功），确认存在后再自动生成回滚前安全备份；
  - **读档只回滚剧情，保留现实运行设置与密钥**：读档仅恢复剧情世界数据（世界时钟/天气/进度、地图节点、角色剧情运行态与坐标、关系边、事件与参与者、日结、暗线、日记、剧情待办），**保留**你的运行配置（`model_routes`、`debug_mode`、`log_level`、勿扰与限频、卡带启停）、角色的 `channel_bindings`（VoceChat Bot API Key 与绑定会话）以及 `proactive_logs` 已送达记录，避免一读档就把刚配好的密钥抹没！
- **通用模组扩展表** `module_kv(namespace TEXT, key TEXT, value_json TEXT, updated_at TEXT, PRIMARY KEY(namespace, key))`：未来新增轻量卡带（如 `mod_memory_recall` 旧事检索、朋友圈、背包、签到统计）连新表都不用建就能直接读写持久化数据！
- **核心业务表（带复合索引）**：`world_state`、`player_profile`、`regions`、`locations(idx_loc_region)`、`characters(idx_char_loc, idx_char_tier)`、`relations(idx_rel_target)`、`events(idx_evt_time, idx_evt_milestone)`、**`event_participants(event_id TEXT, character_id TEXT, PRIMARY KEY(event_id, character_id))` 附索引 `idx_ep_char(character_id, event_id)`**、`daily_summaries`、`story_arcs(idx_arc_status)`、`secret_diaries(idx_diary_char_date)`、`todos(idx_todo_active)`、`proactive_logs(idx_proactive_char_day)`、`snapshots(idx_snap_time)`、`compiler_drafts(idx_draft_status)`。
- **多角色记忆隔离铁律（防越权知情/失忆）**：
  1. **L1 亲历事件**：私聊角色 X 时，通过 `event_participants` 索引仅取 X 亲历的近 6 条事件 + 同大区 `is_public=True` 公开大事件；
  2. **L2 日结与日记严格分家**：全局 `daily_summaries` 仅汇总公开/世界层面纪要，**严禁收录任何角色的私密日记**；私聊角色 X 时仅额外读取 **X 本人**的近 3 篇 `secret_diaries`；
  3. **L3 永久里程碑**：仅注入 X 亲历的或 `is_public=True` 的里程碑。

---

## 五、跨会话铁契约（`kernel/contracts.py`）、结构化日志与本地素材路径

1. **事件与协议铁契约（`kernel/contracts.py`）**：
   - 在 Session 1 统一定义 `EventNames` 常量类（涵盖 12 个标准事件名）、全部事件的强类型 Pydantic 载荷模型，以及三个 `Protocol` 接口，Session 2～7 严禁手写事件名字符串或自造字典键：
     - `ProactiveRequestedPayload`：必含 `character_id`, `event_id`, `reason`, `urgency`, `dry_run`, `trace_id`；
     - `ChatBeforeLLMPayload`：必含 `character_id`, `session_umo`, `persona_mode`, `is_face_to_face`, `character_memory_digest`（按角色隔离后的亲历事件 + 仅本人日记要点 + 个人里程碑）；
     - `ChannelAdapter` Protocol（**无状态接口**）：`send_text(binding: ChannelBinding, text: str)`、`send_image(binding: ChannelBinding, image_bytes: bytes, filename: str, caption: str = "")`、`health_check(binding: ChannelBinding)`、`send_test_handshake(binding: ChannelBinding)`——严禁在适配器实例 `self` 上缓存单角色 `api_key`！
     - `MediaProvider`、`ContentSource` 均定义对应强类型 `Protocol`。
2. **结构化滚动日志模型（`LogRecord` & `kernel/logger.py`）**：
   - 字段：`ts_iso`、`level`（`DEBUG`/`INFO`/`WARNING`/`ERROR`）、`module`（如 `mod_director`）、`trace_id`（串联单次推演/推送/编译完整链路）、`event`、`message`（萌新易懂的中文说明）、`detail: dict`、`traceback: str = ""`；
   - 存储位置：`/home/bot/AstrBot/data/plugin_data/astrbot_plugin_solaris_world/logs/solaris.log.jsonl`（单文件最大 `5 MB`，自动轮转保留最近 `5` 份，总占用 ≤ 25 MB）+ 内存环形缓冲（最近 `500` 条，面板查询 `< 5ms`），同时桥接输出到 AstrBot 主日志；
   - **强制脱敏与轮转铁律**：
     - 落盘、回传前端及导出排障包前，不仅对 `detail` 递归脱敏，还对 **`message`、`traceback` 与导出文本中的内嵌凭据**（`api_key=...`、`x-api-key: ...`、`Bearer ...`、`token=...`、`secret=...`、`sk-...`、`tvly-...`、`ghp_/gho_...`）精准掩码为 `***REDACTED***`，**绝不误杀普通中文长句**；
     - 轮转按 **UTF-8 字节数**计算（单文件 ≤ 5MB，当前文件 + 历史轮转文件严格总计 ≤ 5 份，上限 25MB）；读取尾部日志须正确支持 `< 64KB` 小文件，绝不返回空字符串。
3. **本地静态素材目录（防外链裂图）**：
   - 目录：`/home/bot/AstrBot/data/plugin_data/astrbot_plugin_solaris_world/assets/`（供角色头像与自定义大区手绘底图安全本地托管；仅允许 `png/jpg/jpeg/webp`，单文件 ≤ 5MB，严格防路径穿越）。
