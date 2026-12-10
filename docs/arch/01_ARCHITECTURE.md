# 《索拉里斯世界引擎（Solaris World）》v2.0 总架构说明书

> 插件识别名：`astrbot_plugin_solaris_world`（中文显示名：**索拉里斯世界引擎**）
> 架构版本：`v2.0（微内核 + 事件总线 + 可插拔卡带架构）` · 契约版本：`CONTRACT_VERSION = "2.0"`
> 设计目标：**追求清晰、优雅、简洁、低耦合、易维护、易使用、尽量少 Bug、高性能、零锁死（无限可扩展）**
> 文档性质：**纯架构蓝图与边界规范**（供后续 7 个独立开发会话共同遵循；各文件不设死板代码行数限制，以职责单一、清晰易读为首要原则）

---

## 一、为什么重建为 v2.0「微内核 + 卡带插槽」架构？（大白话讲明白）

如果把整个插件比作一台游戏机：
- **普通写法（容易锁死）**：把“地图、剧情、发消息、画图、设置”全焊死在一块主板上。以后你想加「角色朋友圈」「多角色群聊」「送礼物/背包」「发语音条」「新游戏联动」，就得把主板拆得稀巴烂重新焊，改一处容易坏三处。
- **v2.0 微内核写法（永不锁死）**：拆成 **「超精简主机（微内核）」+「可插拔功能卡带（Modules）」+「纯数据世界包（World Packs）」**：
  1. **主机（`kernel/`）**：精简、稳固、无需频繁大改。只做底层通用底座：数据模型与 12 事件铁契约、异步事件广播总线、插槽注册表、版本化数据库与快照、双时钟时间状态机、多模型路由、结构化脱敏日志系统、安全本地素材托管（`kernel/assets.py`）与控制台主干服务（`kernel/console_service.py`）。
  2. **卡带（`modules/`）**：每一个业务功能都是独立卡带（例如“世界导演”“主动发消息”“NAI 生图”“Wiki 内容编译器”）。卡带之间**互不认识、互不直接调用**，只通过主机的「事件总线」发广播、接广播！
     - 哪怕某张新卡带出错，主机也会自动隔离异常，**绝不拖垮整个世界运转**；
     - 以后你要加 **「角色朋友圈」「多角色群聊」「送礼背包」「TTS 语音消息」**，只需新写 1 张卡带放进 `modules/`，**旧代码一行不用改**！
  3. **世界内容与地图**。`world_packs/` 提供 9 份首发 JSON，含六名角色、玩家、序幕暗线与初始关系。`maps/` 提供版本信标目录、路线与通行时间、地名、投影、瓦片及叠加层。
  4. **前端控制台壳（`views/world_console/`）**：《鸣潮》盘古终端风格外壳 + 动态面板注册机制。每张卡带只要在后端声明“我带一个菜单页 + 几个中文设置项”，前端控制台**自动长出对应标签页和设置项**，无需硬改前端框架！

---

## 二、全局分层与低耦合红线

> **架构红线（所有会话死守）**：
> 1. **单向依赖**：依赖只能从上往下，**同层卡带之间严禁互相 `import`**；
> 2. **角色 = 数据**：卡带与前端代码内**严禁出现按具体角色 `id`（如 `if character_id == "rio"`）写死的分支逻辑**；角色差异（异界来客、光环模式、人设、通道绑定等）一律由 `world_packs/`、模型字段与 `ext` 数据驱动，确保新增任意角色零代码增量；
> 3. **路径跨平台**：严禁在业务代码中写死绝对主机路径（如 Linux 用户目录），数据目录与协同插件缓存均应按插件相对目录自动推导并支持配置项覆盖。

