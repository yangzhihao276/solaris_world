# 《索拉里斯世界引擎》v2.0 开放式数据契约与存储规范（DATA_CONTRACT）

> 契约版本：`CONTRACT_VERSION = "2.0"`
> 核心设计哲学：**「核心字段强校验（尽量少 Bug）+ 开放式 `ext` 扩展槽（永不锁死未来新玩法）」**
> 铁律：所有开发会话必须严格遵守本文档的字段名、表名、事件载荷与接口协议，禁止私自重命名核心字段。

---

## 一、开放式类型约定（告别写死枚举！）

> **大白话解释**：以前把天气写死成只有 5 种，以后鸣潮出新天气就报错。现在改为 **「内置推荐值 + 开放字符串」**——核心逻辑认识推荐值，同时允许未来新大区/新卡带自由定义新类型（例如 `"carnival_aurora"` 狂欢节极光、`"black_tide"` 潮蚀），完全不报错！

| 概念（中英文） | 内置推荐值（统一放在 `kernel/contracts.py`） | 是否允许扩展自定义值 |
|---|---|---|
| **角色来源** (`origin_type`) | `"native"`（原住民）/ `"visitor"`（异界来客） | 允许 |
| **活跃层级** (`active_tier`) | `"main"`（可私聊主角色）/ `"resident"`（常驻配角）/ `"cameo"`（偶遇配角）/ `"dormant"`（暂离休眠，封存档案与日记不参与推演） | 允许 |
| **关系阶段** (`stage`) | `"stranger"`（初识）/ `"acquaintance"`（熟识）/ `"trusted"`（信任）/ `"close"`（亲密）/ `"bonded"`（羁绊） | 核心 5 档固定顺序，额外标签放 `tags[]` |
| **时间流速模式** (`clock_mode`) | `"realtime"`（现实同步 1x）/ `"accelerated"`（倍速 1x～48x）/ `"paused"`（暂停） | 核心 3 档 |
| **天气类型** (`weather`) | `"clear"`（晴）/ `"cloudy"`（多云）/ `"rain"`（雨）/ `"retroact_rain"`（溯洄雨）/ `"tacet_storm"`（无音风暴） | **完全开放** |
| **地点类型** (`node_type`) | `"hub"`（主城枢纽）/ `"landmark"`（地标）/ `"wild"`（野外无音区）/ `"beacon"`（跨区中枢信标）/ `"safehouse"`（据点） | **完全开放** |
| **事件分类** (`category`) | `"daily"`（日常）/ `"social"`（社交波澜）/ `"crisis"`（无音区危机）/ `"arc"`（暗线）/ `"prologue"`（序幕）/ `"god_drop"`（造物主空投） | **完全开放**（如未来 `"moment"` 朋友圈、`"gift"` 送礼） |

