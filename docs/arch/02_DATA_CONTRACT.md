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
| **地点类型** (`node_type`) | `"hub"`（中枢信标）/ `"beacon"`（普通信标）/ `"safehouse"`（安全点）/ `"landmark"`（地标）/ `"wild"`（野外） | **完全开放** |
| **事件分类** (`category`) | `"daily"`（日常）/ `"social"`（社交波澜）/ `"crisis"`（无音区危机）/ `"arc"`（暗线）/ `"prologue"`（序幕）/ `"god_drop"`（造物主空投） | **完全开放**（如未来 `"moment"` 朋友圈、`"gift"` 送礼） |

### 启动配置项（`_conf_schema.json`）

AstrBot 插件配置页提供六项启动配置。世界规则、卡带开关和模型路由可在控制台「设置中心」热修改。

| 配置项 | 类型与默认值 | 用途 |
|---|---|---|
| `enabled` | 布尔值，`true` | 启用世界引擎 |
| `vocechat_base_url` | 字符串，`http://[IP]:3000` | VoceChat 发信接口地址 |
| `danbooru_cache_path` | 字符串，`""` | 留空时读取 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_danbooru_lookup/cache.json` |
| `auto_start_heartbeat` | 布尔值，`true` | 启动时开启世界心跳 |
| `max_upload_size_mb` | 非负整数，`50` | 图片解码后大小上限，单位 MiB，`0` 表示插件端不限大小 |
| `map_version` | 字符串，`V1.0` | 当前选项为 `V1.0` 和 `V2.0`。保存后重载切换 |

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
    prologue_completed: bool = False         # 第 0 幕序幕事件已在数据库原子结算，不代表通道送达
    debug_mode: bool = False                 # 开发者/调试模式（默认关闭保纯净；开启后解锁测试工具、底层Trace与实时日志台）
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"  # 日志记录级别
    dry_run_mode: bool = False               # 调试模式下生效：推演仅生成只读预览，不落盘、不外发
    low_power_enabled: bool = True           # 是否启用低功耗巡航
    low_power_idle_hours: int = 48           # 按现实墙钟计算的连续无玩家活动小时数
    low_power_multiplier: float = 3.0        # 巡航时的真实心跳间隔倍数，不改变世界流速
    last_player_activity_at_iso: str = ""   # 最近玩家活动的现实墙钟 ISO 时间
    global_weather: str = "clear"
    player_location_id: str = DEFAULT_LOCATION_ID
    # 防打扰与节奏控制（均可在前端「设置中心」热修改）
    quiet_hours_start: str = "01:00"         # 【按现实墙钟】勿扰开始 (HH:MM)
    quiet_hours_end: str = "08:30"           # 【按现实墙钟】勿扰结束 (HH:MM)
    max_proactive_per_day: int = Field(4, ge=0, le=30)      # 【按现实墙钟自然日】全局每日主动消息总闸（全员合计）
    max_images_per_day: int = Field(2, ge=0, le=15)         # 【按现实墙钟自然日】全局每日发图总闸（全员合计）
    proactive_cooldown_minutes: int = Field(120, ge=5, le=1440)  # 【按现实墙钟】单角色主动冷却（按 character_id 独立计算）
    max_unanswered_proactive: int = Field(2, ge=1, le=5)    # 单角色连续未回复停发上限（按 character_id 独立计算）
    chat_idle_summary_minutes: int = Field(10, ge=1, le=120) # 【按现实墙钟】对话闲置多久触发反哺总结（有新消息重置倒计时）
    llm_timeout_seconds: int = Field(120, ge=15, le=600)  # 模型单步时限，含修复重试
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

- **低功耗巡航**：按现实墙钟距离上次玩家活动达到 `low_power_idle_hours`，启用时将有效心跳间隔置为 `min(1440, ceil(tick_interval_minutes * low_power_multiplier))` 分钟，不改变世界流速或取消暂停。首次没有活跃记录时以首次启用巡航的现实时间为基准；任意角色私聊触发 `chat.before_llm` 或玩家显式操作控制台（非后台轮询）立即刷新 `last_player_activity_at_iso` 并重新排程，恢复原间隔。`mod_proactive` 启用时由其订阅处理私聊活跃；未启用时由薄壳经内核活跃更新入口兜底。纯只读演练本身不写活跃时间。`low_power_idle_hours` 为正整数，`low_power_multiplier` 范围 `1.0..48.0`。
- **超时熔断与日用量**：`llm_router` 单步调用通过 `llm_timeout_seconds` 设置超时，默认为 **120 秒**（含重试）。旧存档缺省回退到默认值，可在设置中心热修改为 15～600 秒的整数；`mod_director` 一轮推演总时限 **180 秒**，超时取消未完成流程，记脱敏 `ERROR` 并在 `finally` 释放全局调度锁。`module_kv` 以 `namespace="llm_router"`、`key="llm_usage_today:{YYYY-MM-DD}"` 保存现实自然日（`+08:00`）统计：`call_count`、`prompt_tokens`（输入）、`completion_tokens`（输出）、`total_tokens`、`by_purpose`（按用途记录前四项）。实际发起的 Provider 重试或切换调用另计；读档不回滚统计。纯只读演练不持久化用量。
- **演练只读**：`dry_run` 不写库、不增加 `tick_count`、不修改 `prologue_completed`、不保存快照、不发送消息或图片，也不写 `proactive_logs` 或 AstrBot 对话。拟结算结果仅在内存构造并返回预览；超时以 `ERROR` 级诊断返回，不落持久日志。演练不发布正式业务事件。

### 2. 地图大区 `RegionPack` 与地点节点 `LocationNode`
```python
class LocationNode(ExtensibleModel):
    id: str                                  # 地图源地点取 BeaconNode.kuro_id
    region_id: str                           # 地图源分区取 BeaconNode.unit
    name: str                                # 地点显示名
    subtitle: str = ""                       # 风味副标题
    x: float = Field(50.0, ge=0.0, le=100.0) # 归一化横坐标 (0~100)
    y: float = Field(50.0, ge=0.0, le=100.0) # 归一化纵坐标 (0~100)
    node_type: str = "landmark"              # hub / landmark / wild / beacon / safehouse / 自定义
    atmosphere: str                          # 场景氛围描写（供导演与视觉提示词）
    neighbors: list[str] = Field(default_factory=list)  # 地图源地点由 RouteService 投影出边
    danger_level: int = Field(0, ge=0, le=5) # 残象危险等级 0~5
    current_weather: str | None = None       # 局部特殊天气（空=跟随全局）
    tacet_anomaly: bool = False              # 无音区波动
    locked_fields: list[str] = Field(default_factory=list)  # 人工锁定字段，重编Wiki不覆盖
    ext: dict[str, Any] = Field(default_factory=dict)

