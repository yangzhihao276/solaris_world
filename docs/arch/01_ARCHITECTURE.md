# 《索拉里斯世界引擎（Solaris World）》v2.0 总架构说明书

> 插件识别名：`astrbot_plugin_solaris_world`（中文显示名：**索拉里斯世界引擎**）
> 架构版本：`v2.0（微内核 + 事件总线 + 可插拔卡带架构）` · 契约版本：`CONTRACT_VERSION = "2.0"`
> 设计目标：**极限清晰、极限优雅、极限简洁、极限低耦合、极限性能、零锁死（无限可扩展）**
> 文档性质：**纯架构蓝图与边界规范**（供后续 7 个独立开发会话共同遵循）

---

## 一、为什么重建为 v2.0「微内核 + 卡带插槽」架构？（大白话讲明白）

如果把整个插件比作一台游戏机：
- **普通写法（容易锁死）**：把“地图、剧情、发消息、画图、设置”全焊死在一块主板上。以后你想加「角色朋友圈」「多角色群聊」「送礼物/背包」「发语音条」「新游戏联动」，就得把主板拆得稀巴烂重新焊，改一处容易坏三处。
- **v2.0 微内核写法（永不锁死）**：拆成 **「超精简主机（微内核）」+「可插拔功能卡带（Modules）」+「纯数据世界包（World Packs）」**：
  1. **主机（`kernel/`）**：极小、极稳、永远不需要大改。只做 8 件底层通用大事：数据模型与铁契约、异步事件广播总线、插槽注册表、版本化数据库与快照、时间状态机、多模型路由、结构化脱敏日志系统、安全本地素材托管。
  2. **卡带（`modules/`）**：每一个业务功能都是独立卡带（例如“世界导演”“主动发消息”“NAI 生图”“Wiki 内容编译器”）。卡带之间**互不认识、互不直接调用**，只通过主机的「事件总线」发广播、接广播！
     - 哪怕某张新卡带出错，主机也会自动隔离异常，**绝不拖垮整个世界运转**；
     - 以后你要加 **「角色朋友圈」「多角色群聊」「送礼背包」「TTS 语音消息」**，只需新写 1 张卡带放进 `modules/`，**旧代码一行不用改**！
  3. **世界包（`world_packs/`）**：《鸣潮》的地图（首发今州 + 黑海岸）、角色（首发调月莉音 + 今州五女：今汐、长离、散华、秧秧、吟霖）、暗线、玩家身份全是纯 JSON 数据包，随《鸣潮》版本更新无限扩充，零改代码。
  4. **前端控制台壳（`views/world_console/`）**：《鸣潮》盘古终端风格外壳 + 动态面板注册机制。每张卡带只要在后端声明“我带一个菜单页 + 几个中文设置项”，前端控制台**自动长出对应标签页和设置项**，无需硬改前端框架！

---

## 二、全局分层与低耦合红线

> **架构红线（所有会话死守）**：
> 1. **单向依赖**：依赖只能从上往下，**同层卡带之间严禁互相 `import`**；
> 2. **角色 = 数据**：卡带与前端代码内**严禁出现按具体角色 `id`（如 `if character_id == "rio"`）写死的分支逻辑**；角色差异（异界来客、光环模式、人设、通道绑定等）一律由 `world_packs/`、模型字段与 `ext` 数据驱动，确保新增任意角色零代码增量。