### 极简启动配置项（`_conf_schema.json` · 放在 AstrBot 插件后台配置页）
为了不让用户在两处重复配参数，`_conf_schema.json` 只放以下 **4 个启动级中文配置项**（其余世界规则与模型路由全在控制台「设置中心」热修改）：
1. `enabled`（**启用索拉里斯世界引擎**，布尔值，默认 `true`）；
2. `vocechat_base_url`（**VoceChat 本机发信接口地址**，字符串，默认 `"http://127.0.0.1:3000"`）；
3. `danbooru_cache_path`（**Danbooru 标签库只读缓存路径**，字符串，默认 `""` 留空时自动按插件相对目录推导 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_danbooru_lookup/cache.json`）；
4. `auto_start_heartbeat`（**插件启动后自动开启世界心跳**，布尔值，默认 `true`）。

---

## 二、核心 Pydantic v2 数据模型（`kernel/models.py`）

> 所有实体统一继承自 `ExtensibleModel`：`model_config = ConfigDict(extra="allow")` 且显式带 `ext: dict[str, Any] = Field(default_factory=dict)`，确保未来任何新卡带（背包、贝币、朋友圈、语音、战斗属性等）均可将私有数据安全存放在 `ext["<模组名>"]` 下，**永不破坏旧版本数据**。

### 1. 世界全局状态 `WorldState` 与「双时钟口径铁律」
```python
class WorldState(ExtensibleModel):
    schema_version: str = "2.0"
    world_time_iso: str                      # 当前游戏世界时间（ISO-8601 +08:00）
    clock_mode: Literal["realtime", "accelerated", "paused"] = "realtime"
    speed_multiplier: float = Field(1.0, ge=1.0, le=48.0)  # 倍速范围 1.0x~48.0x（不支持减速）
    tick_interval_minutes: int = Field(90, ge=5, le=1440)  # 【按现实墙钟】后台心跳唤醒间隔（分钟）
    tick_count: int = 0
    prologue_completed: bool = False         # 是否已完成第 0 幕序幕破冰
    debug_mode: bool = False                 # 开发者/调试模式（默认关闭保纯净；开启后解锁测试工具、底层Trace与实时日志台）
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"  # 日志记录级别
    dry_run_mode: bool = False               # 演练模式（需开启 debug_mode 生效）：仅后台完整预览，不向手机真正推送消息/图片
    global_weather: str = "clear"
    player_location_id: str = "jinzhou_safehouse"  # 首发默认值；若当前内容包无此节点，导入校验自动回退首个安全屋/枢纽并记警告
    # 防打扰与节奏控制（均可在前端「设置中心」热修改）
    quiet_hours_start: str = "01:00"         # 【按现实墙钟】勿扰开始 (HH:MM)
    quiet_hours_end: str = "08:30"           # 【按现实墙钟】勿扰结束 (HH:MM)
    max_proactive_per_day: int = Field(4, ge=0, le=30)      # 【按现实墙钟自然日】全局每日主动消息总闸（全员合计）
    max_images_per_day: int = Field(2, ge=0, le=15)         # 【按现实墙钟自然日】全局每日发图总闸（全员合计）
    proactive_cooldown_minutes: int = Field(120, ge=5, le=1440)  # 【按现实墙钟】单角色主动冷却（按 character_id 独立计算）
    max_unanswered_proactive: int = Field(2, ge=1, le=5)    # 单角色连续未回复停发上限（按 character_id 独立计算）
    chat_idle_summary_minutes: int = Field(10, ge=1, le=120) # 【按现实墙钟】对话闲置多久触发反哺总结（有新消息重置倒计时）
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

> **双时钟口径铁律（解决 48x 倍速下配额与日结爆炸问题）**：
> | 时间基准 | 受控功能与配置项 | 原因与防爆规则 |
> |---|---|---|
> | **现实墙钟时间（你手机时钟，+08:00）** | `quiet_hours_start/end`（勿扰时段）、`max_proactive_per_day`（每日主动总闸）、`max_images_per_day`（每日发图总闸）、`proactive_cooldown_minutes`（单角色冷却）、`tick_interval_minutes`（心跳唤醒间隔）、`chat_idle_summary_minutes`（闲置反哺倒计时） | 保护玩家手机与睡眠，并防止开 48 倍速后每 1.8 分钟狂调大模型烧穿额度 |
> | **游戏世界日历（`world_time_iso`）** | `world.day.ended` 触发的 L2 公开日结、主角色私密日记、每日自动快照 | 贴合剧情世界日期演进；**防爆阀**：当高倍速导致单次心跳跨越多个世界日时，仅合并触发 **1 次** `world.day.ended`（生成 1 份跨日合并日结、每主角色 1 篇日记与 1 份自动快照），绝不循环连刷 48 份 |
> | **停机重启追赶规则** | 服务维护/重启后重新启动心跳 | `clock.py` 平滑对齐至当前现实时间，**最多仅补跑 1 次推演**，严禁 `while` 循环补跑停机期间漏掉的全部心跳 |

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
    background_image_url: str = ""           # 自定义大区底图：本地上传统一存 "asset://<asset_name>"，留空显示默认等高线网格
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
    persona_mode: Literal["takeover", "append"] = "takeover"  # takeover=前置全权接管人设并保留长期记忆块 / append=仅追加世界状态卡
    ext: dict[str, Any] = Field(default_factory=dict)