```text
┌────────────────────────────────────────────────────────────────────────────┐
│  Layer 3 · 薄壳适配与可插拔前端 (Thin Adapter & Shell UI)                    │
│  ├─ main.py（清晰薄壳：装微内核 → 挂载 modules/ 卡带 → 对接 AstrBot）        │
│  └─ views/world_console/（《鸣潮》盘古终端外壳，按 /manifest 动态渲染面板）  │
└────────────────────────────────────┬───────────────────────────────────────┘
                                     ▼
┌────────────────────────────────────────────────────────────────────────────┐
│  Layer 2 · 可插拔功能卡带层 (modules/ — 互不耦合，通过事件总线协作)          │
│  [首发 6 张核心卡带]                                                        │
│  ├─ mod_world_packs       内容包加载/校验/字段锁/导出                        │
│  ├─ mod_director          3步深度推演(定场→微型剧场→结算) / 暗线 / 每日日记  │
│  ├─ mod_chat_bridge       聊天状态卡注入(PromptInterceptor) + 闲置反哺      │
│  ├─ mod_proactive         主动联系限频/防打扰防连坐/拟真分段发送/触发配图    │
│  ├─ mod_visual_nai        Danbooru 322条库只读查词 + NAI 5 生图介质适配器    │
│  └─ mod_content_compiler  Tavily联网 / Wiki链接(防SSRF) / 视频文稿 → 草案   │
│                                                                            │
│  [未来零侵入扩展卡带示例 — 架构已原生预留全部插槽，随时可插]                 │
│  ├─ mod_memory_recall     轻量旧事检索（SQLite FTS5 按词翻旧账+知情隔离）    │
│  ├─ mod_moments           角色朋友圈动态墙（订阅 world.event.committed）     │
│  ├─ mod_group_theater     VoceChat 多Bot群聊互撩（插 vocechat_group 通道）  │
│  ├─ mod_inventory         送礼/背包/贝币/换装道具（存 ext 与 module_kv）    │
│  └─ mod_voice_tts         角色发语音消息（插 tts_audio 媒体适配器）          │
└────────────────────────────────────┬───────────────────────────────────────┘
                                     ▼ 仅依赖微内核与契约
┌────────────────────────────────────────────────────────────────────────────┐
│  Layer 1 · 极简微内核 (kernel/ — 职责单一清晰，具体行数由实现自主优化)       │
│  ├─ kernel/contracts.py       12事件常量与载荷模型、内置推荐常量、Protocol   │
│  ├─ kernel/event_bus.py       异步事件总线(强校验/优先级/单卡带异常隔离)     │
│  ├─ kernel/registry.py        六类注册插槽（含 PromptInterceptor，见第三节） │
│  ├─ kernel/logger.py          结构化滚动日志(5MB×5)+内存环+全链路脱敏+排障包 │
│  ├─ kernel/assets.py          本地素材托管（大小配置、文件头和路径校验）   │
│  ├─ kernel/map/               目录加载、路由、旅行策略和世界库投影       │
│  ├─ kernel/console_service.py 控制台主干/调试接口聚合与统一 403 调试门禁     │
│  ├─ kernel/database.py        SQLite WAL + 原子迁移 + 唯一原子写入 + 快照    │
│  ├─ kernel/clock.py           双时钟(现实墙钟/游戏日) + 防重启风暴 + 天气    │
│  ├─ kernel/llm_router.py      动态用途模型路由 + </thinking>剥离 + JSON重试  │
│  └─ kernel/channels/          无状态通信通道抽象（按次传 binding，零串号）   │
└────────────────────────────────────┬───────────────────────────────────────┘
                                     ▼
┌────────────────────────────────────────────────────────────────────────────┐
│  Layer 0 · 开放式数据契约 (kernel/models.py — 核心强类型 + ext自由扩展槽)   │
│  核心字段 Pydantic v2 强校验，全实体自带 ext: dict 永不锁死未来新玩法        │
└────────────────────────────────────────────────────────────────────────────┘
```

---

## 三、六类核心注册插槽与事件总线

`kernel/registry.py` 管理 **6 类能力注册插槽**；`EventBus` 是独立的异步通知总线，不计入注册插槽，也不收集订阅者返回值。

| 插槽名称（中英文） | 首发内置实现 | 以后想拓展时怎么做（零改内核） |
|---|---|---|
| **1. 模组插槽** (`WorldModule`) | 首发 6 张卡带，统一挂载与卸载 | 新卡带声明生命周期、路由、设置与依赖的内核能力 |
| **2. Prompt 拦截器插槽** (`PromptInterceptor`) | `mod_chat_bridge` 按角色注入人设和隔离记忆 | 注册独立拦截器，按优先级接收并返回系统 Prompt |
| **3. 通信通道插槽** (`ChannelAdapter`) | `vocechat_dm`（**无状态适配器**：按类型注册 1 个共享本机发信连接池，每次发送显式传入 `ChannelBinding`，不缓存单角色密钥） | 以后加 `vocechat_group`（多角色群聊）、`onebot_qq`（QQ），写 1 个无状态适配器注册即可 |
| **4. 媒体生成插槽** (`MediaProvider`) | `nai_image`（只读查 Danbooru 322 条库 + 调 NAI 5 生图） | 以后加 `tts_voice`（语音条）、`comfyui`、`gemini_image`，插卡即用 |
| **5. 内容采集源插槽** (`ContentSource`) | `tavily_search`（联网搜索）、`wiki_url`（Wiki 抓取，内置防 SSRF 校验）、`video_text`（视频文稿） | 以后加 B站字幕直抓、本地 PDF/TXT 导入，插卡即用 |
| **6. 声明式前端面板插槽** (`UIManifest` + `SettingsRegistry`) | 首发 5 大面板与设置中心 | 卡带声明面板 JS 路径、中文设置项、模型用途槽位，由前端按清单自动渲染 |

