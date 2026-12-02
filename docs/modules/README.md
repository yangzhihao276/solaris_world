# 索拉里斯世界引擎 v2.0 · 模块任务树

这里是实施与 GitHub 分派入口。`docs/modules/` 只存任务书，不放业务代码；真正的卡带仍在仓库根目录的 `modules/`。把任务书拆到独立目录，主线程可按依赖分派，实施者可沿相对链接找到前置契约、能改的文件和验收项，不必每次通读所有模块。GitHub 的 Milestone、Issue 和 PR 分别用于跟踪模块、子任务和实际改动。

**从哪里开始：** [仓库首页](../../README.md) · [协作规则 AGENTS.md](../../AGENTS.md) · [四阶段总调度](../arch/05_SESSION_PLAYBOOK.md)。**`docs/arch/` 是唯一权威设计事实源，`docs/modules/` 始终与其同步。** 实现以 [总架构](../arch/01_ARCHITECTURE.md)、[数据契约](../arch/02_DATA_CONTRACT.md)、[API 契约](../arch/03_API_CONTRACT.md)、[界面规范](../arch/04_UI_SPEC.md) 为准；部署只在确认后进行，[公开交接模板](../SERVER_HANDOFF.example.md) 仅供脱敏参照。

**M6 设计与编码前按任务必看参考图（`docs/images/`）：** [界面参考](../images/界面参考.webp)；地图氛围：[今州](../images/今州.webp)、[黑海岸](../images/黑海岸.webp)（首发），[黎那汐塔](../images/黎那汐塔.webp)、[拉海洛](../images/拉海洛地图.webp)（仅扩展参考）。

## 完整任务树

