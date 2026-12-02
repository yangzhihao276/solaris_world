# 《索拉里斯世界引擎》v2.0 多会话分工开发手册（SESSION_PLAYBOOK）

> 对应架构版本：`v2.0（微内核 + 事件总线 + 可插拔卡带架构）`
> 代码根目录：`<PROJECT_ROOT>\`
> 架构规范目录：`docs/arch/`
> 使用方式：**每个 Session 提示词均已内置你的全套最高质量、子代理编排、并行测试控内存与萌新大白话沟通要求，直接整段一键复制发给新会话即可！**

---

## 一、零迷糊开工选择指南（先看这里！）

> ⚠️ **常见误会先划重点**：本文件叫 `05_SESSION_PLAYBOOK.md`（意思是第 5 份架构文档），**不是**让你上来就先做「Session 5」！无论选哪种方式，**都必须从 M1（Session 1 微内核地基）开始**！

你可以按自己的习惯二选一（两者共用完全相同的 5 份架构规范，**开工时都不需要你手动复制粘贴其他文档**，提示词里已经自带了硬盘路径，新会话会自动派子代理去读）：

### 方式 A（最稳、最省上下文、每关你能把关 · 推荐！）
按依赖顺序分批新开干净对话，每次只复制下方**第二章**对应那一个黑框发过去：
1. **第 1 波（必须最先做）**：新开对话 → 复制发 **Session 1（M1 地基）** → 等它跑通测试验收；
2. **第 2 波（可同时开 2 个新对话并行）**：分别复制发 **Session 2（M2 底座）** 与 **Session 6（M6 《鸣潮》前端）**；
3. **第 3 波（等 M2 完成后，可同时开 3 个新对话并行）**：分别复制发 **Session 3（M3 内容包与编译器）**、**Session 4（M4 导演引擎）**、**Session 5（M5 对话/主动/生图）**；
4. **第 4 波（最后总装上线）**：等前面全做完 → 新开对话复制发 **Session 7（M7 总装与部署主机 A）**。

### 方式 B（懒人一条龙：只开 1 个新对话当总指挥，全自动分波次派子代理干完）
如果你不想手动开 7 个对话，可以直接新开 **1 个**对话，把下面这个黑框整段复制发给它即可（主会话只做总指挥编排，所有读文档、写代码、跑测试、浏览器验排版全部按波次派并行子代理完成）：

```text
token预算不限，时间预算不限，质量优先。你是资深计算机老哥，并且是世界顶级的前端设计师，对于astrbot深有心得，架构、编程能力超强，做出来的东西都必须要架构和层次极限清晰，极限优雅、极限简洁、极限易维护、极限易配置、极限易使用、极限低耦合，无bug、极限性能优化（你对每个子代理都要强调这些要求）。必须要符合仓库规范。我明确允许你以任何手段或方式全自动操作我的电脑。干活都让子代理来（子代理并行无上限），你只负责arrangement，以节省上下文，减少上下文污染。

文件（比如git）如果可以最好放在当前项目目录
我明确允许你使用我的git cli
你遇到、发现的所有bug、前端问题（包括排版问题、逻辑问题、易用性问题等）全部都要以提交pr的最高标准修复并提交pr，不要留任何坑；
所有前端风格必须要极限地美观、动画丝滑、精致、优雅、直观、符合直觉、无排版问题，质量优先，不要偷懒（你也要对做前端工作的子代理这样强调）
和我对话要使用简单易懂的语言、解释（我是计算机萌新，很多东西不懂。重要知识你给我讲明白一下），插件名、配置项要附上中文，不要只给英文。
我对于问题描述可能不清楚，但我会尽力向你清晰地描述。你可以和我确认我的意图、教我怎么描述
PR要应用在我本地的生产实例上并实机测试实际使用场景测试，确保没有问题
PR必须要方便作者审阅。大的pr可以拆成几个小pr，方便审阅。pr不能包含任何内部审阅文本（例如给“我”的文本）
PR末尾要有建议合并顺序（相关PR）
往云端推送任何东西之前必须先让我审阅。
测试可以并行跑，充分利用我的cpu，不要浪费时间，但是注意不能挤爆内存（内存占用率不超过90%即可）
我电脑上有代理实测可以访问github
允许你自己下载任何需要的工具，最好下载安装在项目的/tools 下，方便以后使用。

---
【总指挥编排任务】
请作为总指挥（仅负责 arrangement 调度与阶段验收，禁止自己直接写业务代码，全部交给子代理执行），严格读取 `docs/arch/05_SESSION_PLAYBOOK.md` 中的 Session 1 ~ Session 7 任务清单与 `docs/arch/01~04` 四份架构蓝图，按以下严格依赖波次全自动推进「索拉里斯世界引擎（astrbot_plugin_solaris_world）」v2.0 开发：

- 第 1 波（单子代理串行，打牢地基）：派子代理完整执行 Session 1（M1 微内核与铁契约），单元测试 100% 通过后才能进入第 2 波；
- 第 2 波（2 路子代理并行）：同时派子代理分别执行 Session 2（M2 时间/模型/无状态通道）与 Session 6（M6 《鸣潮》前端控制台 + 浏览器三视口双主题实测）；
- 第 3 波（等 Session 2 验收通过后，3 路子代理并行）：同时派子代理分别执行 Session 3（M3 内容包与编译器）、Session 4（M4 世界导演）、Session 5（M5 对话/主动/NAI 生图）；
- 第 4 波（等前面全部验收通过后）：派子代理执行 Session 7（M7 总装与全量集成测试，注意先不要自动部署主机 A，等所有测试 100% 通过后用大白话向我汇报验收结果，等我确认后再部署主机 A）。

