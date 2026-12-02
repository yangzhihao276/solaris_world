# 《索拉里斯世界引擎》v2.0 模块开发总调度与验收入口

> - 架构版本：`v2.0（微内核 + 事件总线 + 可插拔卡带架构）`。
> - 优先级：**如与 [AGENTS.md](../../AGENTS.md) 冲突，一律以仓库协作分工规范为准。**
> - 基准路径：[当前仓库根目录](../../README.md)。任务路径表同时给出相对文档和相对仓库根目录的路径；不写机器绝对路径。
> - 质量原则：清晰、优雅、简洁、低耦合、易维护、易配置、易用、尽量少 Bug、高性能。不设死板行数限制，按职责拆分，关键代码用详细中文注释说明边界与理由。

技术规范见 [总架构](./01_ARCHITECTURE.md)、[数据契约](./02_DATA_CONTRACT.md)、[API 契约](./03_API_CONTRACT.md)、[UI 规范](./04_UI_SPEC.md)；服务器拓扑与核验项见 [脱敏交接模板](../SERVER_HANDOFF.example.md)。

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

- **协作与架构：** 主线程只做规划、统筹和最终只读验收；查文件、实现、配置、验证委派 Claude CLI。坚持单向依赖、角色由数据驱动、路径跨平台，不写死主机路径。
- **前端：** 派发 M6 时附对应参考图，实施者在设计与编码前必看：[界面参考](../images/界面参考.png)；地图氛围：[今州](../images/今州.jpg)、[黑海岸](../images/黑海岸.jpg)（首发），[黎那汐塔](../images/黎那汐塔.jpg)、[拉海洛](../images/拉海洛地图.webp)（仅扩展参考）。响应式布局、中文友好反馈，动画目标 60fps；实测 1440px／1024px／390px 三档视口和浅深主题，动态内容安全渲染。
- **测试：** 根据内存和 CPU 动态调整 worker 数，保持峰值内存 **<90%**；当前先跑已有测试，用离线命令/脚本逐项补足验收证据，不省略必测场景。是否将 `tests/test_m*.py` 入库由用户明确确认。本地工具优先放项目忽略的 `tools/`。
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