### Prompt 拦截器与 AstrBot 请求钩子

`kernel/registry.py` 定义 `PromptInterceptContext`（`character_id`、`session_umo`、`persona_mode`、`is_face_to_face`、`location_id`、`trace_id`）与 `PromptInterceptor` Protocol（`id: str`、`priority: int`、`async def intercept_system_prompt(self, ctx: PromptInterceptContext, system_prompt: str) -> str`），提供 `register_prompt_interceptor()`、`unregister_prompt_interceptor()`、`get_prompt_interceptors()`；按 `priority` 从大到小执行，同优先级按注册顺序。

`main.py` 的 `on_llm_request` 命中启用绑定后构造上下文，依次用每个拦截器的返回值改写 `req.system_prompt`。单个拦截器异常时记脱敏 `ERROR`、保留上一阶段 Prompt，并继续执行后续拦截器，不中断聊天。链路执行完毕后才发布 `chat.before_llm`。薄壳不直接导入聊天卡带，也不拼装私密记忆；`mod_chat_bridge` 在 `setup()` 注册拦截器，在 `teardown()` 注销。

### 标准事件总线生命周期清单（卡带间协作的唯一语言）

> 所有事件的完整必填/可选字段与类型定义统一以 [02_DATA_CONTRACT.md](./02_DATA_CONTRACT.md) 第五节为准。

- `world.booted` — 世界初始化完成
- `world.tick.before` — 一次心跳开始前的**纯通知**，不读取订阅者返回值，不通过事件回填节日、天气或其他状态补丁
- `world.scene.framed` — 导演定好场景与参与角色
- `world.scene.played` — 后台微型剧场（4～6 轮对演）生成完毕
- `world.event.committed` — 事件与状态变动已落盘（朋友圈/统计/成就等扩展卡带可在此订阅）
- `world.proactive.requested` — 导演建议指定角色主动联系玩家（仅筛选有启用通道且非休眠角色；`mod_proactive` 按现实时间校核日上限、角色冷却与未回复次数，并按 `target_binding_index` 或主绑定规则选定目标）
- `world.media.requested` — 请求为某次主动联系或事件生成配图/语音；主动文字实际送达后按需触发，携带本次已锁定的目标绑定标识，不带密钥。`mod_visual_nai` 只能使用同一绑定发图，绑定失效时记录并跳过，不改投其他会话
- `world.day.ended` — 世界内一天结束（触发 L2 公开日结压缩、主角色私密日记生成与每日自动快照；倍速单次心跳跨多日时合并仅触发 1 次）
- `chat.before_llm` — Prompt 拦截链执行完毕后的**纯通知**；只含角色、会话、人设模式、面对面标记、地点与 Trace，不含 Prompt 或私密记忆。主要订阅者 `mod_proactive` 清零该角色连续未回复计数，并刷新玩家活跃时间以退出低功耗巡航
- `chat.idle_summary` — 玩家与角色聊完一段并闲置（默认 10 分钟，可配置）后触发；仅从水位线之后的有效增量问答中提取约定、情绪等变化
- `character.moved` / `relation.changed` — 角色移动或关系数值/阶段变化（统一由 `kernel/database.py` 原子落盘后单点广播，不漏发也不重发）

---

## 四、目录结构（职责清晰，一眼看懂每个文件干什么）