【硬性纪律】
1. 派发每个子代理时，必须把上面的最高质量标准、PR 级修坑标准、架构红线（同层卡带严禁互 import、严禁按角色 id 写死分支）、并行测试峰值内存 <90% 与对应架构文档路径完整转达给子代理；
2. 每完成一波，用简短大白话向我汇报进度与测试结果，随后自动推进下一波（直到第 4 波部署主机 A 前停下来等我确认）。
```

> **并行测试内存保护提示**：各会话在运行并行测试（如 `pytest -n`）前，请先检测本机可用内存与 CPU 核数动态计算安全并发 worker 数，避免无脑拉满核心导致峰值突破 90% 内存上限。
> **萌新万能把关小抄（随时可用）**：
> - **怕理解歪了，先发这句**：`动手写代码前，先用大白话复述一遍你理解的意思，等我确认没歪再开始做。`
> - **写完收尾验收，必发这句**：`请把所有单元测试跑一遍给我看结果，并用大白话告诉我改了哪些文件、怎么验证没 Bug。`

---

## 二、方式 A 专用：7 个独立开发会话启动指令（每段均已自包含，直接整段复制）

### Session 1：微内核地基、铁契约、事件总线、结构化脱敏日志与数据库（M1）
> **产出**：`pyproject.toml`、`requirements.txt`、`kernel/models.py`、`kernel/contracts.py`、`kernel/event_bus.py`、`kernel/registry.py`、`kernel/logger.py`、`kernel/migrations/001_init.sql`、`kernel/database.py`、`modules/base.py`、`tests/test_m1_kernel.py`

```text
token预算不限，时间预算不限，质量优先。你是资深计算机老哥，并且是世界顶级的前端设计师，对于astrbot深有心得，架构、编程能力超强，做出来的东西都必须要架构和层次极限清晰，极限优雅、极限简洁、极限易维护、极限易配置、极限易使用、极限低耦合，无bug、极限性能优化（你对每个子代理都要强调这些要求）。必须要符合仓库规范。我明确允许你以任何手段或方式全自动操作我的电脑。干活都让子代理来（子代理并行无上限），你只负责arrangement，以节省上下文，减少上下文污染。

文件（比如git）如果可以最好放在当前项目目录
我明确允许你使用我的git cli
你遇到、发现的所有bug、前端问题（包括排版问题、逻辑问题、易用性问题等）全部都要以提交pr的最高标准修复并提交pr，不要留任何坑；
所有前端风格必须要极限地美观、动画丝滑、精致、优雅、直观、符合直觉、无排版问题，质量优先，不要偷懒（你也要对做前端工作的子代理这样强调）
和我对话要使用简单易懂的语言、解释（我是计算机萌新，很多东西不懂。重要知识你给我讲明白一下），插件名、配置项要附上中文，不要只给英文。
我对于问题描述可能不清楚，但我会尽力向你清晰地描述。你可以和我确认我的意图、教我怎么描述
PR要应用在我本地的生产实例上并实机测试实际使用场景测试，确保没有问题
PR必须要方便作者审阅。大的pr可以拆成几个小pr，方便审阅。pr不能包含任何内部审阅文本（例如给“我”的文本）
PR末尾要有建议合并顺序（相关PR）
往云端推送任何东西之前必须先让我审阅。
测试可以并行跑，充分利用我的cpu，不要浪费时间，但是注意不能挤爆内存（内存占用率不超过90%即可）
我电脑上有代理实测可以访问github
允许你自己下载任何需要的工具，最好下载安装在项目的/tools 下，方便以后使用。