```text
┌────────────────────────────────────────────────────────────────────────────┐
│  Layer 3 · 薄壳适配与可插拔前端 (Thin Adapter & Shell UI)                    │
│  ├─ main.py（~200行薄壳：装微内核 → 挂载 modules/ 卡带 → 接AstrBot与托管）  │
│  └─ views/world_console/（《鸣潮》盘古终端外壳，按 /manifest 动态渲染各面板）│
└────────────────────────────────────┬───────────────────────────────────────┘
                                     ▼
┌────────────────────────────────────────────────────────────────────────────┐
│  Layer 2 · 可插拔功能卡带层 (modules/ — 互不耦合，通过事件总线协作)          │
│  [首发 6 张核心卡带]                                                        │
│  ├─ mod_world_packs       内容包加载/校验/字段锁/导出                        │
│  ├─ mod_director          3步深度推演(定场→微型剧场→结算) / 暗线 / 每日日记  │
│  ├─ mod_chat_bridge       聊天状态卡注入(on_llm_request) + 对话结束反哺      │
│  ├─ mod_proactive         主动联系动机评分 / 防打扰冷却 / 拟真分段发送       │
│  ├─ mod_visual_nai        Danbooru 322条库只读查词 + NAI 5 生图介质适配器    │
│  └─ mod_content_compiler  Tavily联网 / Wiki链接 / 视频文稿 → 草案Diff编译   │
│                                                                            │
│  [未来零侵入扩展卡带示例 — 架构已原生预留全部插槽，随时可插]                 │
│  ├─ mod_memory_recall     轻量旧事检索（SQLite FTS5 按词翻2月前旧账+隔离）  │
│  ├─ mod_moments           角色朋友圈动态墙（订阅 scene.created 自动发动态）  │
│  ├─ mod_group_theater     VoceChat 多Bot群聊互撩（插 vocechat_group 通道）  │
│  ├─ mod_inventory         送礼/背包/贝币/换装道具（存 ext 与 module_kv）    │
│  └─ mod_voice_tts         角色发语音消息（插 tts_audio 媒体适配器）          │
└────────────────────────────────────┬───────────────────────────────────────┘
                                     ▼ 仅依赖微内核与契约
┌────────────────────────────────────────────────────────────────────────────┐
│  Layer 1 · 极简微内核 (kernel/ — 每个文件150~250行，稳如泰山)               │
│  ├─ kernel/contracts.py   全项目12大事件名常量、载荷强类型与插槽Protocol    │
│  ├─ kernel/event_bus.py   异步事件总线(发布/订阅/优先级/单卡带异常隔离)     │
│  ├─ kernel/registry.py    五大统一插槽注册表(模组/通道/媒体/采集源/设置面板)│
│  ├─ kernel/logger.py      结构化滚动日志(5MB×5)+内存环+密钥自动脱敏+排障包  │
│  ├─ kernel/database.py    SQLite WAL + 自动迁移 + 唯一原子状态写入 + 快照   │
│  ├─ kernel/clock.py       现实同步(1x)/倍速/暂停 + 环境状态机 + 勿扰判断    │
│  ├─ kernel/llm_router.py  动态用途模型路由 + </thinking>剥离 + 强JSON重试   │
│  └─ kernel/channels/      无状态通信通道抽象（按单传 binding，多主角色零串号）│
└────────────────────────────────────┬───────────────────────────────────────┘
                                     ▼
┌────────────────────────────────────────────────────────────────────────────┐
│  Layer 0 · 开放式数据契约 (kernel/models.py — 核心强类型 + ext自由扩展槽)   │
│  核心字段 Pydantic v2 强校验防 Bug，全实体自带 ext: dict 永不锁死未来新玩法  │
└────────────────────────────────────────────────────────────────────────────┘
```

---

## 三、五大「防锁死」可扩展插槽（核心亮点）

为了让以后加任何功能都像“插 USB”一样顺滑，微内核内置 **5 个标准插槽（Protocol 接口）**：

| 插槽名称（中英文） | 首发内置实现 | 以后想拓展时怎么做（零改内核） |
|---|---|---|
| **1. 异步事件总线** (`EventBus`) | 广播 12 个标准生命周期事件（见下文） | 新功能只需 `@bus.on("事件名")` 订阅即可挂钩世界运行，互不干扰 |
| **2. 通信通道插槽** (`ChannelAdapter`) | `vocechat_dm`（**无状态适配器**：按类型注册 1 个共享本机 `127.0.0.1:3000` 连接池，每次发送显式传入当前角色的 `ChannelBinding`，绝不缓存单角色密钥，支持任意数量主角色热更新零串号） | 以后加 `vocechat_group`（多角色群聊）、`onebot_qq`（QQ），写 1 个无状态适配器注册即可 |
| **3. 媒体生成插槽** (`MediaProvider`) | `nai_image`（只读查 Danbooru 322 条库 + 调 NAI 5 生图） | 以后加 `tts_voice`（语音条）、`comfyui`、`gemini_image`，插卡即用 |
| **4. 内容采集源插槽** (`ContentSource`) | `tavily_search`（联网搜索）、`wiki_url`（Wiki 抓取）、`video_text`（视频文稿） | 以后加 B站字幕直抓、本地 PDF/TXT 导入，插卡即用 |
| **5. 声明式面板与设置插槽** (`UIManifest` + `SettingsRegistry`) | 首发 5 大面板与全自由设置中心 | 新卡带声明自己的面板 JS 路径、中文设置项、模型用途槽位 → 前端自动长出来！ |

