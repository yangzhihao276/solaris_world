# M7 · 薄壳总装与部署验收（阶段 4）

## 1. 模块元信息

| 项目 | 内容 |
|---|---|
| 模块 / 层级 / 阶段 | M7 · Layer 3 AstrBot 薄壳 · 阶段 4 |
| 前置验收 | M1～M6 全部验收：[微内核](../01-kernel-core/README.md)、[运行底座](../02-kernel-runtime/README.md)、[世界内容](../03-world-content/README.md)、[世界导演](../04-world-director/README.md)、[交互与视觉](../05-interaction-and-media/README.md)、[前端控制台](../06-world-console-ui/README.md) |
| GitHub | 建议 Milestone `v2.0 / M7`；标签 `module:m7`、`phase:4` |
| 导航 | [模块任务树总索引](../README.md) |

## 2. 模块定位与架构红线

把已验收的微内核、六张首发卡带、世界内容包和前端控制台接入 AstrBot v4。薄壳负责装配和接线，不重写业务逻辑、不改上游契约。先在本地跑通全链路，汇报并等待用户明确确认，再部署到主机 A 实机测试。

## 3. 子模块树与分派策略

1. [M7.1 插件薄壳与 Web API](./01-plugin-shell-and-api/README.md)：完成元数据、启动项、相对路径推导、微内核和卡带装配、首包导入及 `ConsoleService` / `RouteSpec` 自动挂载。
2. [M7.2 宿主钩子、集成验收与部署](./02-host-hooks-and-deploy/README.md)：接入心跳、会话列表、对话钩子、上下文写回与生图回调；汇合验证后按审批门禁推进主机 A 实测。

**`01 → 02` 串行。** 二者共同修改 `main.py`；可拆成按顺序交付的两个 PR，或在同一 PR 内按序实施，禁止并发修改同一文件。发现上游问题时把证据和受影响的契约报给主线程，由对应模块修复并复验。

## 4. 必读参考材料与路径清单

- [AGENTS.md](../../../AGENTS.md) 优先；统一执行 [模块任务树协作准则](../README.md#全局公共协作准则)。由主线程统筹和验收，查文件、实施和验证交由 Claude CLI。
- 读 [总架构](../../arch/01_ARCHITECTURE.md)第六节、[数据契约](../../arch/02_DATA_CONTRACT.md)、[API 契约](../../arch/03_API_CONTRACT.md)第一节、[会话调度手册](../../arch/05_SESSION_PLAYBOOK.md)与 [脱敏交接模板](../../SERVER_HANDOFF.example.md)。核对上游已交付的源码、内容包和控制台；真实交接文档仅在确认部署后从用户本地读取。

| 交付物 | 从本页出发 | 仓库根路径 | 归属 |
|---|---|---|---|
| 插件名片 | `../../../metadata.yaml` | `metadata.yaml` | 01 |
| 四项中文启动配置 | `../../../_conf_schema.json` | `_conf_schema.json` | 01 |
| AstrBot 薄壳 | `../../../main.py` | `main.py` | 01 建立装配及 HTTP 接线，02 追加宿主钩子 |
| 脱敏三步接入指南 | [根 README](../../../README.md) | `README.md` | 01 |
| 集成验收覆盖标识 | `../../../tests/test_m7_integration.py` | `tests/test_m7_integration.py` | 02；不是默认新增测试文件的授权 |

## 5. 主线程统筹编排提示词

```text
先核对 M1～M6 的验收结果，再按 AGENTS.md 通过 T3 Code 向 Claude CLI 依次派发 M7.1、M7.2。用各子任务的路径表限定读写范围，共用 main.py 不并行写。保留跨平台路径、薄壳职责、详细中文代码注释和全链路脱敏；测试峰值内存须低于 90%。收集变更、验证命令、结果和未验项，最终只读复核，汇报后等待用户确认。未获许可不要部署、代建 Bot 或推送 GitHub。
```

## 6. 汇总验收标准与建议 PR 合并顺序

- [ ] 四项中文配置、插件视图对象列表、脱敏三步接入正确；从不同工作目录启动时数据目录和只读缓存推导一致。
- [ ] 首次导入成功，六张卡带全部启用时无路由遗漏；接口返回真实 HTTP 200 / 400 / 403 / 404 / 409，不把错误包为 200。
- [ ] 心跳、对话注入、`chat.before_llm` 清零、闲置多轮反哺、`assistant` 写回和 NAI 降级均闭环；完整覆盖见 [M7.2](./02-host-hooks-and-deploy/README.md)。
- [ ] M1～M7 全量单元与端到端集成验收以 100% 通过为目标，按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证；是否将 `tests/test_m7_integration.py` 入库由用户明确确认。未运行或失败的项目据实报出，不得算作通过。
- [ ] 用大白话汇报修改范围、测试结果和待确认事项；用户确认后才能按真实交接部署。部署确认不等于 GitHub 推送许可。

**建议 PR 合并顺序：** M1～M6 全部验收 → M7.1 → M7.2；同 PR 时按该顺序实施与联验。