```text
astrbot_plugin_solaris_world/
├── metadata.yaml                  # AstrBot v4 插件名片（含 display_name / desc / views 对象列表，见第六节）
├── _conf_schema.json              # 六项启动配置，含地图版本和上传上限
├── main.py                        # [M7] 薄壳：装配内核和卡带、对接 AstrBot、顺序拦截 Prompt、优雅停机
│
├── kernel/                        # [M1+M2] 极简微内核（稳定底座）
│   ├── __init__.py
│   ├── models.py                  # Layer 0：开放式 Pydantic v2 契约（含 ext 扩展槽）
│   ├── contracts.py               # 跨会话铁契约：12 事件常量与载荷模型、内置推荐常量、RouteSpec 与通用 Protocol
│   ├── event_bus.py               # 异步事件总线（Pydantic 强校验 + 优先级 + 异常隔离 + Trace）
│   ├── registry.py                # 六类插槽（含 PromptInterceptContext / PromptInterceptor、设置与 Manifest）
│   ├── logger.py                  # 结构化滚动日志（JSONL 5MB×5 + 内存环 + 全链路脱敏 + 排障导出）
│   ├── assets.py                  # 本地素材托管（解码后默认 50 MiB、文件头和路径校验）
│   ├── console_service.py         # 控制台聚合及调试门禁
│   ├── map/                       # 地图目录、路由、旅行策略与世界库投影
│   ├── map_web.py                 # 只读瓦片与叠加层清单、图片定位
│   ├── migrations/
│   │   ├── 001_init.sql           # SQLite 初始表和索引
│   │   ├── 002_npc_movement_intents.sql
│   │   └── 003_journeys.sql       # 玩家与 NPC 行程
│   ├── database.py                # SQLite 原子写入、自动迁移与压缩快照
│   ├── clock.py                   # 双时钟引擎（现实墙钟/游戏世界日）+ 停机防追赶风暴 + 天气/无音区状态机
│   ├── llm_router.py              # 动态模型路由 + </thinking>剥离 + JSON 校验重试 + 超时与用量统计
│   └── channels/
│       ├── base.py                # ChannelAdapter 抽象接口（含连通性测试与 close）
│       └── vocechat_dm.py         # VoceChat 本机发信通道（共享连接池 + 三步传图）
│
├── modules/                       # [M3~M5] 可插拔功能卡带（互不 import）
│   ├── base.py                    # WorldModule 基类（setup / teardown / route_namespace / register_routes / web_routes / settings_schema）
│   ├── mod_world_packs.py         # 内容包热加载、校验、locked_fields 人工锁、默认地点回退兜底、导入导出
│   ├── mod_content_compiler.py    # 联网/Wiki(防SSRF)/视频文稿 → 草案 + Diff 审批入库
│   ├── mod_director.py            # 3步推演导演、后台微型剧场、三级记忆金字塔、暗线、私密日记、序幕、空投
│   ├── mod_chat_bridge.py         # PromptInterceptor 注入状态卡 + 按增量水位线反哺待办/情绪
│   ├── mod_proactive.py           # 主动聊天限频、未回复清零、拟真分段发送、写回上下文、按需触发配图与记录查询
│   └── mod_visual_nai.py          # 只读查 Danbooru 322 条库 + NAI 5 生图介质适配器与生图记录查询
│
├── maps/                          # manifest.json、版本化目录、shared/ 地名、投影与图片
├── tools/export_map.py            # 校验地图源并生成交付资源
├── world_packs/                   # 首发 9 份纯 JSON 世界内容包
│   ├── player.json                # 玩家自定义身份与家园
│   ├── relations.json             # 初始角色对玩家关系与 NPC 有向互评
│   ├── characters/
│   │   ├── rio.json               # 首位主角色：调月莉音（蔚蓝档案·异界来客·初识·若隐若现光环A）
│   │   ├── jinhsi.json            # 今汐（今州常驻）
│   │   ├── changli.json           # 长离（今州常驻）
│   │   ├── sanhua.json            # 散华（今州常驻，含视界察觉异界频率钩子）
│   │   ├── yangyang.json          # 秧秧（今州常驻）
│   │   └── yinlin.json            # 吟霖（今州常驻）
│   └── arcs/
│       └── prologue_arrival.json  # 第 0 幕终端加密信号初遇 + 初始暗线
│
├── views/
│   └── world_console/             # [M6] 《鸣潮》盘古终端风格可插拔前端外壳
│       ├── index.html             # 极简外壳（动态加载 manifest 声明的全部 Tab）
│       ├── styles/
│       │   ├── tokens.css         # 《鸣潮》双主题令牌（自动跟随 AstrBot dark/light）
│       │   ├── app.css            # 通用面板、声波及响应式布局
│       │   └── map.css            # 地图画布、工具栏和信标详情
│       └── js/
│           ├── api.js             # AstrBot Bridge SDK 封装 + 统一中文错误提示 + Mock 预览
│           ├── store.js           # 响应式单向状态管理
│           ├── shell.js           # 顶栏态势、声波波形、动态导航与面板挂载器
│           ├── map_model.js       # 瓦片投影、视口筛选和路线分段
│           ├── map_view.js        # 信标地图、楼层与独立面板、路线预览与移动
│           └── panels/            # 各卡带对应的独立前端视图组件（动态挂载，随时可扩）
│               ├── chronicle.js   # 编年史 + 暗线折叠栏 + 微型剧场回放 + 主动/生图记录副页签
│               ├── characters.js  # 角色卡（数据驱动光环）+ 关系网 + 玩家待办 + 信纸私密日记
│               ├── compiler.js    # Wiki / 联网 / 视频内容自动编译与 Diff 审批
│               └── settings.js    # 动态设置中心（按后端声明自动渲染 + 模型热切换 + 时光机）
│
└── tests/                         # 全模块离线单元测试与集成测试（脱离 AstrBot 可独立跑通）
```

