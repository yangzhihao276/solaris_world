# 《索拉里斯世界引擎》v2.0 模块开发总调度与验收入口

> - 架构版本：`v2.0（微内核 + 事件总线 + 可插拔卡带架构）`。
> - 优先级：**如与 [AGENTS.md](../../AGENTS.md) 冲突，一律以仓库协作分工规范为准。**
> - 基准路径：[当前仓库根目录](../../README.md)。任务路径表同时给出相对文档和相对仓库根目录的路径；不写机器绝对路径。
> - 质量原则：清晰、优雅、简洁、低耦合、易维护、易配置、易用、尽量少 Bug、高性能。不设死板行数限制，按职责拆分，关键代码用详细中文注释说明边界与理由。

**`docs/arch/` 是唯一权威设计事实源，`docs/modules/` 是与之始终同步的实施任务树。** 技术规范见 [总架构](./01_ARCHITECTURE.md)、[数据契约](./02_DATA_CONTRACT.md)、[API 契约](./03_API_CONTRACT.md)、[UI 规范](./04_UI_SPEC.md)。设计变更先明确权威契约，再在同一变更中同步模块任务和验收；发现不一致时以架构契约为准，同步后再实施。协作授权仍以 [AGENTS.md](../../AGENTS.md) 为准；服务器拓扑与核验项见 [脱敏交接模板](../SERVER_HANDOFF.example.md)。

## 一、开发先后顺序与全局协作准则

### 1. 四阶段依赖图

```text
阶段 1  M1 微内核地基（必需的离线验收 100% 通过才放行）
        ├── 阶段 2  M2 运行底座 ── 验收通过 ──┬── 阶段 3  M3 世界内容 ──┐
        │                                    ├─────────  M4 世界导演 ──┤
        │                                    └─────────  M5 互动媒体 ──┤
        └── 阶段 2  M6 前端控制台 ────────────────────────────────────┤
                                                                      ↓
                                                     阶段 4  M7（M1～M6 全部验收后）
                                                             本地总装与端到端验收
                                                                      ↓
                                                     汇报 → 用户明确确认 → 主机 A 实测
```

M6 默认在 M1 验收后与 M2 并行，不等真实后端；若按 API/UI 契约提前做 Mock，M1 契约与 `manifest()` 定稿后须对齐字段。M3/M4/M5 等 M1 与 M2，不等 M6；三者可以并行，不得横向 `import`。M4 的两项共改 `modules/mod_director.py`，M7 的两项共改 `main.py`；两组均按 `01 → 02` 串行交接，或在同一 PR 内按序实施，禁止并发修改同一文件。

### 2. 调度与验收红线速查