```

> **唯一有效私聊绑定防冲突规则**：同一 `channel_type` 下，同一个非空 `bound_session_umo` 只能启用绑定给 **1 个角色**（同一角色可绑多个不同会话）。**仅统计 `enabled=True`（启用中）且非空的绑定，已停用（`enabled=False`）的绑定不占唯一名额。** 保存或启用绑定时在事务内校验唯一性，冲突则保留原绑定并返回 `HTTP 409 SESSION_BINDING_CONFLICT`。

```python
class VisualProfile(ExtensibleModel):
    danbooru_name_hint: str                  # 对应 Danbooru 322条库中文检索名，如 "调月莉音"
    danbooru_tag: str = ""                   # 如 "rio (blue archive)"
    avatar_url: str = ""                     # 头像路径：本地上传统一存 "asset://<asset_name>"，外链直接存 URL，留空用默认占位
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

### 4. 关系边（含玩家身份铁律）、事件、暗线、日记、待办与玩家档案
- **`RelationEdge`**：`source_id`, `target_id`, `stage`, `affection(0~100)`, `trust(0~100)`, `tags[]`, `latest_impression`, `updated_at`, `ext`
  - **玩家身份与关系边方向铁律（全项目唯一标准）**：
    - 在 `kernel/contracts.py` 定义全局常量 `PLAYER_ID = "player"`；
    - **角色 ↔ 玩家的关系**：统一**单向存储 1 条记录**，`source_id = <character_id>`、`target_id = "player"`（语义为“该角色对玩家的好感度与信任度”），严禁反写为 `player → character` 导致查不到或无法升档；
    - **角色 ↔ 角色的关系（NPC 互评）**：同表共存，`source_id = <char_a>`、`target_id = <char_b>`（例如 `sanhua → rio`）；
  - **唯一原子写入契约（单点限幅 + 单点广播）**：`mod_director`、`mod_chat_bridge` 等一切卡带严禁直接 `UPDATE relations` 或在模型路由层擅自限幅，必须统一调用 `kernel/database.py` 的原子方法 `apply_relation_delta(source_id, target_id, affection_delta, trust_delta, source_module, ...)`（SQLite `BEGIN IMMEDIATE` 事务内读改写 + 统一广播 1 次 `relation.changed`）；
  - **单次变动硬限幅（仅数据库单点执行）**：导演结算（`source_module="mod_director"`）强制钳位 `[-12, +12]`，单次聊天闲置反哺（`source_module="mod_chat_bridge"`）更克制钳位 `[-8, +8]`；最终数值钳位 `[0, 100]`；
  - **升档阈值**：`acquaintance(25/25)` → `trusted(50/50)` → `close(72/70)` → `bonded(90/88)`，单次原子写入事务最多升/降 1 档，绝不跳档。
- **`WorldEvent`**：`id`, `tick_id`, `world_time_iso`, `region_id`, `location_id`, `scene_mode: Literal["in_person", "remote"] = "in_person"`, `planned_moves: list[dict]`, `category`, `title`, `summary`, `participants[]`, `mini_scene: list[{speaker_id, speaker_name, action, dialogue}]`, `state_changes: dict`, `is_milestone: bool`, `is_public: bool = False`, `trace: dict`, `ext`
  - **防瞬移与原子同步硬约束**：`in_person` 场景要求参与者与场景同大区可达（跨区须经 `beacon` 显式写入 `planned_moves`）；结算时在同一个 SQLite 事务内同步写入事件、**先清理旧 `event_participants` 再写入新参与者索引**、并**同时更新 `characters.current_location_id` 列与该行 `data_json` 内的 `current_location_id`**，随后统一单点广播 `character.moved`。`remote` 场景若传入非空 `moves`，数据库原子写入入口直接抛出 `ValueError` 硬拒绝，绝不移动角色。
- **`StoryArc`**：`id`, `title`, `premise`, `status`, `progress(0~100)`, `involved_characters[]`, `current_beat`, `next_foreshadowing`, `locked_fields[]`, `ext`
- **`SecretDiary`**：`id`, `character_id`, `world_date`, `title`, `content`, `hidden_emotion`, `created_at`, `ext`
- **`PlayerTodo`**：`id`, `character_id`, `content`, `due_hint`, `due_time_iso?`, `status`, `source_summary`, `created_at`, `ext`
- **`PlayerProfile`**：`id: str = "player"`, `name`, `identity_title`, `bio`, `home_location_id`, `appearance_hint`, `notes`, `ext`