---

## 五、已定型的核心业务与运行边界规则

1. **首发阵容与开局**：
   - 信标地图两版各有 12 分区、321 信标、411 条显式边。路由另生成 1,166 对跨 `unit` 中枢双向互传连接，单次路线最多使用一次；同 `unit` 寻路优先只走非中枢边，孤立子区在允许互传时仅以同 `unit` 中枢直传兜底，不会经外区中枢折返，并按目录中的同区换层边计算耗时。
   - 首位主角色：**调月莉音**（《蔚蓝档案》异界来客，因空间/频率异常穿越到今州；光环为 **A 若隐若现型**；初始关系 **初识**；性格贴合原作高冷克制 + 笨拙温柔，随 5 档关系阶段逐步解锁更亲密/专属互动风格）；
   - 首发今州常驻配角：**今汐、长离、散华、秧秧、吟霖**；
   - **9 份首发世界包**：1 份玩家、6 名角色、1 份序幕暗线、1 份初始关系。`world_packs/relations.json` 采用 `{"schema_version": "2.0", "items": [RelationEdge, ...]}`，至少包含 `rio → player`、`jinhsi ↔ changli`、`jinhsi ↔ sanhua`、`yangyang ↔ jinhsi/sanhua/changli`、`sanhua → rio`（察觉异界微弱异常频率）及 `yinlin → jinhsi/changli`。双向互评拆成两条有向边；首次导入在事务中写入，重导对 `(source_id, target_id)` 用 `INSERT OR IGNORE`，不覆盖动态关系；
   - 序幕（Chapter 0）：莉音通过「终端加密频段」发出第一条试探讯息。`WorldState.prologue_completed` 表示**序幕事件已在数据库原子结算**，与通道送达无关；结算与标记同事务，提交后才尝试发送。发送失败仍保留标记并写日志，不重复衍生事件；只有调试模式允许重置重演。
2. **与现有插件安全隔离与互补**：
   - 为调月莉音在 VoceChat 后台建立独立 Bot 账号（支持用户自行创建，或经确认部署主机 A 时由开发助手代建；拥有独立头像与私聊会话），与原有 Bot 及 QQ **零串扰**；
   - 保存或启用 `channel_bindings` 时，事务内检查同角色数组内非空会话键重复及跨角色启用绑定冲突，两者均返回 `409 SESSION_BINDING_CONFLICT`；停用项不占跨角色名额。每角色最多启用一个 `is_primary=True` 主绑定。发送时显式 `target_binding_index` 优先，否则选启用且可发送的主绑定，无合格主绑定则按数组顺序选首个合格绑定；本次分段文字、配图与回写须锁定同一目标；
   - 与 `astrbot_plugin_livingmemory`（长期记忆插件）共存：`persona_mode="takeover"` 前置完整角色人设与状态卡，在注入块**首尾**均明确「忽略宿主默认通用助手人设，严格扮演当前角色；保留并参考下文长期记忆插件追加的历史事实」，保留原 Prompt 及其他插件追加的区块，不清空 `req.system_prompt`；`append` 只追加状态卡；
   - 只读复用 `astrbot_plugin_danbooru_lookup`（Danbooru 角色标签查询助手）的 `cache.json`（322 条库，按相对插件目录自动推导路径且支持配置项 `danbooru_cache_path` 覆盖，严禁写回）与 `astrbot_plugin_nai_image`（NAI 生图插件）。