class RegionPack(ExtensibleModel):
    id: str                                  # 地图源分区取 MapRegion.unit
    name: str                                # 分区显示名
    theme_accent: str = "#d4af37"            # 大区主氛围色（切换大区自动丝滑变色）
    theme_secondary: str = "#2fb8a6"         # 大区辅助点缀色
    background_image_url: str = ""           # 自定义大区的可选底图，地图源分区只读
    description: str = ""
    locations: list[LocationNode] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    locked_fields: list[str] = Field(default_factory=list)
    ext: dict[str, Any] = Field(default_factory=dict)
```

`DEFAULT_LOCATION_ID = "1253813533678555136"` 是玩家和角色的默认位置，也是 `PlayerProfile.home_location_id` 的模型默认值。`MapSeedAdapter` 按信标 `kuro_id` 和分区 `unit` 生成地点与分区。`LocationNode.x/y` 镜像 `pct_x/pct_y`。控制台地图使用目录中的拼接像素投影。地图源地点的 `id/region_id/x/y/node_type/neighbors`、分区底图及地理扩展字段受只读保护。

`kernel/map/` 中的冻结模型表示版本目录。`MapCatalog` 提供 `BeaconNode`、`MapRegion`、`MapEdge`、`MapTravelConfig` 及共享的 `PlaceLabel` 和 `MapPlacement`。`RouteService` 按当前可通行的有向边计算最短世界分钟数，单次路线最多使用一次中枢互传。对同 `unit` 起终点，优先搜索不含中枢互传的路线；若不可达且允许互传，只允许在该 `unit` 内用一次按需同区中枢直传兜底，不添加跨 `unit` 邻接边，也不允许显式跨区后借外区中枢折返。跨 `unit` 路线保留显式捷径与至多一次跨区中枢互传。`RoutePlan` 记录起终点、地图版本、`total_minutes`、`steps` 和 `node_ids`。步骤种类为 `explicit`、`hub_teleport` 或 `floor_change`。

`MapLoadStatus` 在控制台响应中用 `map_status` 表示，包含 `ready`、`requested_version`、`active_version`、`error_message`、`schema_version`、`node_count`、`edge_count` 和 `world_units_per_meter`。可用版本由同级的 `supported_versions` 提供。
### 3. 通用通道绑定 `ChannelBinding` + 角色档案 `CharacterProfile`
> **防锁死关键升级**：把 VoceChat 账号从角色字段里解耦成通用 `channel_bindings[]` 列表——现在填 1 条 `vocechat_dm` 私聊通道，未来随时给同一角色再挂一条 `vocechat_group` 群聊通道或 `onebot_qq` 通道，零重构！

```python
class ChannelBinding(ExtensibleModel):
    channel_type: str = "vocechat_dm"        # vocechat_dm / 未来 vocechat_group / onebot_qq
    enabled: bool = True
    is_primary: bool = False                 # 未显式指定时，优先使用的主动发信绑定
    bot_uid: int | None = None               # VoceChat 独立 Bot UID
    api_key: str = ""                        # Bot API Key（接口与日志均自动脱敏）
    target_id: str = ""                      # 目标玩家 UID（如 "1"）或未来群组 GID
    bound_session_umo: str = ""              # 绑定的 AstrBot 会话标识（控制台支持下拉点选，严格隔离旧 Bot 与 QQ）
    persona_mode: Literal["takeover", "append"] = "takeover"  # takeover=前置全权接管人设并保留长期记忆块 / append=仅追加世界状态卡
    ext: dict[str, Any] = Field(default_factory=dict)