---

## 三、卡带声明式扩展协议（前端自动渲染核心！）

任何新卡带（含首发 6 张卡带和未来新卡带）只需在自己的 `WorldModule` 里返回以下轻对象，前端控制台和设置中心就会**自动长出它的界面和配置项**（所有 AI 模型下拉统一由 `manifest.llm_purposes` 渲染，不再重复提供 `"provider"` 字段类型）：

```python
class SettingFieldSpec(BaseModel):
    key: str                                 # 如 "daily_moment_limit"
    label: str                               # 中文名称（必填！萌新友好）
    description: str = ""                    # 大白话说明
    field_type: Literal["bool", "int", "float", "string", "text", "select", "time"]
    default: Any = None
    options: list[dict[str, str]] = Field(default_factory=list)  # [{"value": "...", "label": "中文显示"}]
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

## 四、SQLite 数据库、自动迁移与 16 表精准安全读档（`kernel/migrations/001_init.sql`）

> **存储路径（跨平台自动推导）**：默认推导为 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_solaris_world/world.db`（严禁在代码中写死 Linux 绝对路径；开启 `PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;`）。

### 1. 自动版本迁移与核心 16 张表
- **自动版本迁移表** `schema_migrations(version INT PK, applied_at TEXT)`：未来升级只需放 `002_xxx.sql`，启动自动按顺序在**单个原子事务内**执行迁移 SQL 并登记版本号（禁止用会隐式自动提交的 `executescript()`），失败整份回滚。
- **通用模组扩展表** `module_kv(namespace TEXT, key TEXT, value_json TEXT, updated_at TEXT, PRIMARY KEY(namespace, key))`：未来新增轻量卡带无需新建表即可持久化数据。
- **核心业务表与索引**：
  - `world_state`、`player_profile`、`regions`、`locations(idx_loc_region)`、`characters(idx_char_loc, idx_char_tier)`、`relations(idx_rel_target)`、`events(idx_evt_time, idx_evt_milestone)`、**`event_participants(event_id TEXT, character_id TEXT, PRIMARY KEY(event_id, character_id))` 附索引 `idx_ep_char(character_id, event_id)`**、`daily_summaries`、`story_arcs(idx_arc_status)`、`secret_diaries(idx_diary_char_date)`、`todos(idx_todo_active)`、`snapshots(idx_snap_time)`（含 `is_auto INTEGER NOT NULL DEFAULT 0` 字段区分自动/手动快照）、`compiler_drafts(idx_draft_status)`；
  - **`proactive_logs`（主动联系与配图记录表 · 完整字段定死）**：
    - 字段：`id INTEGER PK AUTOINCREMENT`、`character_id TEXT NOT NULL`、`event_id TEXT DEFAULT ''`、`kind TEXT NOT NULL DEFAULT 'text'`（`"text"` 或 `"image"`）、`status TEXT NOT NULL DEFAULT 'sent'`（`"sent"` / `"skipped"` / `"dry_run"` / `"failed"`）、`reason TEXT DEFAULT ''`（发送理由或跳过原因如勿扰/冷却/达上限）、`summary TEXT DEFAULT ''`、`sent_at_iso TEXT NOT NULL`（现实墙钟 ISO 时间，用于计算 `proactive_cooldown_minutes`）、`wall_date TEXT NOT NULL`（现实墙钟日期 `YYYY-MM-DD`，用于统计每日文字/发图配额）、`is_dry_run INTEGER NOT NULL DEFAULT 0`、`answered INTEGER NOT NULL DEFAULT 0`（玩家发言后由 `mod_proactive` 订阅 `chat.before_llm` 置为 `1` 清零未回复计数）、`trace_id TEXT DEFAULT ''`；
    - 索引：`idx_proactive_char_wall(character_id, wall_date, sent_at_iso)` 与 `idx_proactive_kind_wall(kind, wall_date, status)`。