3. **三级记忆金字塔、双时钟与沉浸联动**：
   - **三级记忆金字塔（口径唯一）**：
     - **L1 短期记忆**：世界导演推演读**近 8 条**全局事件（视野完整）；单角色私聊注入该角色亲历的**近 6 条**事件 + 同大区公开大事件；
     - **L2 中期记忆**：**近 7 天公开日结**（严禁混入任何角色私密日记）+ **仅该角色本人近 3 篇私密日记**；
     - **L3 长期记忆**：永久里程碑按角色亲历或 `is_public=True` 过滤；私聊按时间与相关性选取，默认至多 15 条、约 1500 字符，先达到哪个软预算就停止追加，不删除已落盘的里程碑。
   - **双时钟与停机防风暴**：勿扰、每日配额、角色冷却、心跳唤醒按**现实墙钟**；日结、私密日记和自动快照按**游戏世界日**，跨多天也只合并生成一轮。重启平滑对齐当前时间，最多补跑 1 次推演。
   - **成本阀与低功耗巡航**：默认连续 48 现实小时无玩家活动，心跳间隔扩大为原来的 3 倍（有效间隔封顶 1440 分钟）；任意角色私聊（`chat.before_llm`）或显式控制台玩家操作立即刷新 `last_player_activity_at_iso`、恢复原心跳频率（不覆盖暂停模式）。`llm_router` 单步调用默认 120 秒，可在控制台热修改，`mod_director` 一轮推演 180 秒总超时；超时记 `ERROR` 并在 `finally` 释放全局调度锁。`llm_usage_today` 按现实自然日落盘，记录调用次数、输入/输出/总 Token 与用途分项。
   - **闲置对话反哺**：默认 10 分钟防抖（新消息重置倒计时）；`mod_chat_bridge` 在 `module_kv` 的 `namespace="mod_chat_bridge"`、`key="idle_watermark:{character_id}:{session_umo}"` 持久化 条数、末条哈希、总结时间及可核验的宿主 `conversation_id`。同一会话抽取水位后的完整问答，同一绑定下 `/new` 换 CID 或重建历史后从新历史开头抽取。过滤 `[系统情境：...]` 锚点及对应的角色消息。没有有效玩家新增（如只有寒暄、有效玩家字符不足 8 且无明确约定关键词）时直接推进水位线，不调 LLM；有有效新增则在提取并落盘成功后才推进，失败不推进。读档保留 `module_kv`，默认不重放已消费聊天。
   - **Step 1 · 定场**：注入最近 5 次事件地点与主题避重，读取角色当前 `short_term_goal`、`aftermath_hook`，感知未完成 `PlayerTodo` 中未来 24 世界小时内临期及已经逾期的约定。现场参与者经所选版本的信标路线验证可达性，跨区须显式安排移动。终端联络用 `scene_mode="remote"`。
   - **Step 2 · 微型剧场**：为每个出场角色单独传入 `character_knowledge_scope`，由该角色 `world_knowledge` 与自身可见 L1/L2/L3 派生；导演全局视角不得变成角色知情权，严禁跨角色泄露秘密与私密日记。角色按自己的立场行动，后台和模型不得替玩家说话、移动或代签承诺；私聊比较玩家与角色位置，区分面对面与终端联络。
   - **Step 3 · 原子结算**：通过 `kernel/database.py` 的复合入口 `commit_event_with_moves(...)` 一次写入事件、参与者索引、位置、NPC 行程及角色状态（含 `short_term_goal`、`aftermath_hook`）和关系变更。列与 JSON 同步，关系限幅与阶段判断集中在数据库；任何一步失败则整笔回滚，提交后才通知。
   - **精准安全读档**：按 18 张核心／扩展表 + 1 张迁移表（`schema_migrations` 只保留、不回滚）划分读档归属，只回滚剧情，保留 `world_state.schema_version`、运行配置、通道密钥、本地素材路径、已送达记录与已消费聊天水位线；`world_state.ext` 按模组下的 `story`（回滚）与 `runtime`（保留）归类，未分类的旧键保留。读档先验目标（缺失 `404`）、建保护性备份，恢复后若 `player_profile.home_location_id` 悬空则回退至首个有效安全锚点；读档、心跳推演和闲置反哺共用调度互斥，推演中读档返回 `409 TICK_IN_PROGRESS`。字段归属详见 [02_DATA_CONTRACT.md](./02_DATA_CONTRACT.md) 第四节。
4. **日常纯净模式 vs 开发者调试模式（`debug_mode`）+ 结构化日志排障**：
   - **默认关闭调试模式**：日常控制台纯净沉浸，隐藏测试工具与底层 Trace；若有报错仅在设置中心显示轻微角标提示；
   - **开启调试模式后**：解锁「开发者调试工具箱」与「实时运行日志台」（筛选、复制报错、导出**全自动密钥脱敏**的排障诊断包）；`dry_run` 是纯只读预览，不写库、不自增 `tick_count`、不改 `prologue_completed`、不落快照、不外发消息或图片。