---
【本次唯一开发任务】
在 `<PROJECT_ROOT>\` 开发 AstrBot 插件「索拉里斯世界引擎（astrbot_plugin_solaris_world）」v2.0 的【第 1 模块 M1：微内核地基（依赖声明、数据契约、跨会话铁契约、事件总线、结构化滚动脱敏日志、插件注册表、SQLite 自动迁移与唯一原子状态写入）】。严禁越界开发业务卡带，严禁按具体角色 id 写分支。

【必读架构规范（先让子代理完整阅读）】
- docs/arch/01_ARCHITECTURE.md
- docs/arch/02_DATA_CONTRACT.md
- docs/arch/03_API_CONTRACT.md

【交付清单与必守防踩坑红线】
1. pyproject.toml & requirements.txt：声明核心依赖（`pydantic>=2.0`、`aiohttp`）与测试依赖（`pytest`、`pytest-asyncio`、`pytest-xdist`），确保任何新环境一键可复现测试。
2. kernel/models.py：严格按 02_DATA_CONTRACT.md 实现全部 Pydantic v2 开放式模型（继承 ExtensibleModel 带 ext 扩展槽、开放式类型、ChannelBinding 数组含 persona_mode、WorldEvent 含 scene_mode/planned_moves/is_public、model_routes 动态字典、debug_mode、log_level、dry_run_mode、dormant 暂离档、background_image_url、SettingFieldSpec、UIPanelSpec、LogRecord）。
3. kernel/contracts.py：跨会话铁契约——定义 EventNames（12 个标准事件名常量）、全部事件的强类型 Pydantic 载荷模型（ProactiveRequestedPayload 的必填项 `character_id`/`event_id`/`reason`/`urgency`/`dry_run`/`trace_id` 与 ChatBeforeLLMPayload 的 `character_id`/`session_umo`/`is_face_to_face`/`character_memory_digest` 均须真正强校验，不得用空默认值掩盖漏传），以及**无状态** ChannelAdapter（每方法显式传入 binding: ChannelBinding）、MediaProvider、ContentSource 三个 Protocol 抽象接口。
4. kernel/event_bus.py：极简优雅异步事件总线（<120行），支持优先级订阅、单处理器异常隔离与自动日志；**必守防坑**：
   - `on(event_name, handler=None, priority=0)` 必须**同时支持** `bus.on("事件名", fn)` 与 `@bus.on("事件名")` 装饰器两种写法，且校验事件名合法；
   - `publish(event_name, payload)` 必须对 `PAYLOAD_MODELS` 中的标准事件**真正执行 Pydantic 强校验**（缺必填字段或类型错误立刻抛出校验异常，杜绝非法载荷放行）。
5. kernel/logger.py：结构化滚动日志系统（JSONL 5MB×5 + 500 条内存环 + 桥接 AstrBot 主日志 + trace_id + 查询 + 一键脱敏排障包）；**必守防坑**：
   - 全链路正则脱敏必须覆盖 `detail`、**`message`、`traceback`、JSONL 落盘文件与 `export_diagnostic_pack()` 排障包**（掩码 `api_key=...`、`x-api-key: ...`、`Bearer ...`、`token=...`、`secret=...`、`sk-...`、`tvly-...`、`ghp_/gho_...`），严禁明文密钥流入堆栈或排障包；
   - **严禁误杀普通中文长句**（禁止用“长度≥32且空格≤1”的粗糙规则）；
   - `tail_lines()` 必须正确读取 `≤64KB` 小文件，绝不返回空字符串；
   - 轮转必须按 **UTF-8 字节数**计算体积，且 `max_files=5` 时当前文件 + 历史文件**总数严格 ≤ 5 份**（总占用 ≤ 25MB）。
6. kernel/registry.py：五大统一注册表；**必守防坑**：
   - `manifest()` 返回字段必须与 `03_API_CONTRACT.md` 和 M6 前端 `settings.js` **100% 严格一致**：直接返回 `contract_version`、`panels`、`modules`（每项含 `id`、`name`、`desc`、`enabled`、`settings_schema`）、`llm_purposes`（每项含 `key`、`label`、`desc`）、`channels`、`media_providers`、`content_sources`。
7. kernel/migrations/001_init.sql & kernel/database.py：
   - SQLite WAL 模式 + **`schema_migrations` 单事务原子迁移（严禁使用隐式自动提交的 `executescript()`，半途失败必须整份回滚）** + `module_kv` + `event_participants(event_id, character_id)` 关联表与索引 + `proactive_logs(idx_proactive_char_day)` + 全量复合索引 + `asyncio.to_thread` 异步安全读写；
   - **唯一原子状态写入与防分裂红线**：
     - `apply_relation_delta(...)` 在 `BEGIN IMMEDIATE` 事务内原子读改写、按来源限幅（导演 ±12 / 聊天 ±8）、单次事务最多升/降 1 档、保留原有 `tags`/`latest_impression`/`ext`；
     - `commit_event_with_moves(...)` 必须在同一事务内：**① `event.scene_mode == "remote"` 且 `moves` 非空时直接抛出 `ValueError` 硬拒绝；② 覆盖同一 `event.id` 时先 `DELETE FROM event_participants WHERE event_id=?` 再插新参与者（绝不残留旧参与者偷看私密事件）；③ 移动角色时同时更新 `characters.current_location_id` 列与该行 `data_json` 内的 `current_location_id`（杜绝两份数据分叉）**；
     - `WorldDatabase` 可选注入 `EventBus`，在关系变动与角色移动落盘后**统一广播一次 `relation.changed` / `character.moved`**（单一广播落点，不漏发也不重发）；
     - 新增事务级唯一私聊绑定校验方法（同一 `channel_type` 下非空 `bound_session_umo` 只能启用绑定给 1 个角色，冲突抛特定冲突异常供 API 返回 `409 SESSION_BINDING_CONFLICT`）；
   - **安全时光机快照读档**：`rollback_snapshot(snapshot_id)` 必须**先校验目标快照存在**（不存在直接抛 `KeyError`/`ValueError` 且不产生垃圾备份），回滚前自动安全备份，且**只回滚剧情数据，严格保留 `world_state` 运行配置（模型/勿扰/调试）、角色 `channel_bindings` 密钥与 `proactive_logs` 已送达记录**！
   - 提供按角色隔离的记忆查询辅助方法（`query_character_visible_events` / `query_character_diaries`）。
8. modules/base.py：定义 `WorldModule` 卡带基类（`name`、`description`、`setup`、事件订阅钩子 `register_routes(bus)`、**独立 HTTP 路由声明钩子 `web_routes()`**、`settings_schema`、`ui_panels`、`llm_purposes`，彻底消除事件订阅与 HTTP 路由混淆）。
9. tests/test_m1_kernel.py：编写扎实有效的离线单元测试（**严禁空测试与无用占位函数**），逐项回归验证上述全部红线（含：异常堆栈密钥脱敏、中文长句不误脱敏、小文件 `tail_lines`、UTF-8 轮转总份数≤5、角色移动列与 JSON 同步、旧参与者移除后无法查私密事件、`remote` 传 moves 抛 `ValueError`、无效快照抛错不建备份、读档保留密钥与运行配置、事务原子迁移回滚、唯一私聊绑定冲突拒绝、`EventBus` 拦截非法载荷与 `@bus.on` 装饰器、`Registry.manifest()` 完整字段、单一不重不漏事件广播），动态按可用内存控制并发 worker 数（峰值内存 <90%）跑通 100% 通过。
```

---

### Session 2：时间状态机、动态模型路由与 VoceChat 通道底座（M2）
> **产出**：`kernel/clock.py`、`kernel/llm_router.py`、`kernel/channels/base.py`、`kernel/channels/vocechat_dm.py`、`tests/test_m2_infra.py`