```

> **私聊绑定双重校验**：以 `(channel_type, bound_session_umo)` 为唯一键，保存或启用时在同一事务中先查本角色 `channel_bindings[]` 内部所有非空会话键（包含停用项），再检查本角色启用的非空会话键是否与其他角色的启用绑定冲突；任一冲突均保留原绑定并返回 `HTTP 409 SESSION_BINDING_CONFLICT`。停用绑定不占跨角色名额，同一角色可以绑定多个不同会话，最多启用一个 `is_primary=True` 的主绑定（多个启用主绑定返回 `400 INVALID_CHANNEL_BINDING`）。

> **主动图文锁定同一目的地**：先用显式 `target_binding_index`（零基数组索引）；未指定则优先首个 `is_primary=True` 的合格绑定，没有主绑定时选首个合格绑定。合格指已启用、支持当前通道的发送能力且目标配置完整。显式索引无效时跳过并记原因，不回退到其他目标。`mod_proactive` 为同次分段文字锁定所选绑定，并向 `world.media.requested` 透传索引和非密钥 `target_binding_ref`（`channel_type`、`bot_uid`、`target_id`、`bound_session_umo`），禁止广播 `api_key`。`mod_visual_nai` 在实际发送前复核索引与目标标识，仍匹配才取当前密钥发送；若绑定已被禁用、改目标或索引变动，记日志并跳过，不改投其他会话。文字与配图回写只用该绑定的 `bound_session_umo`。

> **人设模式**：`takeover` 的注入块前置到 `req.system_prompt`，首尾均声明「忽略宿主默认通用助手人设，严格扮演当前角色；保留并参考下文 `livingmemory` 等插件追加的历史记忆」。不得清空原 Prompt 或删除其他插件记忆；`append` 仅追加世界状态卡。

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
    current_location_id: str = DEFAULT_LOCATION_ID
    mood: str = "calm"
    mood_score: int = Field(60, ge=0, le=100)
    energy: int = Field(80, ge=0, le=100)
    resonance_stability: int = Field(85, ge=0, le=100)
    current_activity: str = ""
    inner_monologue: str = ""
    short_term_goal: str = ""               # 当前短期目标，随剧情动态态回滚
    aftermath_hook: str = ""                # 上轮余波钩子，随剧情动态态回滚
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
  - **原子写入契约（增量单点限幅 + 单点广播）**：卡带不得直接 `UPDATE relations`，模型路由不做限幅。独立增量写入走 `kernel/database.py` 的 `apply_relation_delta(source_id, target_id, affection_delta, trust_delta, source_module, ...)`；导演结算和闲置反哺传入完整变更，由数据库复合入口复用同一套事务内增量更新逻辑，不另起事务。内核另提供独立的手动赋值原子入口（如 `save_relation_manual`），按绝对值覆盖传入字段，未传字段保留，不走 `[-8, +8]` 增量限幅或自动变档。两类入口均仅在成功提交且关系确有变更时，对每条变更广播一次 `relation.changed`；
  - **单次变动硬限幅（仅数据库单点执行）**：导演结算（`source_module="mod_director"`）强制钳位 `[-12, +12]`，单次聊天闲置反哺（`source_module="mod_chat_bridge"`）更克制钳位 `[-8, +8]`；最终数值钳位 `[0, 100]`；
  - **增量写入的升档阈值**：`acquaintance(25/25)` → `trusted(50/50)` → `close(72/70)` → `bonded(90/88)`，单次增量写入事务最多升/降 1 档，绝不跳档。
- **`WorldEvent`**：`id`, `tick_id`, `world_time_iso`, `region_id`, `location_id`, `scene_mode: Literal["in_person", "remote"] = "in_person"`, `planned_moves: list[dict]`, `category`, `title`, `summary`, `participants[]`, `mini_scene: list[{speaker_id, speaker_name, action, dialogue}]`, `state_changes: dict`, `is_milestone: bool`, `is_public: bool = False`, `trace: dict`, `ext`
  - **复合原子结算**。现场场景使用当前地图路线验证可达性，跨区须显式安排移动。远程场景拒绝非空 `moves`。`commit_event_with_moves(...)` 在同一事务中写事件与参与者索引、角色位置列与 JSON、实际 NPC 行程、动态状态和关系，成功后广播 `character.moved` 和 `relation.changed`，导演随后发布 `world.event.committed`。
  - **序幕结算标记**：第 0 幕事件与 `WorldState.prologue_completed=True` 在同一事务提交，标记只表示数据库已结算。首次外发失败仍保留标记并记入 `proactive_logs`，避免下一轮重复生成序幕事件；允许经 `debug_mode` 门禁重置重演。
- **`StoryArc`**：`id`, `title`, `premise`, `status`, `progress(0~100)`, `involved_characters[]`, `current_beat`, `next_foreshadowing`, `locked_fields[]`, `ext`
- **`SecretDiary`**：`id`, `character_id`, `world_date`, `title`, `content`, `hidden_emotion`, `created_at`, `ext`
- **`PlayerTodo`**：`id`, `character_id`, `content`, `due_hint`, `due_time_iso?`, `status`, `source_summary`, `created_at`, `ext`。导演 Step 1 以 `world_time_iso` 为基准，读取未完成待办中已逾期及未来 24 世界小时内临期的条目；没有结构化截止时间时，不仅凭 `due_hint` 推定已逾期。
- **`PlayerProfile`**：`id: str = "player"`, `name`, `identity_title`, `bio`, `home_location_id`, `appearance_hint`, `notes`, `ext`

### 5. 首发世界内容包与初始关系
首发 `world_packs/` 有 9 份 JSON，涵盖玩家、6 名角色、序幕暗线与初始关系。分区、信标与边来自版本化 `maps/`。关系结构为 `{"schema_version": "2.0", "items": [RelationEdge, ...]}`，每个对象是一条有向边。

必含 `rio → player`、`jinhsi ↔ changli`、`jinhsi ↔ sanhua`、`yangyang ↔ jinhsi/sanhua/changli`、`sanhua → rio`（察觉异界微弱异常频率）、`yinlin → jinhsi/changli`。`↔` 展开为两条边，`/` 表示分别连接所列角色。首次导入事务性写入；重导按 `(source_id, target_id)` 执行 `INSERT OR IGNORE`，已有动态关系原样保留。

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

## 四、SQLite 数据库、自动迁移与精准安全读档

> **存储路径（跨平台自动推导）**：默认推导为 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_solaris_world/world.db`（严禁在代码中写死 Linux 绝对路径；开启 `PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;`）。