### 标准事件总线生命周期清单（卡带协作的唯一语言）
- `world.booted` — 世界初始化完成
- `world.tick.before` — 一次心跳开始前（可供扩展卡带注入特殊状态/节日/天气）
- `world.scene.framed` — 导演定好场景与参与角色
- `world.scene.played` — 后台微型剧场（4～6 轮对演）生成完毕
- `world.event.committed` — 事件与状态变动已落盘（朋友圈/统计/成就等卡带可在此订阅！）
- `world.proactive.requested` — 导演建议指定角色主动联系玩家（载荷必含 `character_id`、`reason`、`urgency`；仅筛选有启用通道且非休眠角色，由 `mod_proactive` 评估全局日上限与按角色独立冷却/未回复）
- `world.media.requested` — 请求为某事件生成配图/语音（`mod_visual_nai` 等订阅）
- `world.day.ended` — 世界内一天结束（触发 L2 日结压缩、私密日记生成与每日自动快照）
- `chat.before_llm` — 玩家发消息给角色、准备调用主力模型前（注入状态卡）
- `chat.idle_summary` — 玩家与角色聊完一段闲置后（提取约定/情绪反哺世界）
- `character.moved` / `relation.changed` — 角色移动或关系数值/阶段变化（前端实时态势同步）

---

## 四、目录结构（极致清晰，一眼看懂每个文件干什么）

```text
astrbot_plugin_solaris_world/
├── metadata.yaml                  # AstrBot v4 元数据 + 声明 views: [world_console]
├── _conf_schema.json              # 极简启动开关（详细自由配置统一在控制台「设置中心」）
├── main.py                        # [M7] 薄壳入口（~200行）：装内核 → 挂载卡带与托管 → 接 AstrBot
│
├── kernel/                        # [M1+M2] 极简微内核（稳定底座）
│   ├── __init__.py
│   ├── models.py                  # Layer 0：开放式 Pydantic v2 契约（含 ext 扩展槽）
│   ├── contracts.py               # 跨会话铁契约：12 个事件名常量、载荷模型与插槽 Protocol
│   ├── event_bus.py               # 异步事件总线（优先级 + 异常隔离 + Trace）
│   ├── registry.py                # 五大插槽统一注册表（含动态设置与前端 Manifest）
│   ├── logger.py                  # 结构化滚动日志（JSONL 5MB×5 + 内存环 + 密钥自动脱敏 + 排障导出）
│   ├── migrations/
│   │   └── 001_init.sql           # SQLite WAL 建表 + 复合索引 + module_kv 通用扩展表
│   ├── database.py                # 异步 SQLite + 自动迁移器 + 时光机快照存盘/回滚
│   ├── clock.py                   # 1x现实同步 / Nx加速 / 暂停 + 天气/无音区状态机
│   ├── llm_router.py              # 动态用途多模型路由 + </thinking>剥离 + JSON强校验重试
│   └── channels/
│       ├── base.py                # ChannelAdapter 抽象接口（含连通性测试）
│       └── vocechat_dm.py         # VoceChat 本机 127.0.0.1:3000 私聊通道（含三步传图）
│
├── modules/                       # [M3~M5] 可插拔功能卡带（互不 import）
│   ├── base.py                    # WorldModule 基类（setup / register_routes / settings_schema）
│   ├── mod_world_packs.py         # 内容包热加载、校验、locked_fields 人工锁、导入导出
│   ├── mod_content_compiler.py    # 联网/Wiki/视频文稿 → 草案 + Diff 审批入库
│   ├── mod_director.py            # 3步推演导演、后台微型剧场、三级记忆金字塔、暗线、私密日记、序幕、空投
│   ├── mod_chat_bridge.py         # on_llm_request 状态卡注入 + 对话反哺待办/情绪
│   ├── mod_proactive.py           # 主动聊天评分、勿扰冷却防刷屏、拟真分段发送、写回聊天上下文
│   └── mod_visual_nai.py          # 只读查 Danbooru 322 条库 + NAI 5 生图介质适配器
│
├── world_packs/                   # [纯 JSON 世界内容包，零代码随游戏更新]
│   ├── player.json                # 玩家自定义身份（待定，占位模板）
│   ├── regions/
│   │   ├── jinzhou.json           # 瑝珑 · 今州（精品大区 1）
│   │   └── black_shores.json      # 黑海岸（精品大区 2）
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
│       │   └── app.css            # 亚克力质感、声波频谱动画、60fps 动效曲线、响应式防溢出
│       └── js/
│           ├── api.js             # AstrBot Bridge SDK 封装 + 统一中文错误提示
│           ├── store.js           # 响应式单向状态管理
│           ├── shell.js           # 顶栏态势、声波波形、动态导航与面板挂载器
│           ├── map_view.js        # 60fps 交互式拓扑地图（大区切换/节点拖拽/空投/玩家移动）
│           └── panels/            # 各卡带对应的独立前端视图组件（动态挂载，随时可扩）
│               ├── chronicle.js   # 编年史 + 后台微型剧场回放 + 折叠 Trace
│               ├── characters.js  # 角色卡（含莉音光环彩蛋）+ 关系网 + 信纸私密日记
│               ├── compiler.js    # Wiki / 联网 / 视频内容自动编译与 Diff 审批
│               └── settings.js    # 动态设置中心（按后端声明自动渲染 + 模型热切换 + 时光机）
│
└── tests/                         # 全模块离线单元测试（脱离 AstrBot 可独立跑通）
```