### 2. 时光机快照保留策略与 16 表精准安全读档清单
- **快照保留与清理策略**：
  - **每日自动快照**（`is_auto = 1`）：仅保留最近 **14 份**，生成新自动快照时同事务自动滚动清理超出的最旧自动快照，防止数据库无限膨胀；
  - **手动快照**（`is_auto = 0`）：**永久保留**，并支持用户在控制台通过 `POST console/snapshots/delete` 按需手动删除；
  - `rollback_snapshot(snapshot_id)` 必须**先确认目标快照存在**（不存在直接抛出 `KeyError`/`ValueError` 供接口返回 `404`，绝不生成空备份），确认存在后再自动生成回滚前安全备份。
- **16 张表逐表读档归属清单（铁律，消除灰色地带）**：

| 表名（中文） | 读档策略 | 精确字段边界说明 |
|---|---|---|
| `world_state`（世界全局状态） | **部分回滚 + 部分保留** | **回滚**：`world_time_iso`、`clock_mode`、`speed_multiplier`、`tick_count`、`prologue_completed`、`global_weather`、`player_location_id`；<br>**保留**：`model_routes`、`debug_mode`、`log_level`、`dry_run_mode`、`quiet_hours_*`、`max_*`、`proactive_cooldown_minutes`、`tick_interval_minutes`、`chat_idle_summary_minutes`、`enabled_modules`、`module_settings` |
| `characters`（角色档案） | **回滚剧情 + 保留通道与本地头像** | 回滚位置/心情/精力/稳定度/活动/心声/认知词/穿搭；对快照中仍存在的角色，**保留**最新 `channel_bindings` 与本地 `"asset://..."` `visual.avatar_url`（存档后新增且快照不存在的角色自然随回滚移除） |
| `regions`（大区信息） | **回滚 + 保留本地底图** | 回滚大区数据，对快照中仍存在的大区**保留**当前本地 `"asset://..."` `background_image_url` |
| `locations`、`relations`、`events`、`event_participants`、`daily_summaries`、`story_arcs`、`secret_diaries`、`todos`（8 张纯剧情表） | **完整回滚** | 严格恢复至存档时刻的世界剧情状态 |
| `player_profile`（玩家档案） | **保留** | 不抹除玩家最新修改的个人档案 |
| `proactive_logs`（主动联系与发图日志） | **保留** | 已推到手机的消息与当日现实配额不可时光倒流 |
| `compiler_drafts`（待审 Wiki 草案） | **保留** | 保留尚未审批入库的编译草案 |
| `module_kv`（通用模组扩展表） | **保留** | 避免误删未来扩展卡带的独立持久化数据 |
| `snapshots`、`schema_migrations`（2 张基础设施表） | **保留** | 快照历史与版本迁移表绝不回滚 |

### 3. 多角色记忆隔离铁律（防越权知情/失忆）
1. **L1 短期事件（导演与私聊明确分工）**：
   - 世界导演推演读取全局**近 8 条**事件；
   - 私聊角色 X 时，通过 `event_participants` 索引仅取 X 亲历的**近 6 条**事件 + 同大区 `is_public=True` 公开大事件；
2. **L2 日结与日记严格分家**：全局 `daily_summaries` 仅汇总公开/世界层面纪要（近 7 天），**严禁收录任何角色的私密日记**；私聊角色 X 时仅额外读取 **X 本人**的近 3 篇 `secret_diaries`；
3. **L3 永久里程碑**：仅注入 X 亲历的或 `is_public=True` 的里程碑。

---

## 五、跨会话铁契约（`kernel/contracts.py`）、结构化日志与本地素材托管

### 1. 全部 12 个标准事件强类型载荷清单（`PAYLOAD_MODELS`）
在 Session 1 统一于 `kernel/contracts.py` 定义 `EventNames` 常量类、内置推荐值常量（如 `PLAYER_ID = "player"`）以及以下全部 12 个 Pydantic 载荷模型（必填字段**不得用空默认值掩盖漏传**，`EventBus.publish()` 必须逐一强校验）：