### 1. SQLite 方案 A、自动版本迁移与表结构
- **零外部驱动依赖**：使用 Python 标准库 `sqlite3` + `asyncio.Lock` + `asyncio.to_thread`。共享连接用 `check_same_thread=False`，所有连接操作由同一把数据库锁串行化；连接设 `isolation_level=None`，写入手动管理 `BEGIN IMMEDIATE / COMMIT / ROLLBACK`。同一同步工作函数执行完整事务，即使调用方被取消也持锁等待工作线程真正结束，避免并发复用或提前关闭连接。
- **自动版本迁移表** `schema_migrations(version INT PK, applied_at TEXT)`：启动按版本顺序处理待执行 SQL，用 `sqlite3.complete_statement` 识别语句边界后逐条执行，禁止按分号盲切或用会隐式提交的 `executescript()`。迁移与版本登记在同一原子事务内完成，失败一并回滚；已提交的迁移记录在快照读档时只保留、不回滚。
- **通用模组扩展表** `module_kv(namespace TEXT, key TEXT, value_json TEXT, updated_at TEXT, PRIMARY KEY(namespace, key))`：未来新增轻量卡带无需新建表即可持久化运行数据。
- **保留表外键禁令**：`proactive_logs`、`compiler_drafts`、`module_kv`、`snapshots`、`player_profile` 严禁对任何回滚表建立 `FOREIGN KEY`。历史事件、角色或地点引用由应用层解释或校验；即使开启 `PRAGMA foreign_keys = ON`，也不能阻断读档清空和恢复剧情表。
- **核心业务表与索引**（共 18 张核心／扩展表，含 `module_kv`，另有 `schema_migrations`）：
  - `world_state`、`player_profile`、`regions`、`locations(idx_loc_region)`、`characters(idx_char_loc, idx_char_tier)`、`relations(idx_rel_target)`、`events(idx_evt_time, idx_evt_milestone)`、**`event_participants(event_id TEXT, character_id TEXT, PRIMARY KEY(event_id, character_id))` 附索引 `idx_ep_char(character_id, event_id)`**、`daily_summaries`、`story_arcs(idx_arc_status)`、`secret_diaries(idx_diary_char_date)`、`todos(idx_todo_active)`、`snapshots(idx_snap_time)`（含 `is_auto INTEGER NOT NULL DEFAULT 0` 字段区分自动/手动快照）、`compiler_drafts(idx_draft_status)`；
  - **`proactive_logs`（主动联系与配图记录表 · 完整字段定死）**：
    - 字段：`id INTEGER PK AUTOINCREMENT`、`character_id TEXT NOT NULL`、`event_id TEXT DEFAULT ''`、`kind TEXT NOT NULL DEFAULT 'text'`（`"text"` 或 `"image"`）、`status TEXT NOT NULL DEFAULT 'sent'`（`"sent"` / `"skipped"` / `"dry_run"` / `"failed"`）、`reason TEXT DEFAULT ''`（发送理由或跳过原因如勿扰/冷却/达上限）、`summary TEXT DEFAULT ''`、`sent_at_iso TEXT NOT NULL`（现实墙钟 ISO 时间，用于计算 `proactive_cooldown_minutes`）、`wall_date TEXT NOT NULL`（现实墙钟日期 `YYYY-MM-DD`，用于统计每日文字/发图配额）、`is_dry_run INTEGER NOT NULL DEFAULT 0`、`answered INTEGER NOT NULL DEFAULT 0`（玩家发言后由 `mod_proactive` 订阅 `chat.before_llm` 置为 `1` 清零未回复计数）、`trace_id TEXT DEFAULT ''`；
    - 索引：`idx_proactive_char_wall(character_id, wall_date, sent_at_iso)` 与 `idx_proactive_kind_wall(kind, wall_date, status)`。旧记录允许读取 `status="dry_run"` / `is_dry_run=1`，纯只读演练不再产生新日志行。
  - `npc_movement_intents` 来自 `002_npc_movement_intents.sql`，记录由聊天提取的移动意图。
  - `journeys` 来自 `003_journeys.sql`。字段为 `journey_id`、`actor_id`、`origin_id`、`destination_id`、`map_version`、`route_json`、`total_minutes`、`departed_at`、`eta_at`、`arrived_at`、`status`、`created_at`。出发、预计到达和实际到达时间采用带 `+08:00` 偏移的 ISO-8601。状态有 `pending`、`in_transit`、`completed`、`cancelled`，仅 `completed` 带 `arrived_at`。历史行程可以引用已退役地点。
  - 玩家方案 B 通过 `InstantAdvanceTimePolicy` 立即完成移动，世界时间按路线分钟数推进。位置、时钟和行程同事务提交，之后转发出发和到达回调。`TravelPolicy.execute(journey, *, advance_clock, hooks)` 和 `Journey` 为方案 C 的分时到达预留契约。