- [M1 微内核地基](./01-kernel-core/README.md) · 阶段 1
  - [M1.1 模型与契约](./01-kernel-core/01-models-and-contracts/README.md) · 依赖声明、开放模型、12 事件、路由协议与卡带基类
  - [M1.2 事件总线与注册表](./01-kernel-core/02-event-bus-and-registry/README.md) · 强校验异步总线与能力清单
  - [M1.3 脱敏日志](./01-kernel-core/03-logger/README.md) · 结构化日志、滚动与排障导出
  - [M1.4 安全本地素材](./01-kernel-core/04-assets/README.md) · 上传校验、存取与素材引用
  - [M1.5 控制台服务](./01-kernel-core/05-console-service/README.md) · 主干、调试、素材与快照接口聚合
  - [M1.6 数据库与快照](./01-kernel-core/06-database-and-snapshots/README.md) · 方案 A（标准库 `sqlite3`）、原子迁移与精准读档
  - [M1 横向验收：架构红线守护](#m1-架构红线守护与-m7-回归) · AST 静态校验和 GitHub Actions 门禁（蓝图）
- [M2 微内核运行底座](./02-kernel-runtime/README.md) · 阶段 2
  - [M2.1 双时钟与天气](./02-kernel-runtime/01-clock-and-weather/README.md) · 现实墙钟、世界日、重启对齐与开放天气
  - [M2.2 动态模型路由](./02-kernel-runtime/02-llm-router/README.md) · 按用途调用、解析、重试与测速
  - [M2.3 无状态通道](./02-kernel-runtime/03-channel-adapters/README.md) · 私聊通道、共享发信池与三步传图
- [M3 世界内容包与编译器](./03-world-content/README.md) · 阶段 3
  - [M3.1 世界内容包卡带](./03-world-content/01-world-packs-module/README.md) · 导入校验、字段锁、保存与导出
  - [M3.2 内容自动编译器](./03-world-content/02-content-compiler/README.md) · 三种采集源、草案 Diff 与审批
  - [M3.3 首发世界数据包](./03-world-content/03-starter-packs-data/README.md) · 首发 11 份 JSON，含初始关系 `relations.json`
- [M4 世界导演](./04-world-director/README.md) · 阶段 3
  - [M4.1 推演流水线](./04-world-director/01-simulation-pipeline/README.md) · 定场、微型剧场与原子结算
  - [M4.2 生命周期与路由](./04-world-director/02-lifecycle-and-routes/README.md) · 序幕、日结、暗线、日记及控制台接口
- [M5 对话、主动联系与生图](./05-interaction-and-media/README.md) · 阶段 3
  - [M5.1 对话桥接](./05-interaction-and-media/01-chat-bridge/README.md) · 隔离记忆注入、闲置反哺与待办
  - [M5.2 主动联系](./05-interaction-and-media/02-proactive-messenger/README.md) · 防打扰、未回复清零、发送与配额
  - [M5.3 NAI 视觉](./05-interaction-and-media/03-visual-nai/README.md) · 只读标签库、生图发送与降级
- [M6 世界控制台](./06-world-console-ui/README.md) · 阶段 2
  - [M6.1 主题与可插拔外壳](./06-world-console-ui/01-theme-and-shell/README.md) · 双主题、Bridge、Manifest 与 Mock
  - [M6.2 地图视图](./06-world-console-ui/02-map-view/README.md) · 地图交互、本地底图与批量排版
  - [M6.3 编年史面板](./06-world-console-ui/03-panel-chronicle/README.md) · 暗线、剧场回放与主动／生图记录
  - [M6.4 角色档案面板](./06-world-console-ui/04-panel-characters/README.md) · 档案、关系、待办和日记
  - [M6.5 编译器面板](./06-world-console-ui/05-panel-compiler/README.md) · 采集、预览与差异审批
  - [M6.6 设置与调试面板](./06-world-console-ui/06-panel-settings-and-debug/README.md) · 设置、绑定、快照和排障
- [M7 薄壳总装与部署](./07-assembly-and-deploy/README.md) · 阶段 4
  - [M7.1 插件薄壳与 Web API](./07-assembly-and-deploy/01-plugin-shell-and-api/README.md) · 配置、组件装配、首次导入、路由挂载
  - [M7.2 宿主钩子与部署](./07-assembly-and-deploy/02-host-hooks-and-deploy/README.md) · 心跳、对话接线、端到端验收与确认后实测

## 导航与编排速查

具体文件清单和子任务限制见相应任务书；下表归纳各模块的核心产出和共享文件门槛。规划源码不做链接。

| 模块 | 阶段 / 子任务 | 从本页出发的核心路径 | 仓库根路径 | 并发／串行约束 |
|---|---|---|---|---|
| [M1 微内核](./01-kernel-core/README.md) | 1 / 6 | `../../pyproject.toml`、`../../requirements.txt`、`../../kernel/`、`../../modules/base.py` | `pyproject.toml`、`requirements.txt`、`kernel/`、`modules/base.py` | 模型契约和素材可先并行；契约落定后总线和日志可并行，数据库在总线后；控制台服务最后联调。 |
| [M2 运行底座](./02-kernel-runtime/README.md) | 2 / 3 | `../../kernel/clock.py`、`../../kernel/llm_router.py`、`../../kernel/channels/` | `kernel/clock.py`、`kernel/llm_router.py`、`kernel/channels/` | M1 通过后与 M6 同时起跑；三个实现分开写、分别验。 |
| [M3 世界内容](./03-world-content/README.md) | 3 / 3 | `../../modules/mod_world_packs.py`、`../../modules/mod_content_compiler.py`、`../../world_packs/` | `modules/mod_world_packs.py`、`modules/mod_content_compiler.py`、`world_packs/` | 两张卡带和数据可独立实施；首发数据最终经真实加载路径联验。 |
| [M4 世界导演](./04-world-director/README.md) | 3 / 2 | `../../modules/mod_director.py` | `modules/mod_director.py` | `01 → 02` 串行或在同一 PR 内按序实施，禁止并发修改同一文件。 |
| [M5 交互与媒体](./05-interaction-and-media/README.md) | 3 / 3 | `../../modules/mod_chat_bridge.py`、`../../modules/mod_proactive.py`、`../../modules/mod_visual_nai.py` | `modules/mod_chat_bridge.py`、`modules/mod_proactive.py`、`modules/mod_visual_nai.py` | 三卡带平行实施，按事件与注入回调联验；不互相导入。 |
| [M6 世界控制台](./06-world-console-ui/README.md) | 2 / 6 | `../../views/world_console/` | `views/world_console/` | 默认 M1 验收后与 M2 并行；可按 API/UI 契约提前做 Mock，M1 契约定稿后必须对齐。先固定外壳、Bridge 与状态边界，再并发开发各独占视图。 |
| [M7 总装部署](./07-assembly-and-deploy/README.md) | 4 / 2 | `../../metadata.yaml`、`../../_conf_schema.json`、`../../main.py`、[根 README](../../README.md) | `metadata.yaml`、`_conf_schema.json`、`main.py`、`README.md` | M1～M6 全部通过后，`01 → 02` 串行或在同一 PR 内按序实施，禁止并发修改 `main.py`；验收后另等部署确认。 |

## 四阶段依赖与并行编排

```text
阶段 1：M1 微内核 ── 验收通过 ──┬─ 阶段 2：M2 运行底座 ── 验收通过 ──┬─ 阶段 3：M3 世界内容 ──┐
                                 │                                      ├─         M4 世界导演 ──┤
                                 │                                      └─         M5 互动媒体 ──┤
                                 └─ 阶段 2：M6 前端控制台 ─────────────────────────────────────┤
                                                                                       M1～M6 全部验收
                                                                                               ↓
                                                                            阶段 4：M7 总装与本地端到端验收
                                                                                               ↓
                                                                             汇报结果 → 用户明确确认 → 实机测试
```

`M1 → M2 ∥ M6 → M3 ∥ M4 ∥ M5 → M7` 是默认波次，不是每个节点都要等上一组全部结束。M1 的必需离线验收须 100% 通过；M6 默认待 M1 验收后与 M2 并行，提前 Mock 的字段则须在 M1 契约定稿后对齐。M3/M4/M5 只等 M1 和 M2，不等 M6，也不横向导入。M7 才统一等待六个主模块全部验收通过。

## 全局公共协作准则

本节是任务树的公共规则来源；子模块只补自身约束，不另维护一套规则。

1. **分工与授权。** [AGENTS.md](../../AGENTS.md) 优先。T3 Code 主线程负责澄清需求、方案、分派、进度和最终只读验收；查文件、实现、命令和验证委派 Claude CLI。首派前用 `orchestrator_capabilities` 确认可用能力，再用 `delegate_task`，默认 `claudeAgent / group/smart-split`。T3 Code 主线程遇工具不可用应说明原因及范围，不换提供方、不自行实施；非 T3 Code 多代理环境按 `AGENTS.md` 第 3 节回退。任务书写明目标、可读／可写路径、前置依赖、交付和验证；无冲突且资源允许才并行，修改同一文件或有前置依赖则串行。回报实际改动、验证证据、未验项与子线程链接（如有）。
2. **架构与质量。** 依赖只向下，各业务卡带通过 `EventBus`、`Registry` 和公开注入接口协作，严禁横向 `import`。角色差异放数据，不按角色 ID 写分支。路径按插件位置跨平台推导，约定允许覆盖的路径用配置项覆盖，不写死主机路径。源代码用详细中文注释说明关键接口、校验、事务、接线与隔离边界；追求清晰、低耦合、易维护、易配置、易用和高性能，不为凑行数破坏职责。接口、日志与排障包遵循脱敏契约。
3. **前端验收。** 按 UI 规范实现中文反馈、浅／深主题、可感知的流畅动画和布局不溢出。实测 1440px、1024px、390px 三档视口与双主题，动画目标 60fps。动态文本一律 `textContent` 或严格转义，不直接拼未转义 HTML；无外部 CDN 和构建链。
4. **测试与内存。** 根据本机可用内存和 CPU 核数动态调整 worker 数；可安全并行才使用 `pytest -n` 等方式，保持峰值内存 **<90%**，必要时减并发或串行。当前规则下先跑现有测试，缺口用离线命令、临时脚本/Mock 或手工步骤逐项补足；新增测试或 CI 文件须经用户明确确认。保留全部验收项，记录实际命令、覆盖、输出和未通过／未运行事项。禁止空测试。需要下载工具时优先放项目忽略的 `tools/`，不提交本地工具。
5. **PR、推送与上机。** 按可审阅的小变更修复缺陷；大 PR 可按职责拆分，PR 列出范围、验证证据与建议合并顺序，不附内部审阅文本。**推送任何内容到 GitHub 前先交用户审阅确认。** 完成 M7 本地验收后先汇报，用户明确确认才按其本地真实交接文档部署主机 A 实测；确认范围内可代建独立 VoceChat Bot 并协助绑定，禁止更改本地私钥原文件权限，真实地址、账号、密钥和交接资料绝不入库。推送和部署各自确认，不互相授权。
6. **萌新友好。** 对界面、配置、错误和验收用通俗中文解释，英文插件名和配置键附中文含义；意图不清先复述请确认。验收明确说「改了什么、怎么验证、还有什么没验证」，不要把计划写成完成。

## 架构契约同步速查

下表用于分派与验收，不另立设计规则。设计变更先明确 `docs/arch/` 的权威契约，并在同一变更中同步 `docs/modules/`；若不一致，以架构契约为准，先修正任务书再实施。

| 口径 | 实施与验收 |
|---|---|
| M1 · SQLite 方案 A／16 + 1 表 | 用 Python 标准库 `sqlite3` + `asyncio.Lock` + `asyncio.to_thread`，不引入 `aiosqlite`，保留异步接口和显式事务。共 **16 张核心/扩展表 + 1 张 `schema_migrations` 迁移表**；读档按数据契约逐表、逐字段处理，迁移记录独立保留，不参与剧情回滚。 |
| M3 · 首发 11 份 JSON | 2 份大区、6 份角色、`player.json`、`arcs/prologue_arrival.json` 与 `world_packs/relations.json`。关系文件保存角色对玩家的初始关系与 NPC 有向互评；用实际加载入口验证跨文件引用。 |
| M5 → M7 · `chat.before_llm` | `mod_chat_bridge` 注册 `PromptInterceptor`；`main.py` 在 `on_llm_request` 命中启用绑定后先走拦截链写入 `system_prompt`（`takeover` 保留 `livingmemory` 等追加区块），再发布一次纯通知。事件不携带 Prompt 或记忆摘要，不由订阅者回填或重复注入；`mod_proactive` 清零该角色的未回复计数并刷新玩家活跃时间。 |
| M5 → M7 · 主动消息回写 | 按本次锁定绑定的 `bound_session_umo` 找到当前会话，缺少则先创建；序幕、主动文字与主动配图一律用 `add_message_pair` 写入 `user` 情境锚点和 `assistant` 角色文本，只回写实际送达内容，禁止 `append_message()` 和单写 `assistant`。 |
| M5 → M7 · 闲置水位线 | 默认按现实墙钟防抖 10 分钟，新玩家消息重置。`mod_chat_bridge` 在 `module_kv` 持久化每角色／会话水位，处理其后的完整问答并过滤主动写回锚点及对应回复。无有效玩家增量时不调用模型但推进水位，有有效新增时成功落盘后才推进；失败不推进，读档保留水位。 |
| M1 → M7 · 卸载 | 卡带用异步 `WorldModule.teardown()` 撤销 `setup()` 注册、订阅并释放自有资源；宿主 `terminate()` 先阻止新任务，取消心跳与挂起闲置任务并限时等待，按装配逆序等待 `teardown()`，再关闭自有 HTTP 会话、SQLite 与日志。验证启动失败后可清理、重复卸载幂等且无残留。 |
| `POST todo/save` | 以 API 契约为准：列表 `GET console/mod/chat_bridge/todos`；新增、完成、取消统一 `POST console/mod/chat_bridge/todo/save`（单数 `todo`），不使用复数列表路径写入。 |
| M6 并行起点 | 默认 M1 验收后与 M2 并行，不等 M2、M3、M4 或 M5 的真实后端；若按 API/UI 契约提前做 Mock，M1 契约和 `manifest()` 定稿后须对齐字段。相应接口就绪后再联验，M7 仍要求 M6 完整验收。 |

### M1 架构红线守护与 M7 回归

M1 计划将静态守护放在 `tests/test_architecture_guardrails.py`。用 Python AST 离线检查三项：业务卡带间零互 `import`（含相对、绝对导入）；生产代码零硬编码角色 ID／主机绝对路径；`EventNames` 与 `PAYLOAD_MODELS` 双向精确对齐，严格为数据契约的 12 项且每项对应指定载荷模型，无漏映射、孤立映射和重复事件。

最简 GitHub Actions CI 蓝图：`push`／`pull_request` 触发单一 Python job，检出代码、安装项目和测试依赖、执行 `python -m pytest -q tests/test_architecture_guardrails.py`，不启动 AstrBot，不访问在线服务或使用密钥。获准启用后设为必过检查；缺失或失败不得放行。本轮只规划，不新建测试代码或 workflow，也不启动远端 CI。

- **M1 → M2／M6：** 必需离线验收须全部通过，守护的三项断言逐项留证；获准实现后需本地守护和 CI 同时通过。未实现时记录离线核验结果，不标记 CI 已通过。
- **M7 → 部署确认：** 在 M1～M6 验收后对完整总装树重跑同一守护，覆盖已装配卡带与接线，获准启用的 CI 必须为绿；再验证本地端到端闭环，汇报证据并等待用户明确确认部署。

## GitHub 任务分派实操

1. **Milestone 对应主模块。** 建议按 `v2.0 / M1` 至 `v2.0 / M7` 命名，描述里填阶段、前置验收和主模块链接；不把同波次的不同主模块合成一个 Milestone。
2. **Issue 对应子模块。** 建议采用 `[M7.1] 插件薄壳与 Web API` 这样的标题，附子模块 README、前置 Issue、允许写入的文件和验收清单。共享文件明确写「阻塞于」及接手顺序。Issue 不带实际密钥、服务器信息或内部审阅稿。
3. **Labels 用于筛选。** 最小组合用 `module:m1`～`module:m7` 与 `phase:1`～`phase:4`；需要细筛再加 `submodule:<slug>`（如 `submodule:plugin-shell-and-api`）、`layer:<层>` 或 `backend`、`frontend`、`docs` 等主题标签。
4. **PR 按依赖合并。** PR 描述关联 Issue，列契约影响、验证与建议合并顺序。先 M1；M2 与 M6 可并行交付；M2 验收后放行 M3/M4/M5 的同波 PR；等 M1～M6 全部验收再合 M7.1 → M7.2（或一份按序实施的 PR）。各模块内部以任务书依赖为准，合并先后不需要等同于开工顺序。发布或推送前遵循上节的用户确认门禁。