5. **萌新友好铁律**：所有后台界面、错误提示、配置项、后续会话交流一律用大白话中文，英文插件名/配置项必须附清晰中文说明。
6. **SQLite 方案 A 与优雅停机**：
   - **零外部数据库驱动**：标准库 `sqlite3` + `asyncio.Lock` + `asyncio.to_thread`。以 `isolation_level=None` 打开连接，手动执行 `BEGIN IMMEDIATE / COMMIT / ROLLBACK`；迁移 SQL 用 `sqlite3.complete_statement` 识别完整语句后逐条执行，禁止 `executescript()`。`proactive_logs`、`compiler_drafts`、`module_kv`、`snapshots`、`player_profile` 不得对回滚表设 `FOREIGN KEY`，即使开启 `PRAGMA foreign_keys = ON` 也不阻断恢复。快照序列化整份可回滚业务状态，以 `zlib` 压缩至 `payload_blob` 并记录格式/版本，不存冗余调试 Trace。
   - **生命周期协议**：`WorldModule` 提供 `async def teardown(self) -> None`，负责撤销自身注册、订阅和资源；通道适配器及自建外部客户端提供 `async def close(self) -> None`，只关闭自己拥有的资源，不关闭借用的宿主插件实例。
   - **`main.py` 的 `async def terminate(self) -> None`**：先置停机标志、阻止新任务，再取消心跳与挂起的闲置任务并限时等待（如 5 秒）；随后按装配逆序 `await mod.teardown()`，等待所有已注册通道适配器与卡带自有 HTTP 客户端完成 `close()`，并关闭本插件持有的其他外部连接；共享 `aiohttp.ClientSession` 仅由拥有方关闭，禁止多方重复关闭，不关闭借用的宿主插件；完成后关闭 SQLite 连接，再刷新并关闭日志句柄。启动半途失败也走同一清理路径；各阶段通过 `try/finally` 保证后续清理，已释放资源幂等跳过，单项失败记录脱敏 `ERROR`。

---

### 信标地图的启动与业务依赖

`main.py` 按 `map_version` 装配 `MapCatalog`、`RouteService` 和 `TravelService`。加载器校验清单、内容哈希、模型和交叉引用。`map_status` 供控制台显示所选版本及加载结果。地图未就绪时，目录、路线预览和玩家移动返回 `503 MAP_UNAVAILABLE`。

`MapSeedAdapter` 投影分区和地点，`sync_map_catalog_to_db` 在事务中完成播种及同步。旧拓扑存档触发世界线重启。同体系 `beacon_v3` 存档升级时保留剧情与历史行程。玩家移动方案 B 在同一事务推进世界钟、更新位置并写入 `journeys`。`TravelPolicy` 和 `Journey` 为方案 C 预留分时到达能力。导演、结算和闲置反哺使用统一的信标路由。

## 六、目标主机（主机 A）真机接口适配速查表（已实查验证）

> 以下 5 项均已直接核验目标部署主机（`<YOUR_HOST_IP>`，AstrBot **`4.30.0-beta.2`**、VoceChat **`0.5.41`**、VoceChat 聊天适配器 `astrbot_plugin_vocechat_v2` **`v1.0.1`**）真实源码，所有开发会话严格按此对接，避免盲猜接口：

### 0. 先讲明白：VoceChat 的「收 / 发双地址体系」与共享连接池
很多新手看到文档里同时出现 `8080/8081` 和 `3000` 两个端口会困惑，大白话一句话就能分清：

```text
【收消息：手机 → VoceChat → AstrBot（每个 Bot 独立收信端口）】
  手机 VoceChat App ──▶ VoceChat 容器 ──(Webhook 推送)──▶ AstrBot 平台实例
      ├─ 原有主 Bot ────▶ http://<DOCKER_BRIDGE_IP>:8080/vocechat_webhook
      └─ 调月莉音 Bot ──▶ http://<DOCKER_BRIDGE_IP>:8081/vocechat_webhook
  （因为每个 Bot 对应 AstrBot 里一个独立平台实例，所以收信端口必须按 Bot 隔离）

【发消息：本插件 → VoceChat → 手机（所有角色共享 1 个本机发信连接池）】
  本插件 VoceChatDMChannel ──(带当前角色 binding.api_key)──▶ http://127.0.0.1:3000/api/bot/...
  （VoceChat 本身只有一个 3000 发信邮局！谁发消息就带谁的 api_key，共享连接池既省资源又绝不串号）
```