| 事件常量与事件名 | 必填字段 | 可选字段 | 主要发布者 → 订阅者 |
|---|---|---|---|
| `WORLD_BOOTED` (`world.booted`) | `world_time_iso: str`, `tick_count: int` | `loaded_modules: list[str]` | `main.py` → 各扩展卡带 |
| `WORLD_TICK_BEFORE` (`world.tick.before`) | `tick_id: int`, `world_time_iso: str`, `trace_id: str` | `god_drop: dict \| None`, `dry_run: bool = False` | `mod_director` → 扩展卡带 |
| `WORLD_SCENE_FRAMED` (`world.scene.framed`) | `tick_id: int`, `region_id: str`, `location_id: str`, `scene_mode: Literal["in_person","remote"]`, `participants: list[str]`, `trace_id: str` | `planned_moves: list[dict]`, `category: str = "daily"` | `mod_director` → 扩展卡带/日志 |
| `WORLD_SCENE_PLAYED` (`world.scene.played`) | `tick_id: int`, `location_id: str`, `participants: list[str]`, `mini_scene: list[dict]`, `trace_id: str` | `scene_mode: Literal["in_person","remote"] = "in_person"` | `mod_director` → 扩展卡带/日志 |
| `WORLD_EVENT_COMMITTED` (`world.event.committed`) | `event_id: str`, `tick_id: int`, `region_id: str`, `location_id: str`, `category: str`, `participants: list[str]`, `is_public: bool`, `trace_id: str` | `is_milestone: bool = False`, `summary: str = ""` | `mod_director` → 未来朋友圈/统计 |
| `WORLD_PROACTIVE_REQUESTED` (`world.proactive.requested`) | `character_id: str`, `event_id: str`, `reason: str`, `urgency: Literal["low","normal","high"]`, `dry_run: bool`, `trace_id: str` | `suggest_image: bool = False`, `image_scene_hint: str = ""` | `mod_director` → `mod_proactive` |
| `WORLD_MEDIA_REQUESTED` (`world.media.requested`) | `character_id: str`, `event_id: str`, `media_type: str`（如 `"image"`）, `scene_hint: str`, `dry_run: bool`, `trace_id: str` | `channel_type: str = "vocechat_dm"`, `caption_hint: str = ""` | `mod_proactive`（文字发出后）→ `mod_visual_nai` |
| `WORLD_DAY_ENDED` (`world.day.ended`) | `ended_world_date: str`, `new_world_date: str`, `skipped_days: int`, `trace_id: str` | `dry_run: bool = False` | `mod_director` → 日结/日记/快照/扩展 |
| `CHAT_BEFORE_LLM` (`chat.before_llm`) | `character_id: str`, `session_umo: str`, `persona_mode: Literal["takeover","append"]`, `is_face_to_face: bool`, `character_memory_digest: str` | `location_id: str = ""`, `trace_id: str = ""` | `main.py` → `mod_chat_bridge` & **`mod_proactive`（清零未回复计数）** |
| `CHAT_IDLE_SUMMARY` (`chat.idle_summary`) | `character_id: str`, `session_umo: str`, `messages: list[dict]`, `trace_id: str` | `idle_minutes: int = 10` | `main.py`（闲置计时器）→ `mod_chat_bridge` |
| `CHARACTER_MOVED` (`character.moved`) | `character_id: str`, `from_location_id: str`, `to_location_id: str`, `source_module: str` | `event_id: str = ""`, `trace_id: str = ""` | `kernel/database.py`（唯一落点）→ 前端/扩展 |
| `RELATION_CHANGED` (`relation.changed`) | `source_id: str`, `target_id: str`, `old_stage: str`, `new_stage: str`, `affection: int`, `trust: int`, `affection_delta: int`, `trust_delta: int`, `source_module: str` | `trace_id: str = ""` | `kernel/database.py`（唯一落点）→ 前端/扩展 |