```text
token预算不限，时间预算不限，质量优先。你是资深计算机老哥，并且是世界顶级的前端设计师，对于astrbot深有心得，架构、编程能力超强，做出来的东西都必须要架构和层次极限清晰，极限优雅、极限简洁、极限易维护、极限易配置、极限易使用、极限低耦合，无bug、极限性能优化（你对每个子代理都要强调这些要求）。必须要符合仓库规范。我明确允许你以任何手段或方式全自动操作我的电脑。干活都让子代理来（子代理并行无上限），你只负责arrangement，以节省上下文，减少上下文污染。

文件（比如git）如果可以最好放在当前项目目录
我明确允许你使用我的git cli
你遇到、发现的所有bug、前端问题（包括排版问题、逻辑问题、易用性问题等）全部都要以提交pr的最高标准修复并提交pr，不要留任何坑；
所有前端风格必须要极限地美观、动画丝滑、精致、优雅、直观、符合直觉、无排版问题，质量优先，不要偷懒（你也要对做前端工作的子代理这样强调）
和我对话要使用简单易懂的语言、解释（我是计算机萌新，很多东西不懂。重要知识你给我讲明白一下），插件名、配置项要附上中文，不要只给英文。
我对于问题描述可能不清楚，但我会尽力向你清晰地描述。你可以和我确认我的意图、教我怎么描述
PR要应用在我本地的生产实例上并实机测试实际使用场景测试，确保没有问题
PR必须要方便作者审阅。大的pr可以拆成几个小pr，方便审阅。pr不能包含任何内部审阅文本（例如给“我”的文本）
PR末尾要有建议合并顺序（相关PR）
往云端推送任何东西之前必须先让我审阅。
测试可以并行跑，充分利用我的cpu，不要浪费时间，但是注意不能挤爆内存（内存占用率不超过90%即可）
我电脑上有代理实测可以访问github
允许你自己下载任何需要的工具，最好下载安装在项目的/tools 下，方便以后使用。

---
【本次唯一开发任务】
继续开发 `<PROJECT_ROOT>\` v2.0 的【第 2 模块 M2：时间流速与环境状态机、动态多模型路由、通用通信通道与 VoceChat 私聊实现】。严禁修改 M1 代码或越界开发其他模块。

【必读架构规范与前置代码】
- docs/arch/01_ARCHITECTURE.md（重点读第六节：主机 A 真机接口适配速查表）
- docs/arch/02_DATA_CONTRACT.md
- <PROJECT_ROOT>\kernel\{models,contracts,event_bus,registry,logger}.py

【交付清单】
1. kernel/clock.py：现实同步(1x)/倍速(Nx)/暂停时间推进；跨午夜勿扰判断；索拉里斯天气与无音区异常波动演进（开放式天气字符串，不写死枚举）。
2. kernel/llm_router.py：按任意用途键（director / actor / compiler 或未来新卡带声明的新用途）动态路由到 AstrBot Provider；统一剥离 <think>/<thinking> 及孤立的 </thinking> 残留；Pydantic 强校验 + 失败带错重试 1 次 + 关系变动 [-12,+12] 硬限幅 + 返回 Trace（模型/耗时/Token）+ 提供供调试模式调用的 `test_purpose(purpose)` 测速方法，并接入 kernel/logger.py 记录结构化日志。
3. kernel/channels/base.py & vocechat_dm.py：实现 kernel/contracts.py 中的**无状态** ChannelAdapter 抽象接口（`send_text(binding, text)` / `send_image(binding, ...)` / `health_check(binding)` / `send_test_handshake(binding)`——严禁在实例 `self` 保存单角色 `api_key`，所有角色共用同一本机 `http://127.0.0.1:3000` 连接池，确保多主角色零串号与热改 Key 秒生效）——发送本地图片严格实现主机 A VoceChat 0.5.41 三步接口（/api/bot/file/prepare → /api/bot/file/upload → /api/bot/send_to_user/{uid} 带 Content-Type: vocechat/file），密钥全程脱敏。
4. tests/test_m2_infra.py：Mock 测试时间流、跨夜勿扰、孤立 </thinking> 剥离、JSON 自动修复重试、限幅保护、模型测速、多角色并发传入不同 ChannelBinding 零串号、VoceChat 三步传图与通道测试，动态控制并发（峰值内存 <90%）跑通全部通过。
```

---

### Session 3：世界内容包卡带、内容自动编译器与首发内容包（M3）
> **产出**：`modules/mod_world_packs.py`、`modules/mod_content_compiler.py`、`world_packs/**`、`tests/test_m3_packs_compiler.py`

```text
token预算不限，时间预算不限，质量优先。你是资深计算机老哥，并且是世界顶级的前端设计师，对于astrbot深有心得，架构、编程能力超强，做出来的东西都必须要架构和层次极限清晰，极限优雅、极限简洁、极限易维护、极限易配置、极限易使用、极限低耦合，无bug、极限性能优化（你对每个子代理都要强调这些要求）。必须要符合仓库规范。我明确允许你以任何手段或方式全自动操作我的电脑。干活都让子代理来（子代理并行无上限），你只负责arrangement，以节省上下文，减少上下文污染。

文件（比如git）如果可以最好放在当前项目目录
我明确允许你使用我的git cli
你遇到、发现的所有bug、前端问题（包括排版问题、逻辑问题、易用性问题等）全部都要以提交pr的最高标准修复并提交pr，不要留任何坑；
所有前端风格必须要极限地美观、动画丝滑、精致、优雅、直观、符合直觉、无排版问题，质量优先，不要偷懒（你也要对做前端工作的子代理这样强调）
和我对话要使用简单易懂的语言、解释（我是计算机萌新，很多东西不懂。重要知识你给我讲明白一下），插件名、配置项要附上中文，不要只给英文。
我对于问题描述可能不清楚，但我会尽力向你清晰地描述。你可以和我确认我的意图、教我怎么描述
PR要应用在我本地的生产实例上并实机测试实际使用场景测试，确保没有问题
PR必须要方便作者审阅。大的pr可以拆成几个小pr，方便审阅。pr不能包含任何内部审阅文本（例如给“我”的文本）
PR末尾要有建议合并顺序（相关PR）
往云端推送任何东西之前必须先让我审阅。
测试可以并行跑，充分利用我的cpu，不要浪费时间，但是注意不能挤爆内存（内存占用率不超过90%即可）
我电脑上有代理实测可以访问github
允许你自己下载任何需要的工具，最好下载安装在项目的/tools 下，方便以后使用。

---
【本次唯一开发任务】
开发 `<PROJECT_ROOT>\` v2.0 的【第 3 模块 M3：世界内容包卡带、内容自动采集编译器卡带与首发高质感内容包】。

【必读架构规范与前置代码】
- docs/arch/01_ARCHITECTURE.md
- docs/arch/02_DATA_CONTRACT.md
- docs/arch/03_API_CONTRACT.md
- <PROJECT_ROOT>\kernel\{models,contracts,database,registry,logger,llm_router}.py & modules/base.py

【交付清单】
1. modules/mod_world_packs.py：继承 WorldModule，实现 world_packs/*.json 热加载、严格校验、字段级人工锁 locked_fields 防覆盖、导出备份，通过 `web_routes()` 声明 `03_API_CONTRACT.md` 中 `/console/mod/world_packs/*` 全部 HTTP 路由（保存角色 `channel_bindings` 时调用微内核唯一私聊绑定校验，冲突保留原绑定并返回 `409 SESSION_BINDING_CONFLICT`；关键操作接入 kernel/logger.py）。
2. modules/mod_content_compiler.py：继承 WorldModule，实现 kernel/contracts.py 中的可插拔 ContentSource 采集源抽象（内置 Tavily 联网搜索、Wiki URL 抓取清洗、视频字幕/剧情文稿解析 3 种源），编译生成 RegionPack / CharacterProfile / StoryArc 草案 + Diff 对比，通过 `web_routes()` 声明 `/console/mod/content_compiler/*` 路由（审批入库时严格保护 locked_fields）。
3. 生成高质感首发内容包 world_packs/：
   - 地图：瑝珑·今州(jinzhou.json，鎏金#d4af37/玉青#2fb8a6，6~7节点) + 黑海岸(black_shores.json，星海蓝#4d9eff/莹蝶青#5ce1d6，4~5节点，经中枢信标与今州联通)；
   - 首位主角色：调月莉音(rio.json，origin_type="visitor"，来自蔚蓝档案基沃托斯，因空间/频率异常穿越到今州；halo_mode="subtle_reactive" 若隐若现型光环；初始关系 stranger 初识；贴合原作高冷克制+笨拙温柔并随5档关系逐步解锁亲密互动；danbooru_tag="rio (blue archive)")；
   - 今州五女常驻配角：今汐(jinhsi)、长离(changli)、散华(sanhua，带视界察觉莉音异常频率的跨世界钩子)、秧秧(yangyang)、吟霖(yinlin)；
   - 玩家占位档案(player.json) 与 序幕+初始暗线(arcs/prologue_arrival.json，终端加密信号初遇)。
4. tests/test_m3_packs_compiler.py：校验全部首发 JSON 通过 Pydantic 与导入测试，Mock 测试编译器草案、Diff 与 locked_fields 保护，动态控内存并发跑通。
```

---

### Session 4：世界导演引擎卡带（3 步推演 + 微型剧场 + 日记 + 暗线）（M4）
> **产出**：`modules/mod_director.py`、`tests/test_m4_director.py`

```text
token预算不限，时间预算不限，质量优先。你是资深计算机老哥，并且是世界顶级的前端设计师，对于astrbot深有心得，架构、编程能力超强，做出来的东西都必须要架构和层次极限清晰，极限优雅、极限简洁、极限易维护、极限易配置、极限易使用、极限低耦合，无bug、极限性能优化（你对每个子代理都要强调这些要求）。必须要符合仓库规范。我明确允许你以任何手段或方式全自动操作我的电脑。干活都让子代理来（子代理并行无上限），你只负责arrangement，以节省上下文，减少上下文污染。

文件（比如git）如果可以最好放在当前项目目录
我明确允许你使用我的git cli
你遇到、发现的所有bug、前端问题（包括排版问题、逻辑问题、易用性问题等）全部都要以提交pr的最高标准修复并提交pr，不要留任何坑；
所有前端风格必须要极限地美观、动画丝滑、精致、优雅、直观、符合直觉、无排版问题，质量优先，不要偷懒（你也要对做前端工作的子代理这样强调）
和我对话要使用简单易懂的语言、解释（我是计算机萌新，很多东西不懂。重要知识你给我讲明白一下），插件名、配置项要附上中文，不要只给英文。
我对于问题描述可能不清楚，但我会尽力向你清晰地描述。你可以和我确认我的意图、教我怎么描述
PR要应用在我本地的生产实例上并实机测试实际使用场景测试，确保没有问题
PR必须要方便作者审阅。大的pr可以拆成几个小pr，方便审阅。pr不能包含任何内部审阅文本（例如给“我”的文本）
PR末尾要有建议合并顺序（相关PR）
往云端推送任何东西之前必须先让我审阅。
测试可以并行跑，充分利用我的cpu，不要浪费时间，但是注意不能挤爆内存（内存占用率不超过90%即可）
我电脑上有代理实测可以访问github
允许你自己下载任何需要的工具，最好下载安装在项目的/tools 下，方便以后使用。

---
【本次唯一开发任务】
开发 `<PROJECT_ROOT>\` v2.0 的【第 4 模块 M4：世界导演卡带（modules/mod_director.py）】。严禁直接 import proactive 或 visual_nai，所有跨模块通知必须通过 EventBus 广播！

【必读架构规范与前置代码】
- docs/arch/01_ARCHITECTURE.md
- docs/arch/02_DATA_CONTRACT.md
- docs/arch/03_API_CONTRACT.md
- <PROJECT_ROOT>\kernel\{models,contracts,database,event_bus,logger,clock,llm_router}.py & modules/base.py

【交付清单】
1. modules/mod_director.py（继承 WorldModule，严格遵守「角色 = 数据」红线，严禁按具体角色 id 写分支，全部使用 kernel/contracts.py 常量与强类型载荷）：
   - 全局 asyncio.Lock 保护的 `run_tick(force_proactive=False, god_drop=None, dry_run=None)`（忽略 `dormant` 暂离角色；支持演练模式不触发真实推送；每次推演生成统一 `trace_id` 贯穿全流程结构化日志）；
   - 三级记忆金字塔拼装（L1 近 6~8 事件 + L2 近 7 天公开日结【严禁混入任何角色的私密日记】+ L3 永久里程碑，稳定在 4k~8k 黄金上下文）；
   - 质量优先 3 步推演：
     - Step1 定场（70%日常/20%社交波澜/10%危机；内置**最近 5 次事件防重复指纹**；**同大区可达性约束**：`in_person` 场景要求参与者与场景同大区可达，跨区必须经 `beacon` 显式写入 `planned_moves`，远程隔空联系须标 `scene_mode="remote"` 不改位置，彻底防瞬移又不锁死社交互动）；
     - Step2 后台微型剧场（4~6 轮对演，严格遵守 5 档关系红线、跨世界认知盲区、**各角色信息视角隔离**，以及**玩家主权与角色独立立场铁律**——角色拥有独立目标与边界，可拒绝/协商/有限配合/真诚配合，后台推演严禁替玩家说话、移动或代签承诺）；
     - Step3 结算（通过 `database.commit_event_with_moves(...)` 与 `database.apply_relation_delta(...)` 唯一原子写入接口落盘事件、参与者索引、角色新坐标与限幅关系变动；由微内核单一落点广播 `character.moved`/`relation.changed` 杜绝重复广播；若建议主动联系，仅从「非休眠且有启用 `channel_binding`」的候选角色中挑选并在 `ProactiveRequestedPayload` 显式携带全部必填字段），按序广播强类型事件；
   - 实现第 0 幕序幕执行（重置已完成序幕受 `debug_mode` 门禁保护）、世界日终自动生成 L2 公开日结（不含私密日记）+ 各主角色独立私密日记 + 每日自动快照，并通过 `web_routes()` 声明 `/console/mod/director/*` HTTP 路由（非调试模式精简隐藏底层 trace）。
2. tests/test_m4_director.py：Mock 跑通「序幕 → 连续 3 次推演与防复读/同大区可达/remote 场景 → 结算原子同步坐标与 event_participants → 主动建议携带 character_id 且排除无绑定配角 → 演练模式 → 调试门禁 → 空投事件 → 暂离角色不参与 → 跨日生成纯公开日结与独立私密日记 → 并发锁拒绝重入」，动态控内存并发跑通。
```

---

### Session 5：对话反哺、主动聊天与 NAI 视觉联动卡带（M5）
> **产出**：`modules/mod_chat_bridge.py`、`modules/mod_proactive.py`、`modules/mod_visual_nai.py`、`tests/test_m5_bridges.py`

```text
token预算不限，时间预算不限，质量优先。你是资深计算机老哥，并且是世界顶级的前端设计师，对于astrbot深有心得，架构、编程能力超强，做出来的东西都必须要架构和层次极限清晰，极限优雅、极限简洁、极限易维护、极限易配置、极限易使用、极限低耦合，无bug、极限性能优化（你对每个子代理都要强调这些要求）。必须要符合仓库规范。我明确允许你以任何手段或方式全自动操作我的电脑。干活都让子代理来（子代理并行无上限），你只负责arrangement，以节省上下文，减少上下文污染。

文件（比如git）如果可以最好放在当前项目目录
我明确允许你使用我的git cli
你遇到、发现的所有bug、前端问题（包括排版问题、逻辑问题、易用性问题等）全部都要以提交pr的最高标准修复并提交pr，不要留任何坑；
所有前端风格必须要极限地美观、动画丝滑、精致、优雅、直观、符合直觉、无排版问题，质量优先，不要偷懒（你也要对做前端工作的子代理这样强调）
和我对话要使用简单易懂的语言、解释（我是计算机萌新，很多东西不懂。重要知识你给我讲明白一下），插件名、配置项要附上中文，不要只给英文。
我对于问题描述可能不清楚，但我会尽力向你清晰地描述。你可以和我确认我的意图、教我怎么描述
PR要应用在我本地的生产实例上并实机测试实际使用场景测试，确保没有问题
PR必须要方便作者审阅。大的pr可以拆成几个小pr，方便审阅。pr不能包含任何内部审阅文本（例如给“我”的文本）
PR末尾要有建议合并顺序（相关PR）
往云端推送任何东西之前必须先让我审阅。
测试可以并行跑，充分利用我的cpu，不要浪费时间，但是注意不能挤爆内存（内存占用率不超过90%即可）
我电脑上有代理实测可以访问github
允许你自己下载任何需要的工具，最好下载安装在项目的/tools 下，方便以后使用。

---
【本次唯一开发任务】
开发 `<PROJECT_ROOT>\` v2.0 的【第 5 模块 M5：对话联动、主动聊天与 NAI 视觉三张独立卡带】。三张卡带互不 import，全部通过 EventBus 与 Registry 协作。

【必读架构规范与前置代码】
- docs/arch/01_ARCHITECTURE.md（重点读第六节：主机 A 真机接口适配速查表）
- docs/arch/02_DATA_CONTRACT.md
- docs/arch/03_API_CONTRACT.md
- <PROJECT_ROOT>\kernel\{models,contracts,database,event_bus,registry,logger,clock,llm_router}.py & kernel/channels/vocechat_dm.py & modules/base.py

【交付清单】
1. modules/mod_chat_bridge.py（严守「角色 = 数据」红线，禁止按角色 id 写分支）：
   - 订阅 EventNames.CHAT_BEFORE_LLM：仅对匹配到角色 channel_bindings[].bound_session_umo 的会话生效（绝不污染原有 Bot 与 QQ，与 livingmemory 互补）；
   - **多角色记忆视角隔离（核心！）**：通过 `database.query_character_visible_events(char_id)` 与 `query_character_diaries(char_id)` 组装 `character_memory_digest`——仅注入该角色亲历的近 6 条事件、所在大区公开大事件、个人里程碑及**仅该角色本人的私密日记**，绝不泄漏他人私密内容；
   - 支持 `ChannelBinding.persona_mode`：`takeover`（默认，由索拉里斯引擎全权注入角色完整人设+此刻世界状态+角色隔离记忆+5档关系行为守则+「角色独立立场/绝不替玩家代做决定」守则）与 `append`（保留原人格仅追加状态卡）；
   - **面对面 vs 远程终端自动感知**：比对玩家与角色当前位置——同地点注入「此刻正面对面待在【某地】」，异地注入「正通过索拉里斯加密终端远程联络」；
   - 订阅 EventNames.CHAT_IDLE_SUMMARY：提取聊天中玩家的承诺待办、情绪与关系微调，**严禁直接 UPDATE relations**，必须统一调用 `database.apply_relation_delta(..., source_module="mod_chat_bridge")`（单次聊天限幅 [-8,+8]、最多变 1 档，由微内核单一落点广播 `relation.changed`）；通过 `web_routes()` 声明 `/console/mod/chat_bridge/*` 待办路由。
2. modules/mod_proactive.py：
   - 订阅 EventNames.WORLD_PROACTIVE_REQUESTED：按载荷中的 `character_id` 校验角色非休眠且有启用 `channel_binding`、演练模式（dry_run 时仅返回预览不发手机）、勿扰时段、**全局每日总上限**（`max_proactive_per_day`）与**按 `character_id` 独立计算的冷却时间与连续未回复停发上限**（防多角色连坐）；
   - 调 actor 模型生成符合关系阶段的自然消息，拆分为 2~3 条短句间隔 1~3 秒，通过 Registry 查到对应 `channel_type` 的无状态 ChannelAdapter，显式传入该角色最新 `binding` 发出，并调用上下文回写回调（严格遵守主机 A 真机规范：**绝不误用强制写 user 角色的 `append_message`**，须确保会话存在后以正确的 `assistant` 角色写入！）；全链路写入结构化日志。
3. modules/mod_visual_nai.py：
   - 向 Registry 注册 `nai_image` 媒体适配器并订阅 EventNames.WORLD_MEDIA_REQUESTED（遵守全局每日发图总上限与演练模式，失败记入日志并优雅降级为纯文字）；
   - 只读读取 `/home/bot/AstrBot/data/plugin_data/astrbot_plugin_danbooru_lookup/cache.json` 取精准角色标签，结合 current_outfit、signature_traits、**数据字段 `visual.halo_mode`**（严禁写死角色 id）与地点天气生成 NAI 5 场景词，并**通过注入的 NAI 回调直接复用主机 A `astrbot_plugin_nai_image._generate_one(..., apply_outfit=False)`** 出图发往对应无状态 ChannelAdapter。
4. tests/test_m5_bridges.py：全量离线 Mock 单测覆盖三张卡带隔离、双角色私密日记/亲历记忆严格不串、聊天反哺经唯一 `apply_relation_delta` 落库、persona_mode 双模式、面对面/远程终端感知、多角色独立冷却与未回复防连坐、演练模式、分段发送、正确 assistant 回写、Danbooru 只读与 NAI 降级及日志记录，动态控内存并发跑通。
```

---

### Session 6：世界顶级《鸣潮》主题可插拔前端控制台（M6）
> **产出**：`views/world_console/index.html`、`styles/{tokens,app}.css`、`js/{api,store,shell,map_view}.js`、`js/panels/{chronicle,characters,compiler,settings}.js`

```text
token预算不限，时间预算不限，质量优先。你是资深计算机老哥，并且是世界顶级的前端设计师，对于astrbot深有心得，架构、编程能力超强，做出来的东西都必须要架构和层次极限清晰，极限优雅、极限简洁、极限易维护、极限易配置、极限易使用、极限低耦合，无bug、极限性能优化（你对每个子代理都要强调这些要求）。必须要符合仓库规范。我明确允许你以任何手段或方式全自动操作我的电脑。干活都让子代理来（子代理并行无上限），你只负责arrangement，以节省上下文，减少上下文污染。

文件（比如git）如果可以最好放在当前项目目录
我明确允许你使用我的git cli
你遇到、发现的所有bug、前端问题（包括排版问题、逻辑问题、易用性问题等）全部都要以提交pr的最高标准修复并提交pr，不要留任何坑；
所有前端风格必须要极限地美观、动画丝滑、精致、优雅、直观、符合直觉、无排版问题，质量优先，不要偷懒（你也要对做前端工作的子代理这样强调）
和我对话要使用简单易懂的语言、解释（我是计算机萌新，很多东西不懂。重要知识你给我讲明白一下），插件名、配置项要附上中文，不要只给英文。
我对于问题描述可能不清楚，但我会尽力向你清晰地描述。你可以和我确认我的意图、教我怎么描述
PR要应用在我本地的生产实例上并实机测试实际使用场景测试，确保没有问题
PR必须要方便作者审阅。大的pr可以拆成几个小pr，方便审阅。pr不能包含任何内部审阅文本（例如给“我”的文本）
PR末尾要有建议合并顺序（相关PR）
往云端推送任何东西之前必须先让我审阅。
测试可以并行跑，充分利用我的cpu，不要浪费时间，但是注意不能挤爆内存（内存占用率不超过90%即可）
我电脑上有代理实测可以访问github
允许你自己下载任何需要的工具，最好下载安装在项目的/tools 下，方便以后使用。

---
【本次唯一开发任务】
开发 `<PROJECT_ROOT>\views\world_console\` 的【第 6 模块 M6：AstrBot 内置《鸣潮》盘古终端风格可插拔控制台前端】。

【必读架构规范】
- docs/arch/03_API_CONTRACT.md
- docs/arch/04_UI_SPEC.md
- <DANBOORU_PLUGIN_ROOT>\views\manager\index.html（参考 Bridge SDK 写法）

【交付清单与极致美学标准】
1. 《鸣潮》盘古终端视觉灵魂：四芒星(✦)与菱形信标纹饰、顶栏 60fps 细线声波频率实时动画、按大区丝滑切换氛围色（今州鎏金玉青 / 黑海岸星海蓝 / 未来大区自动读 theme_accent）、柔和圆角亚克力毛玻璃（延续原 NAI 面板高级质感）、**数据驱动的光环微光彩蛋**（读取 `visual.halo_mode === "subtle_reactive"` 触发，严禁写死角色 `id === "rio"`！）；完整双主题自动同步 AstrBot 的 `<html data-theme="dark|light">`。
2. 永不锁死的可插拔外壳：shell.js 读取 `GET console/manifest` 动态生成导航 Tab 并按需懒加载 `panels/*.js`；settings.js 按 `manifest.modules` 和 `manifest.llm_purposes` 自动渲染卡带开关、中文设置表单与模型热切换下拉（未来加新卡带零改前端外壳！）。
3. 5 大首发面板 + 纯净/调试双态打磨到极致：
   - 交互式索拉里斯拓扑地图（SVG/Canvas 60fps 平滑缩放平移、淡雅等高线 + **直接拖拽上传本地《鸣潮》地图底图**、无音区红雷达脉冲、角色头像缓动位移、同地点「此刻面对面」徽标、玩家金色星标、「✨ 一键自动舒展排版」防重叠按钮、点击抽屉移动/空投/拖拽编辑节点）；
   - 世界编年史 + 剧本式后台微型剧场回放（`scene_mode === "remote"` 显示「✦ 终端远程连线」徽标；底层 Trace 仅在开启调试模式时优雅呈现）；
   - 角色状态三进度条、本地头像拖拽上传、衣橱、活跃层级切换（含「暂离休眠」）、跨世界认知词墙、关系网微调与信纸质感「偷看私密日记」；
   - 内容自动编译器（联网/Wiki/视频 3 选 1 → 可视化表单 + Diff 审批）；
   - 独立设置中心（全中文萌新友好说明 + 玩家自定义身份 + **VoceChat 独立 Bot 3 步绑定向导、AstrBot 已有会话下拉点选与「人设全权接管/追加」开关** + 时光机存档/读档 + 内容包导出 + **「开发者 / 调试模式」总开关**）；
   - **日常纯净模式 vs 开发者调试模式**：默认关闭时纯净沉浸无干扰（有近期报错仅在设置中心显示极克制红点提示）；开启后顶栏亮起 `✦ DEBUG` 胶囊，丝滑展开**「开发者调试工具箱」**（演练模式、一键测试 VoceChat 通道、一键测速三用途模型、强推演化、重置序幕）与**「实时运行日志与一键排障台」**（级别/卡带/关键字筛选、自动刷新、`trace_id` 堆栈展开、一键复制最近报错、一键导出全自动脱敏排障包）。
4. 零外部 CDN、零构建链，内置丰富 Mock 预览模式（含纯净态/调试态/模拟报错日志切换），并亲自用浏览器实测 1440px / 1024px / 390px 三档视口与浅色/深色双主题，确保零排版错位、零文字溢出、60fps 丝滑动画。
```

---

### Session 7：极简薄壳总装、端到端集成测试与主机 A 部署（M7）
> **产出**：`metadata.yaml`、`_conf_schema.json`、`main.py`、`README.md`、`tests/test_m7_integration.py`

```text
token预算不限，时间预算不限，质量优先。你是资深计算机老哥，并且是世界顶级的前端设计师，对于astrbot深有心得，架构、编程能力超强，做出来的东西都必须要架构和层次极限清晰，极限优雅、极限简洁、极限易维护、极限易配置、极限易使用、极限低耦合，无bug、极限性能优化（你对每个子代理都要强调这些要求）。必须要符合仓库规范。我明确允许你以任何手段或方式全自动操作我的电脑。干活都让子代理来（子代理并行无上限），你只负责arrangement，以节省上下文，减少上下文污染。

文件（比如git）如果可以最好放在当前项目目录
我明确允许你使用我的git cli
你遇到、发现的所有bug、前端问题（包括排版问题、逻辑问题、易用性问题等）全部都要以提交pr的最高标准修复并提交pr，不要留任何坑；
所有前端风格必须要极限地美观、动画丝滑、精致、优雅、直观、符合直觉、无排版问题，质量优先，不要偷懒（你也要对做前端工作的子代理这样强调）
和我对话要使用简单易懂的语言、解释（我是计算机萌新，很多东西不懂。重要知识你给我讲明白一下），插件名、配置项要附上中文，不要只给英文。
我对于问题描述可能不清楚，但我会尽力向你清晰地描述。你可以和我确认我的意图、教我怎么描述
PR要应用在我本地的生产实例上并实机测试实际使用场景测试，确保没有问题
PR必须要方便作者审阅。大的pr可以拆成几个小pr，方便审阅。pr不能包含任何内部审阅文本（例如给“我”的文本）
PR末尾要有建议合并顺序（相关PR）
往云端推送任何东西之前必须先让我审阅。
测试可以并行跑，充分利用我的cpu，不要浪费时间，但是注意不能挤爆内存（内存占用率不超过90%即可）
我电脑上有代理实测可以访问github
允许你自己下载任何需要的工具，最好下载安装在项目的/tools 下，方便以后使用。

---
【本次唯一开发任务】
完成 `<PROJECT_ROOT>\` v2.0 的【第 7 模块 M7：薄壳总装（main.py）、全链路端到端集成验证与主机 A 正式上线】。

【必读架构规范与前置文件】
- docs/arch/01_ARCHITECTURE.md
- docs/arch/02_DATA_CONTRACT.md
- docs/arch/03_API_CONTRACT.md
- <LOCAL_SERVER_HANDOFF.md>（主机 A 登录与环境详情）
- <PROJECT_ROOT>\ 下已完成的全部 kernel/、modules/、world_packs/、views/

【交付清单】
1. 编写 metadata.yaml（声明 views: [world_console]）、精简中文版 _conf_schema.json 与完整 README.md（附 3 步萌新 VoceChat 独立 Bot 接入与 172.17.0.1:8081 配置说明）。
2. 编写极简薄壳 main.py（控制在 180~230 行内，不含业务逻辑）：
   - 启动微内核（Logger 结构化滚动日志 + Database 自动迁移 + EventBus + Registry + Clock + LLMRouter + 无状态 VoceChatDM 通道适配器按 `channel_type="vocechat_dm"` 注册）；
   - 自动装配 6 张首发卡带（受 enabled_modules 控制）并首次初始化导入 world_packs/；
   - 将微内核主干接口 + 本地素材上传/读取（`console/assets/upload` 与 `console/assets/get`，走 Bridge SDK Base64 JSON，严格防路径穿越与 5MB 限制）+ 受 `debug_mode` 403 门禁保护的诊断与日志接口（`console/debug/*`）+ 遍历各卡带 `web_routes()` 统一挂载到 AstrBot `register_web_api`（`console/manifest` 直接透传微内核 `Registry.manifest()` 零胶水转换）；
   - 汇总 AstrBot 已发现会话列表供 `bootstrap.available_sessions` 下拉点选；
   - 注册定时心跳协程、AstrBot `on_llm_request` 钩子、闲置对话反哺钩子，并严格按 01_ARCHITECTURE.md 第六节对接主机 A 真实 `ConversationManager`（正确 assistant 角色写回，绝不误用 `append_message`）与 `astrbot_plugin_nai_image._generate_one(..., apply_outfit=False)`。
3. 编写 tests/test_m7_integration.py，动态按可用内存控制并发（峰值内存 <90%）跑通 M1~M7 全量单元测试与端到端集成测试（特别覆盖多主角色并发零串号/记忆隔离/防连坐/原子状态写入、debug_mode 403 门禁、日志脱敏排障导出、素材防穿越上传与完整链路），达到 PR 最高标准，零报错、零隐患。
4. 向我用大白话汇报验收结果并征得我确认后，再部署到主机 A（属主 bot:bot），重启 astrbot 验证日志零报错、「索拉里斯控制台」正常打开（注意：VoceChat 调月莉音独立 Bot 账号由我自己创建并填入面板，不需要你代建）。
```