### 2. 时光机快照与读档归属

- **快照存储格式**。当前 `payload_codec="zlib"`、`payload_format_version=2`。压缩的 UTF-8 JSON 包含 `map` 和 `tables`，去掉冗余的 `events.trace`。地图标识保存地图体系、版本和目录投影摘要。恢复前校验格式与地图兼容性，目录摘要不兼容时返回 `400 SNAPSHOT_MAP_INCOMPATIBLE`。
- **快照保留与清理策略**：
  - **每日自动快照**（`is_auto = 1`）：仅保留最近 **14 份**，生成新自动快照时同事务自动滚动清理超出的最旧自动快照；
  - **手动和保护性快照**（`is_auto = 0`）：**永久保留**，支持 `POST console/snapshots/delete` 按需删除；
  - `rollback_snapshot(snapshot_id)` 先确认目标存在（缺失返回 `404`，不生成备份）并校验格式，然后在实际恢复前创建并提交保护性备份。恢复事务失败时保留备份供排查与重试。
- **统一调度互斥**：后台心跳、手动推演、闲置反哺与读档共用同一调度锁，与数据库连接锁分开；推演运行中读档直接返回 `409 TICK_IN_PROGRESS`，不排队重跑。恢复剧情数据后、提交前检查 `player_profile.home_location_id`；若悬空，回退至首个有效安全锚点（优先安全屋 `safehouse`，其次安全枢纽 `hub`，同类按地点 ID 稳定排序）。无有效锚点时拒绝该次恢复，不提交无效引用。
- **逐表读档归属清单**覆盖 18 张核心／扩展表与 `schema_migrations`。