### 2. 卡带路由声明契约（`RouteSpec`）与三大 Protocol
- **`RouteSpec`（彻底解耦卡带与 AstrBot HTTP 对象，方便离线单测与 `main.py` 自动挂载）**：
  ```python
  class RouteSpec(BaseModel):
      method: Literal["GET", "POST"]
      path: str                   # 相对卡带命名空间的子路径，如 "tick"、"events"、"location/save"（不带开头斜杠）
      handler: Any                # async def handler(params: dict[str, Any], body: dict[str, Any]) -> tuple[int, dict[str, Any]]
      description: str = ""       # 中文接口说明
      require_debug: bool = False # 为 True 时由薄壳/控制台服务统一拦截 403 DEBUG_MODE_REQUIRED
  ```
  - 每张业务卡带在 `WorldModule` 上声明 `route_namespace: str`（**统一不带 `mod_` 前缀**，如 `world_packs`、`director`、`chat_bridge`、`content_compiler`、`proactive`、`visual_nai`），`main.py` 自动将其拼装注册为 `/astrbot_plugin_solaris_world/console/mod/{route_namespace}/{spec.path}`；
  - handler 返回 `(http_status_code, data_or_error_dict)`，成功时返回 `(200, {...})`（薄壳自动包裹 `{"status":"ok","data":...,"server_time_iso":...}`），失败时返回 `(409, {"code": "SESSION_BINDING_CONFLICT", "message": "中文提示"})`（薄壳自动转为真实 HTTP 409 JSON 响应）。
- **三大插槽 Protocol**：
  - `ChannelAdapter`（**无状态接口**）：`send_text(binding: ChannelBinding, text: str)`、`send_image(binding: ChannelBinding, image_bytes: bytes, filename: str, caption: str = "")`、`health_check(binding: ChannelBinding)`、`send_test_handshake(binding: ChannelBinding)`——严禁在实例 `self` 上缓存单角色 `api_key`；
  - `MediaProvider`、`ContentSource` 均定义对应强类型 `Protocol`。

### 3. 结构化滚动日志模型（`LogRecord` & `kernel/logger.py`）
- 字段：`ts_iso`、`level`（`DEBUG`/`INFO`/`WARNING`/`ERROR`）、`module`（如 `mod_director`）、`trace_id`、`event`、`message`（萌新易懂的中文说明）、`detail: dict`、`traceback: str = ""`；
- 存储位置：`<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_solaris_world/logs/solaris.log.jsonl`（按相对路径自动推导，单文件最大 `5 MB`，自动轮转保留最近 `5` 份，总占用 ≤ 25 MB）+ 内存环形缓冲（最近 `500` 条，面板查询 `< 5ms`），同时桥接输出到 AstrBot 主日志；
- **强制脱敏与轮转铁律**：
  - 落盘、回传前端及导出排障包前，对 `detail`、`message`、`traceback` 与导出文本中的内嵌凭据（`api_key=...`、`x-api-key: ...`、`Bearer ...`、`token=...`、`secret=...`、`sk-...`、`tvly-...`、`ghp_/gho_...`）精准掩码为 `***REDACTED***`，**严禁误杀普通中文长句**；
  - 轮转按 **UTF-8 字节数**计算（单文件 ≤ 5MB，当前文件 + 历史轮转文件严格总计 ≤ 5 份，上限 25MB）；`tail_lines()` 须正确支持 `≤ 64KB` 小文件，绝不返回空字符串。

### 4. 安全本地素材托管（`kernel/assets.py` · 防外链裂图与防穿越）
- 存储目录：`<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_solaris_world/assets/`（按相对路径自动推导）；
- **安全校验铁律**：
  - 扩展名白名单统一为 **`png` / `jpg` / `jpeg` / `webp`**（文件名仅允许安全字符，严格防 `../` 路径穿越）；
  - 体积上限 **≤ 5 MB 指 Base64 解码后的真实图片字节数**（提前拒绝超长 Base64 字符串防内存放大）；
  - 必须校验图片真实**文件头魔数（Magic Bytes）**（PNG `\x89PNG\r\n\x1a\n`、JPEG `\xff\xd8\xff`、WebP `RIFF....WEBP`），防止伪装文件上传；
  - 数据模型字段 `avatar_url` / `background_image_url` 引用本地上传素材时统一存储 `"asset://<asset_name>"` 前缀。