### 1. AstrBot v4 插件名片（`metadata.yaml`）真实格式
`views` **必须是对象列表**（严禁简写为纯字符串列表 `views: [world_console]`），字段名用 `display_name` 与 `desc`：
```yaml
name: astrbot_plugin_solaris_world
display_name: 索拉里斯世界引擎
desc: 以《鸣潮》（索拉里斯-3）为世界观底座的多角色自主演化与沉浸陪伴插件
version: v2.0.0
author: local-custom
repo: ""
views:
  - name: world_console
    target: plugin_page
    title: 索拉里斯世界控制台
    description: 信标地图、世界编年史、角色档案、内容编译器与运行设置中心
```

### 2. AstrBot v4 内置网页、Web API 与 Bridge SDK 实查规范
- `PluginPageService` 通过路径令牌 URL（`<view_name>/_t/<token>/...`）托管 `views/world_console/` 下全部文件，HTML 中的 `./styles/*.css`、`./js/*.js` 及 ES Module 动态 `import('./js/panels/*.js')` 自动继承鉴权令牌；
- **前端 Bridge SDK 实查源码签名**（`astrbot/dashboard/plugin_page_bridge.js`）：
  - `await window.AstrBotPluginPage.ready()`（调用前必须等待就绪）；
  - `window.AstrBotPluginPage.apiGet(endpoint, params)`（原生支持第 2 个查询参数字典 `params`）；
  - `window.AstrBotPluginPage.apiPost(endpoint, body)`（原生支持 JSON `body`）；
- 本地素材上传与读取走 `POST console/assets/upload` 和 `GET console/assets/get`。默认 50 MiB 图片连同 Base64 及 JSON 封装约需 66.73 MiB 请求体空间，反向代理按部署配置预留。 [API 契约](./03_API_CONTRACT.md)

### 3. 主动消息写回 AstrBot 上下文的正确姿势（防角色错位大坑）
- **序幕、主动文字、主动配图一律用 `add_message_pair`**。用本次锁定绑定的 `bound_session_umo` 查询 `cid = await conversation_mgr.get_curr_conversation_id(umo)`；没有会话先 `cid = await conversation_mgr.new_conversation(umo)`。严禁 `conversation_mgr.append_message()`（会误写为 `user`），也不单写 `assistant`；
- `user` 写轻量系统情境锚点，例如 `[系统情境：索拉里斯加密终端收到来自{character_name}的新联络]`；`assistant` 写合并后的单条完整角色文本。拟真分段（2～3 条短句）若部分成功，仅按原顺序合并已送达片段为一条 `assistant` 并将失败详情记入 `proactive_logs`；全部失败不回写；
- 配图只有实际发送成功才写入 `[系统情境：{character_name}发来一张现场照片：{scene_brief}]`，并配一条完整的图片说明文本，不回写图片二进制；与文字使用同一锁定绑定，不因发送延迟而改投其他会话。

### 4. VoceChat（`0.5.41`）三步传图协议
- 发送本地图片必须严格走 VoceChat `0.5.41` 三步接口：
  1. `POST /api/bot/file/prepare`（JSON `{content_type, filename}` 获取 `file_id`）；
  2. `POST /api/bot/file/upload`（`multipart/form-data`：`file_id`、`chunk_data`、`chunk_is_last="true"`）；
  3. `POST /api/bot/send_to_user/{uid}`（请求头 `Content-Type: vocechat/file`，请求体为上传返回的路径 JSON）。

### 5. NAI 5 生图与 Danbooru 322 条库无缝复用
- `mod_visual_nai` 通过 `context.get_all_stars()` 获取已启用的 `astrbot_plugin_nai_image`（NAI 生图插件）实例，直接调用 `await nai_plugin._generate_one(prompt=..., style=..., size=..., apply_outfit=False)`——自动继承现成 Token、画风槽位、线路故障转移与画廊归档（拿不到实例或返回 `(None, reason)` 时记录日志并优雅降级为纯文字）；
- Danbooru 角色英文标签默认按相对插件目录自动推导只读路径 `<ASTRBOT_DATA_DIR>/plugin_data/astrbot_plugin_danbooru_lookup/cache.json`（支持在 `_conf_schema.json` 中用 `danbooru_cache_path` 覆盖，**严禁写回**）。