| 表名（中文） | 读档策略 | 精确字段边界说明 |
|---|---|---|
| `world_state`（世界全局状态） | **部分回滚 + 部分保留** | **回滚**：`world_time_iso`、`clock_mode`、`speed_multiplier`、`tick_count`、`prologue_completed`、`global_weather`、`player_location_id`；<br>**保留**：`schema_version`、`model_routes`、`debug_mode`、`log_level`、`dry_run_mode`、`quiet_hours_*`、`max_*`、`proactive_cooldown_minutes`、`tick_interval_minutes`、`chat_idle_summary_minutes`、`low_power_enabled`、`low_power_idle_hours`、`low_power_multiplier`、`last_player_activity_at_iso`、`enabled_modules`、`module_settings`；`ext` 按下述规则归类 |
| `characters`（角色档案） | **回滚剧情 + 保留通道与本地头像** | 回滚位置/心情/精力/稳定度/活动/心声/认知词/穿搭及 `short_term_goal`、`aftermath_hook`；对快照中仍存在的角色，**保留**最新 `channel_bindings` 与本地 `"asset://..."` `visual.avatar_url`（存档后新增且快照不存在的角色随回滚移除） |
| `regions`（大区信息） | **回滚 + 保留本地底图** | 回滚大区数据，对快照中仍存在的大区**保留**当前本地 `"asset://..."` `background_image_url` |
| `locations`、`relations`、`events`、`event_participants`、`daily_summaries`、`story_arcs`、`secret_diaries`、`todos`（8 张纯剧情表） | **完整回滚业务态** | 恢复至存档时刻的世界剧情状态，不恢复冗余调试 Trace |
| `journeys`（行程） | **完整回滚** | 使用存档中的玩家与 NPC 行程 |
| `npc_movement_intents`（NPC 移动意图） | **保留** | 意图表独立于快照 |
| `player_profile`（玩家档案） | **保留** | 仅修复读档后悬空的 `home_location_id` |
| `proactive_logs`（主动联系与发图日志） | **保留** | 已推到手机的消息与当日现实配额不可时光倒流 |
| `compiler_drafts`（待审 Wiki 草案） | **保留** | 保留尚未审批入库的编译草案 |
| `module_kv`（通用模组扩展表） | **保留** | 保留运行数据、用量和闲置反哺水位线；默认不重放已消费的旧聊天 |
| `snapshots`（快照表） | **保留** | 保留快照历史 |
| `schema_migrations`（独立迁移表） | **保留** | 保留已提交的迁移版本记录 |

- **`ext` 归类**：`world_state.ext["<模组名>"]["story"]` 存剧情扩展并回滚，`["runtime"]` 存运行扩展并保留；未分类的旧键保留当前值。其他实体的 `ext` 跟随所属业务实体或子结构的回滚/保留策略（例如 `channel_bindings[].ext` 随绑定保留）。需要独立保留的模组数据放入 `module_kv`，不混入剧情 `ext`。

- `sync_map_catalog_to_db` 首次遇到旧拓扑存档时，在事务中清空旧世界数据与快照，用选定信标目录和首发包重建，并保留数据库表结构及迁移记录。同体系 `beacon_v3` 版本增量同步保留剧情与历史行程，为失效的玩家位置、家园和角色位置回退到安全锚点。
### 3. 多角色记忆隔离铁律（防越权知情/失忆）
1. **L1 短期事件（导演与私聊明确分工）**：
   - 世界导演推演读取全局**近 8 条**事件；
   - 私聊角色 X 时，通过 `event_participants` 索引仅取 X 亲历的**近 6 条**事件 + 同大区 `is_public=True` 公开大事件；
2. **L2 日结与日记严格分家**：全局 `daily_summaries` 仅汇总公开/世界层面纪要（近 7 天），**严禁收录任何角色的私密日记**；私聊角色 X 时仅额外读取 **X 本人**的近 3 篇 `secret_diaries`；
3. **L3 永久里程碑**：仅注入 X 亲历的或 `is_public=True` 的里程碑；私聊优先选取近期且与当前对话相关的条目，默认至多 15 条、约 1500 字符，先达到哪个软预算就停止追加，原始里程碑不删除。
4. **Step 2 角色知情范围**：为每个出场角色显式传入独立 `character_knowledge_scope`，由其 `world_knowledge` 与其可见的 L1/L2/L3 派生。导演全局近 8 条只用于统筹，不能当作任何角色的自身记忆。剧场台词与动作不得泄露其他角色的私密日记、未获知的秘密或幕后事实。