---

## 五、已定型的核心业务与隔离规则（与主机 A 无缝融合）

1. **首发阵容与开局**：
   - 地图：**瑝珑·今州** + **黑海岸**（经中枢信标联通，后续版本新大区零代码导入）；
   - 首位主角色：**调月莉音**（《蔚蓝档案》异界来客，因空间/频率异常穿越到今州；光环为 **A 若隐若现型**；初始关系 **初识**；性格贴合原作高冷克制 + 笨拙温柔，随 5 档关系阶段逐步解锁更亲密/专属互动风格）；
   - 首发今州常驻配角：**今汐、长离、散华、秧秧、吟霖**；
   - 序幕（Chapter 0）：VoceChat 手机聊天世界观化为索拉里斯「终端加密频段」，莉音发出第一条克制试探的加密讯息破冰。
2. **与现有插件绝对安全隔离**：
   - 用户自行在 VoceChat 后台为调月莉音新建独立 Bot 账号（独立头像/私聊会话），与原有 Bot 及 QQ **零串扰**；
   - 主动发消息时同步写回 AstrBot 对话上下文，回复不失忆；
   - 与 `astrbot_plugin_livingmemory`（长期记忆）分工互补；只读复用 `astrbot_plugin_danbooru_lookup` 的 `cache.json`（322 条库，已自带 `rio (blue archive)` 和全部今州女角色）与 `astrbot_plugin_nai_image`（NAI 5 生图）。
3. **三级记忆金字塔 + 沉浸联动 + 极限性能**：
   - L1（近 6～8 条完整事件）+ L2（近 7 天日结/日记要点）+ L3（永久里程碑），跑一年上下文也稳在 4k～8k 黄金区；
   - **防复读机与同大区可达性**：导演定场前注入最近 5 次事件地点与主题做避重提醒；参与者须同大区可达（跨区经 `beacon` 显式移动，或标记 `scene_mode="remote"` 终端远程连线），结算时将事件与角色新坐标同事务原子落盘，绝不瞬移也不与地图脱节；
   - **多角色记忆视角隔离**：全局日结（`daily_summaries`）严禁混入任何角色的私密日记；私聊某角色时仅注入该角色亲历事件、所在大区公开大事件及**该角色本人**的私密日记，杜绝串记忆/越权知情；
   - **面对面 vs 远程终端自动感知**：对话注入时自动比对玩家与角色当前位置——同地点呈现「面对面互动氛围」，异地呈现「索拉里斯加密终端远程联络」；
   - **玩家主权与角色独立立场（轻量 Prompt 铁律）**：导演定场、微型剧场与私聊统一要求——角色拥有自己的立场与边界（可拒绝、协商、有限配合或真诚配合），**后台推演与模型严禁替玩家说话、移动或代签承诺**（所有玩家言行与承诺必须源自玩家真实输入），零重型审批引擎却极具真实生命力；
   - **唯一原子状态写入与安全读档边界**：关系与角色动态数值（导演结算、聊天反哺）统一经 `kernel/database.py` 的原子 delta 方法落盘，杜绝多卡带双写覆盖与绕过限幅；时光机读档**只回滚剧情世界数据，保留真实运行设置、VoceChat Bot 密钥与已送达记录**；
   - SQLite `WAL` + 复合索引 + `asyncio.to_thread` 异步 IO + 全局 `asyncio.Lock` 防并发 + 每日自动快照与一键时光机回滚（未来如需在聊天中自动回忆数月前的非里程碑旧事，只需新增极简 `mod_memory_recall` 检索卡带挂到 `chat.before_llm` 即可，旧代码零改动）。