[全局公共协作准则](../modules/README.md#全局公共协作准则)集中维护执行细则。调度者逐项检查：

- **协作与架构：** T3 Code 主线程只做规划、统筹和最终只读验收；查文件、实现、配置、验证委派 Claude CLI。非 T3 Code 多代理环境按 [AGENTS.md](../../AGENTS.md) 第 3 节回退。坚持单向依赖、角色由数据驱动、路径跨平台，不写死主机路径。
- **前端：** 派发 M6 时附对应参考图，实施者在设计与编码前必看：[界面参考](../images/界面参考.webp)；地图氛围：[今州](../images/今州.webp)、[黑海岸](../images/黑海岸.webp)（首发），[黎那汐塔](../images/黎那汐塔.webp)、[拉海洛](../images/拉海洛地图.webp)（仅扩展参考）。响应式布局、中文友好反馈，动画目标 60fps；实测 1440px／1024px／390px 三档视口和浅深主题，动态内容安全渲染。
- **测试：** 根据内存和 CPU 动态调整 worker 数，保持峰值内存 **<90%**；当前先跑已有测试，用离线命令/脚本逐项补足验收证据，不省略必测场景。新增测试或 CI 文件须经用户明确确认。本地工具优先放项目忽略的 `tools/`。
- **PR、推送、部署：** 大 PR 可拆小，建议合并顺序附在末尾，不附内部审阅文本。先给用户审阅确认，才能推送 GitHub。部署须先汇报本地验收，待用户明确确认；确认范围内可代建独立 VoceChat Bot，私钥原文件权限不得修改，真实交接及凭据不得入库。

> **萌新把关小抄**
>
> - 动手前：`先用大白话复述一遍你理解的意思，等我确认没歪再开始做。`
> - 收尾时：`请把现有单元测试跑一遍，用大白话告诉我改了哪些文件、怎样验证、还有什么没验证。`
> - 英文插件名与配置键都附中文解释；没跑过的验收不要写成已通过。

## 二、模块化实施任务树总览（已拆分为独立模块文档）

先打开 [模块任务树总索引](../modules/README.md) 检查前置和分派顺序，再由实施者按对应子任务读取契约、遵守文件边界并逐项验收。下表用于跳转，不再复制各任务的交付细则。源码路径为规划落点，不是链接。

| 主模块 | 波次 / 子任务数 | 核心产出（相对本页 → 仓库根） | 子任务实施入口 |
|---|---|---|---|
| [M1 微内核地基](../modules/01-kernel-core/README.md) | 1 / 6 | `../../kernel/` → `kernel/`；`../../modules/base.py` → `modules/base.py`；`../../pyproject.toml`、`../../requirements.txt` → `pyproject.toml`、`requirements.txt` | [模型与契约](../modules/01-kernel-core/01-models-and-contracts/README.md) · [事件总线与注册表](../modules/01-kernel-core/02-event-bus-and-registry/README.md) · [脱敏日志](../modules/01-kernel-core/03-logger/README.md) · [本地素材](../modules/01-kernel-core/04-assets/README.md) · [控制台服务](../modules/01-kernel-core/05-console-service/README.md) · [数据库与快照](../modules/01-kernel-core/06-database-and-snapshots/README.md) |
| [M2 运行底座](../modules/02-kernel-runtime/README.md) | 2 / 3 | `../../kernel/clock.py`、`../../kernel/llm_router.py`、`../../kernel/channels/` → `kernel/clock.py`、`kernel/llm_router.py`、`kernel/channels/` | [双时钟与天气](../modules/02-kernel-runtime/01-clock-and-weather/README.md) · [模型路由](../modules/02-kernel-runtime/02-llm-router/README.md) · [通道适配器](../modules/02-kernel-runtime/03-channel-adapters/README.md) |
| [M3 世界内容](../modules/03-world-content/README.md) | 3 / 3 | `../../modules/mod_world_packs.py`、`../../modules/mod_content_compiler.py`、`../../world_packs/` → `modules/mod_world_packs.py`、`modules/mod_content_compiler.py`、`world_packs/` | [世界内容包卡带](../modules/03-world-content/01-world-packs-module/README.md) · [内容编译器](../modules/03-world-content/02-content-compiler/README.md) · [首发数据包](../modules/03-world-content/03-starter-packs-data/README.md) |
| [M4 世界导演](../modules/04-world-director/README.md) | 3 / 2 | `../../modules/mod_director.py` → `modules/mod_director.py` | [推演流水线](../modules/04-world-director/01-simulation-pipeline/README.md) · [生命周期与路由](../modules/04-world-director/02-lifecycle-and-routes/README.md) |
| [M5 交互与媒体](../modules/05-interaction-and-media/README.md) | 3 / 3 | `../../modules/mod_chat_bridge.py`、`../../modules/mod_proactive.py`、`../../modules/mod_visual_nai.py` → `modules/mod_chat_bridge.py`、`modules/mod_proactive.py`、`modules/mod_visual_nai.py` | [对话桥接](../modules/05-interaction-and-media/01-chat-bridge/README.md) · [主动联系](../modules/05-interaction-and-media/02-proactive-messenger/README.md) · [NAI 视觉](../modules/05-interaction-and-media/03-visual-nai/README.md) |
| [M6 前端控制台](../modules/06-world-console-ui/README.md) | 2 / 6 | `../../views/world_console/` → `views/world_console/` | [主题与外壳](../modules/06-world-console-ui/01-theme-and-shell/README.md) · [地图](../modules/06-world-console-ui/02-map-view/README.md) · [编年史](../modules/06-world-console-ui/03-panel-chronicle/README.md) · [角色档案](../modules/06-world-console-ui/04-panel-characters/README.md) · [编译器](../modules/06-world-console-ui/05-panel-compiler/README.md) · [设置与调试](../modules/06-world-console-ui/06-panel-settings-and-debug/README.md) |
| [M7 总装与部署](../modules/07-assembly-and-deploy/README.md) | 4 / 2 | `../../metadata.yaml`、`../../_conf_schema.json`、`../../main.py` → `metadata.yaml`、`_conf_schema.json`、`main.py`；[根 README 接入指南](../../README.md) | [插件薄壳与 Web API](../modules/07-assembly-and-deploy/01-plugin-shell-and-api/README.md) · [宿主钩子与部署](../modules/07-assembly-and-deploy/02-host-hooks-and-deploy/README.md) |

### 实施与联调必查口径

- **M1 / 数据库：** 采用方案 A，使用 Python 标准库 `sqlite3`，以 `asyncio.Lock` 串行化访问，通过 `asyncio.to_thread` 执行阻塞 I/O，不引入 `aiosqlite`；按数据契约验收显式事务及精准读档，覆盖 16 张核心／扩展表 + 1 张迁移表（`schema_migrations` 只保留、不回滚）。
- **M3 / 首发导入：** 共 11 份 JSON：2 份大区、6 份角色、玩家身份、序幕与初始暗线，以及 `world_packs/relations.json`（角色对玩家的初始关系与 NPC 有向互评）。逐文件校验并经实际加载入口验证交叉引用。
- **M5 → M7 / Prompt：** `mod_chat_bridge` 向 `Registry` 注册 `PromptInterceptor`；薄壳命中启用绑定后，先执行拦截链并写回 `system_prompt`，再发一次纯通知 `chat.before_llm`。事件不携带 Prompt 或记忆摘要，订阅者不回填、不重复注入；`mod_proactive` 据此清零该角色的连续未回复计数并刷新玩家活跃时间。
- **M5 → M7 / 主动回写：** 从本次锁定绑定的 `bound_session_umo` 取当前会话 ID，无会话则先创建。序幕、主动文字及主动配图一律通过 `add_message_pair` 回写 `user` 情境锚点与 `assistant` 角色文本，只回写实际送达内容；不走 `append_message()` 或单写 `assistant`。
- **M5 → M7 / 闲置反哺：** 按绑定会话和现实墙钟防抖，新玩家消息重置计时，默认 10 分钟。到点复核绑定；`mod_chat_bridge` 在 `module_kv` 持久化每角色／会话的闲置水位，仅提取其后的完整问答，过滤主动情境锚点及其回复。无有效玩家增量则推进水位但不调用模型，有效新增须成功提取并落盘后才推进；失败不推进，读档不回滚水位。
- **M1 → M7 / 卸载：** M1 基类定义异步 `WorldModule.teardown()`，各卡带对称撤销 `setup()` 注册、订阅并释放自有资源。M7 的宿主 `terminate()` 先阻止新任务，取消心跳与挂起闲置任务并限时等待，按装配逆序等待卡带 `teardown()`，再关闭自有 HTTP 会话、SQLite 与日志；验证半启动失败也能清理、重复卸载幂等且无残留。

## 三、阶段验收门禁

### 1. 架构红线守护（M1 蓝图，M7 回归）

获准实现时，M1 将机械守护集中在 `tests/test_architecture_guardrails.py`。用 Python AST 做离线静态校验，不启动 AstrBot、外部模型或数据库：

1. 检查业务卡带的绝对和相对 `import`，禁止互相导入；只依赖内核与公开注入接口。
2. 检查生产代码中的字面量，禁止硬编码首发角色 ID 或主机绝对路径；角色从数据和运行时参数读取，路径从插件位置或配置推导。
3. 按数据契约校验 `EventNames` 与 `PAYLOAD_MODELS` 的键集严格相等且都恰为 12 项，双向排除漏映射、孤立映射和重复事件，并核对每个名称映射到契约指定的载荷模型。

最简 GitHub Actions CI 计划：在 `push` 和 `pull_request` 触发一个 Python job，检出代码、装项目与测试依赖、运行 `python -m pytest -q tests/test_architecture_guardrails.py`；无需密钥或外部服务。启用后将该 job 设为必过检查，缺失或失败不得放行。本次仅记录蓝图，不新增测试代码或 workflow 文件，也不启用远端门禁。

- **M1 放行 M2／M6：** 必需离线验收全通过，核对守护的三类断言及 12 事件双向对齐；获准落地后须记录本地命令结果和 CI 绿灯。未落地时仍须逐项留存离线核验记录，不得将其写成 CI 已通过。
- **M7 总装放行：** M1～M6 验收通过后，在完整整装树重跑同一守护，覆盖全部首发业务卡带和实际接线；获准启用的 CI 必须为绿。再核对本地端到端闭环（Prompt 注入、纯通知、增量反哺、成对回写、首发导入和卸载）并汇报，部署仍须用户明确确认。