### 4. AstrBot 对话回写与闲置反哺水位线
- **序幕、主动文字与配图统一回写**：用已锁定绑定的 `bound_session_umo` 取得会话（无则先 `new_conversation(umo)`），只用 `add_message_pair`，严禁 `append_message()` 或单写 `assistant`。`user` 写轻量系统锚点（文字示例：`[系统情境：索拉里斯加密终端收到来自{character_name}的新联络]`；配图示例：`[系统情境：{character_name}发来一张现场照片：{scene_brief}]`），`assistant` 写合并后的单条完整角色文本（配图为文字说明，无文案时用 `scene_brief` 组成完整一句）。
- **按实际送达回写**：2～3 段文字若部分成功，按原顺序仅合并已送达片段，成功记录按一次主动联系计量，并在 `proactive_logs` 保留失败详情；全部失败只记失败、不回写。配图仅实际发送成功才写锚点与对应说明，生成成功或上传成功不等于送达。
- **持久水位线**：`mod_chat_bridge` 在 `module_kv` 以 `namespace="mod_chat_bridge"`、`key="idle_watermark:{character_id}:{session_umo}"` 保存 `last_message_count`、`last_message_hash`、`last_summarized_at_iso` 及宿主提供的 `conversation_id`。薄壳在闲置到期时复核启用绑定后提交待检查问答；条数以原始会话已消费前缀计，哈希校验该前缀最后一条消息。仅提取其后的完整玩家与角色问答，过滤 `[系统情境：...]` 锚点及其对应 `assistant`，未配对的尾部玩家消息留待下次。同一绑定下，换 CID 或历史缩短、末条哈希失配时，先核验通知与宿主现有历史，再从头提取新历史。缺少可核验 CID 的通知遇到边界失配时保留原水位。转绑到已有历史时先建水位，后续才提取新增问答。
- **推进条件**：没有真实有效新增（例如仅寒暄、有效玩家字符不足 8 且无明确约定关键词）时直接推进到已检查的完整边界，不调 LLM；有有效新增时，提取与落盘成功后才消费，反哺结果和水位线同事务写入，失败不推进。闲置反哺与读档、推演共享调度互斥，读档保留水位线，默认不重放旧对话。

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
| `WORLD_PROACTIVE_REQUESTED` (`world.proactive.requested`) | `character_id: str`, `event_id: str`, `reason: str`, `urgency: Literal["low","normal","high"]`, `dry_run: bool`, `trace_id: str` | `suggest_image: bool = False`, `image_scene_hint: str = ""`, `target_binding_index: int \| None = None` | `mod_director` → `mod_proactive` |
| `WORLD_MEDIA_REQUESTED` (`world.media.requested`) | `character_id: str`, `event_id: str`, `media_type: str`（如 `"image"`）, `scene_hint: str`, `dry_run: bool`, `trace_id: str` | `channel_type: str = "vocechat_dm"`, `caption_hint: str = ""`, `target_binding_index: int \| None = None`, `target_binding_ref: TargetBindingRef \| None = None` | `mod_proactive`（文字实际送达后）→ `mod_visual_nai` |
| `WORLD_DAY_ENDED` (`world.day.ended`) | `ended_world_date: str`, `new_world_date: str`, `skipped_days: int`, `trace_id: str` | `dry_run: bool = False` | `mod_director` → 日结/日记/快照/扩展 |
| `CHAT_BEFORE_LLM` (`chat.before_llm`) | `character_id: str`, `session_umo: str`, `persona_mode: Literal["takeover", "append"]`, `is_face_to_face: bool` | `location_id: str = ""`, `trace_id: str = ""` | `main.py` → **`mod_proactive`（清零未回复计数、刷新玩家活跃时间）** |
| `CHAT_IDLE_SUMMARY` (`chat.idle_summary`) | `character_id: str`, `session_umo: str`, `messages: list[dict]`, `trace_id: str` | `idle_minutes: int = 10`, `conversation_id: str \| None = None` | `main.py`（闲置计时器）→ `mod_chat_bridge` |
| `CHARACTER_MOVED` (`character.moved`) | `character_id: str`, `from_location_id: str`, `to_location_id: str`, `source_module: str` | `event_id: str = ""`, `trace_id: str = ""` | `kernel/database.py`（唯一落点）→ 前端/扩展 |
| `RELATION_CHANGED` (`relation.changed`) | `source_id: str`, `target_id: str`, `old_stage: str`, `new_stage: str`, `affection: int`, `trust: int`, `affection_delta: int`, `trust_delta: int`, `source_module: str` | `trace_id: str = ""` | `kernel/database.py`（唯一落点）→ 前端/扩展 |

- `world.tick.before` 与 `chat.before_llm` 均为**纯通知**。总线不采集订阅返回值，不能靠订阅返回状态补丁或改写 Prompt；`chat.before_llm` 只允许表中六项元数据（载荷模型 `extra="forbid"`），不携带宿主请求对象、Prompt 或私密记忆摘要。
- `TargetBindingRef` 为非密钥对象：`channel_type: str`、`bot_uid: int | None`、`target_id: str`、`bound_session_umo: str`。由文字触发的配图必须同时提供这一对象与 `target_binding_index`；独立媒体请求才允许两项均为空并自行选择一次绑定。