4. **日常纯净模式 vs 开发者调试模式（`debug_mode`）+ 结构化日志排障**：
   - **默认关闭调试模式**：日常控制台纯净沉浸，隐藏测试握手、模型测速、重置序幕与底层 Trace，杜绝误点；若有报错仅在设置中心显示轻微角标提示；
   - **开启调试模式后**：解锁「开发者调试工具箱」（演练模式、一键测通道、一键测速模型、强制推演、重置序幕）与「实时运行日志台」（按级别/卡带/`trace_id` 筛选、一键复制报错、一键导出**全自动密钥脱敏**的排障诊断包）。
5. **萌新友好铁律**：所有后台界面、错误提示、配置项、后续会话交流一律用大白话中文，英文插件名/配置项必须附清晰中文说明。

---

## 六、主机 A 真机接口适配速查表（已实查验证，禁止子代理盲猜）

> 以下 4 项均已直接核验主机 A（`<YOUR_HOST_IP>`）真实源码，所有开发会话严格按此对接，一次写对零返工：

1. **AstrBot v4 内置网页相对路径与 Bridge SDK 约束（已实查验证）**：
   - `PluginPageService` 通过路径令牌 URL（`<view_name>/_t/<token>/...`）托管 `views/world_console/` 下全部文件，HTML 中的 `./styles/*.css`、`./js/*.js` 及 ES Module 动态 `import('./js/panels/*.js')` 均会自动继承鉴权令牌并正确返回 MIME 类型，无需打包；
   - `window.AstrBotPluginPage.apiGet(endpoint, params)` / `apiPost(endpoint, body)` 通过 `postMessage` 代理携带后台 JWT 鉴权，因此本地素材上传/读取统一采用 **JSON + Base64 / `data_url`**（`POST console/assets/upload` + `GET console/assets/get?name=...`），避免 `FormData` 无法跨 `postMessage` 及 `<img>` 直链缺 JWT 报 `401`。
2. **主动消息写回 AstrBot 上下文的正确姿势（防角色错位大坑！）**：
   - 严禁调用 `conversation_mgr.append_message()`——AstrBot v4 该方法硬编码写为 **`role="user"`**（会把角色主动发的话错写成玩家说的）！
   - 正确做法：先查 `cid = await conversation_mgr.get_curr_conversation_id(umo)`；若为 `None`（例如第 0 幕序幕触发时玩家尚未开过话），先调用 `cid = await conversation_mgr.new_conversation(umo)`；再向 `conversation_store` 写入标准 `assistant` 角色消息（或通过 `add_message_pair` 写入系统情境锚点 + 角色回复对），保证后续对话绝不失忆、角色不错位。
3. **主机 A VoceChat（`0.5.41`）多 Bot 端口隔离与三步传图**：
   - 主机 A 现有 `astrbot_plugin_vocechat_v2` 的机制为**每个 VoceChat Bot 对应一个独立 AstrBot 平台实例和独立本机端口**：现有主 Bot 占 `172.17.0.1:8080`；用户新建调月莉音独立 Bot 时，在 AstrBot 新增实例监听 **`172.17.0.1:8081`**（仅 Docker 内网网桥可见，零公网暴露），VoceChat 侧 Webhook 填 `http://172.17.0.1:8081/vocechat_webhook`；
   - 发送本地图片必须严格走 VoceChat `0.5.41` 三步接口：`POST /api/bot/file/prepare`（JSON `{content_type, filename}` 拿 `file_id`）→ `POST /api/bot/file/upload`（`multipart/form-data`：`file_id`、`chunk_data`、`chunk_is_last="true"`）→ `POST /api/bot/send_to_user/{uid}`（`Content-Type: vocechat/file` 发送上传返回的路径 JSON）。
4. **主机 A NAI 5 生图与 Danbooru 322 条库无缝复用**：
   - `mod_visual_nai` 通过 `context.get_all_stars()` 获取已启用的 `astrbot_plugin_nai_image` 实例，直接调用其内部方法 `await nai_plugin._generate_one(prompt=..., style=..., size=..., apply_outfit=False)`——自动继承现成 Token、画风槽位、线路故障转移与画廊归档（拿不到实例或返回 `(None, reason)` 时记录日志并优雅降级为纯文字）；
   - 角色英文标签只读读取 `/home/bot/AstrBot/data/plugin_data/astrbot_plugin_danbooru_lookup/cache.json`（禁止写回）。