### 2. 卡带路由声明、注册 Protocol 与生命周期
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
- **能力注册**：`Registry` 管理模组、Prompt 拦截器、通道、媒体、采集源、前端面板六类插槽；`EventBus` 单独维护事件订阅。
- **Prompt 改写协议（`kernel/registry.py`）**：
  ```python
  @dataclass(frozen=True)
  class PromptInterceptContext:
      character_id: str
      session_umo: str
      persona_mode: Literal["takeover", "append"]
      is_face_to_face: bool
      location_id: str = ""
      trace_id: str = ""

  class PromptInterceptor(Protocol):
      id: str
      priority: int

      async def intercept_system_prompt(self, ctx: PromptInterceptContext, system_prompt: str) -> str:
          ...  # 只接收当前 Prompt 并返回下一阶段文本，不持有宿主请求对象
  ```
  - 注册接口为 `register_prompt_interceptor(interceptor: PromptInterceptor) -> None`、`unregister_prompt_interceptor(interceptor_id: str) -> None`、`get_prompt_interceptors() -> tuple[PromptInterceptor, ...]`。`id` 唯一，重复注册拒绝；重复注销无副作用。读取按 `priority` 降序，同优先级按注册顺序，返回调用快照。
  - `mod_chat_bridge` 在 `setup()` 注册、`teardown()` 注销。`main.py` 的 `on_llm_request` 命中启用绑定才运行拦截链，逐次把返回值写入 `req.system_prompt`；单项异常记脱敏 `ERROR`（不记录 Prompt 或私密摘要），保留上一阶段文本并继续。全部拦截器执行完毕后才发布 `chat.before_llm`。
- **通道与外部客户端**：`ChannelAdapter`（无角色状态）声明 `send_text(binding: ChannelBinding, text: str)`、`send_image(binding: ChannelBinding, image_bytes: bytes, filename: str, caption: str = "")`、`health_check(binding: ChannelBinding)`、`send_test_handshake(binding: ChannelBinding)` 与 `async def close(self) -> None`；不得在实例缓存单角色 `api_key`。`MediaProvider`、`ContentSource` 定义相应强类型 Protocol；持有外部连接的客户端统一提供幂等 `async def close(self) -> None`，只关闭自身持有资源。
- **卡带与薄壳停机**：`WorldModule` 声明 `async def teardown(self) -> None`，幂等注销能力、撤销订阅并释放卡带自身资源，允许只完成部分 `setup()` 时调用。`main.py` 提供 `async def terminate(self) -> None`：置停机标志、拒绝新任务 → 取消心跳与挂起闲置任务并限时等待（如 5 秒）→ 按装配逆序 `await mod.teardown()` → 等待所有已注册通道适配器与卡带自有 HTTP 客户端完成 `close()`，并关闭本插件持有的其他外部连接；共享 `aiohttp.ClientSession` 仅由拥有方关闭，禁止多方重复关闭，不关闭借用的宿主插件 → 关闭 SQLite 连接 → 刷新并关闭日志句柄。启动半途失败走同一逆序路径；各阶段用 `try/finally` 保证清理，单项错误记脱敏 `ERROR`，重复调用不重复释放。

### 3. 结构化滚动日志模型（`LogRecord` & `kernel/logger.py`）
- 字段：`ts_iso`、`level`（`DEBUG`/`INFO`/`WARNING`/`ERROR`）、`module`（如 `mod_director`）、`trace_id`、`event`、`message`（萌新易懂的中文说明）、`detail: dict`、`traceback: str = ""`；
- 存储位置：`<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_solaris_world/logs/solaris.log.jsonl`（按相对路径自动推导，单文件最大 `5 MB`，自动轮转保留最近 `5` 份，总占用 ≤ 25 MB）+ 内存环形缓冲（最近 `500` 条，面板查询 `< 5ms`），同时桥接输出到 AstrBot 主日志；
- **强制脱敏与轮转铁律**：
  - 落盘、回传前端及导出排障包前，对 `detail`、`message`、`traceback` 与导出文本中的内嵌凭据（`api_key=...`、`x-api-key: ...`、`Bearer ...`、`token=...`、`secret=...`、`sk-...`、`tvly-...`、`ghp_/gho_...`）精准掩码为 `***REDACTED***`，**严禁误杀普通中文长句**；
  - 轮转按 **UTF-8 字节数**计算（单文件 ≤ 5MB，当前文件 + 历史轮转文件严格总计 ≤ 5 份，上限 25MB）；`tail_lines()` 对 `≤64KB` 的非空日志文件须返回含内容的尾行，绝不返回空字符串。

### 4. 安全本地素材托管（`kernel/assets.py` · 防外链裂图与防穿越）
- 存储目录：`<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_solaris_world/assets/`（按相对路径自动推导）；
- **安全校验铁律**：
  - 扩展名白名单统一为 **`png` / `jpg` / `jpeg` / `webp`**（文件名仅允许安全字符，严格防 `../` 路径穿越）；
  - `max_upload_size_mb` 限制 Base64 解码后的图片字节数，默认 **50 MiB**，`0` 表示插件端不限大小。启用上限时会提前检查 Base64 长度。
  - 必须校验图片真实**文件头魔数（Magic Bytes）**（PNG `\x89PNG\r\n\x1a\n`、JPEG `\xff\xd8\xff`、WebP `RIFF....WEBP`），防止伪装文件上传；
  - 数据模型字段 `avatar_url` / `background_image_url` 引用本地上传素材时统一存储 `"asset://<asset_name>"` 前缀。
