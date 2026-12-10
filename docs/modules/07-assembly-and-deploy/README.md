# M7 · 薄壳总装与部署验收（阶段 4）

## 1. 模块元信息

| 项目 | 内容 |
|---|---|
| 模块 / 层级 / 阶段 | M7 · Layer 3 AstrBot 薄壳 · 阶段 4 |
| 前置验收 | M1～M6 全部验收：[微内核](../01-kernel-core/README.md)、[运行底座](../02-kernel-runtime/README.md)、[世界内容](../03-world-content/README.md)、[世界导演](../04-world-director/README.md)、[交互与视觉](../05-interaction-and-media/README.md)、[前端控制台](../06-world-console-ui/README.md) |
| GitHub | 建议 Milestone `v2.0 / M7`；标签 `module:m7`、`phase:4` |
| 导航 | [模块任务树总索引](../README.md) |

## 2. 模块定位与架构红线

把已验收的微内核、六张首发卡带、世界内容包和前端控制台接入 AstrBot v4。薄壳经 Registry 装配和接线，`main.py` 零业务卡带直接 `import`，不重写业务或改上游契约。所有路由有统一 `500 INTERNAL_ERROR` 脱敏兜底。M7.1 定义 `terminate()` 逆序清理，M7.2 接入实际心跳和闲置任务并验收热重载。先在本地跑通全链路，汇报并等待用户明确确认，再部署到主机 A 实机测试。

## 3. 子模块树与分派策略

1. [M7.1 插件薄壳与 Web API](./01-plugin-shell-and-api/README.md)：完成元数据、启动项、相对路径推导、微内核和卡带装配、版本地图装配、首包导入、`ConsoleService` / `RouteSpec` 自动挂载、HTTP 脱敏兜底及优雅卸载。
2. [M7.2 宿主钩子、集成验收与部署](./02-host-hooks-and-deploy/README.md)：接入心跳、会话列表、Registry Prompt 拦截链与六字段纯通知、闲置防重复消费、`add_message_pair` 成对回写及生图回调；汇合验证后按审批门禁推进主机 A 实测。

**`01 → 02` 串行。** 二者共同修改 `main.py`；可拆成按顺序交付的两个 PR，或在同一 PR 内按序实施，禁止并发修改同一文件。发现上游问题时把证据和受影响的契约报给主线程，由对应模块修复并复验。

## 4. 必读参考材料与路径清单

- [AGENTS.md](../../../AGENTS.md) 优先；统一执行 [模块任务树协作准则](../README.md#全局公共协作准则)。由主线程统筹和验收，查文件、实施和验证交由 Claude CLI。
- 读 [总架构](../../arch/01_ARCHITECTURE.md)第六节、[数据契约](../../arch/02_DATA_CONTRACT.md)、[API 契约](../../arch/03_API_CONTRACT.md)第一节、[会话调度手册](../../arch/05_SESSION_PLAYBOOK.md)与 [脱敏交接模板](../../SERVER_HANDOFF.example.md)。核对上游已交付的源码、内容包和控制台；真实交接文档仅在确认部署后从用户本地读取。

| 交付物 | 从本页出发 | 仓库根路径 | 归属 |
|---|---|---|---|
| 插件名片 | `../../../metadata.yaml` | `metadata.yaml` | 01 |
| 六项中文启动配置 | `../../../_conf_schema.json` | `_conf_schema.json` | 01 |
| AstrBot 薄壳 | `../../../main.py` | `main.py` | 01 建立装配及 HTTP 接线，02 追加宿主钩子 |
| 脱敏三步接入指南 | [根 README](../../../README.md) | `README.md` | 01 |
| 集成验收覆盖标识 | `../../../tests/test_m7_integration.py` | `tests/test_m7_integration.py` | 02；不是默认新增测试文件的授权 |

## 5. 主线程统筹编排提示词

```text
先核对 M1～M6 的验收结果，再按 AGENTS.md 通过 T3 Code 向 Claude CLI 依次派发 M7.1、M7.2。用各子任务的路径表限定读写范围，共用 main.py 不并行写。保留跨平台路径、薄壳职责、详细中文代码注释和全链路脱敏；测试峰值内存须低于 90%。收集变更、验证命令、结果和未验项，最终只读复核，汇报后等待用户确认。未获许可不要部署、代建 Bot 或推送 GitHub。
```

## 6. 汇总验收标准与建议 PR 合并顺序

- [ ] 六项中文配置、插件视图对象列表、脱敏三步接入正确；从不同工作目录启动时数据目录和只读缓存推导一致。
- [ ] 首次导入成功，六张卡带全部启用时无路由遗漏；接口返回真实 HTTP 200 / 400 / 403 / 404 / 409 / 500；未捕获异常返回固定中文 `INTERNAL_ERROR`，详情只入脱敏结构化日志。
- [ ] 心跳及巡航、Registry 拦截链与异常隔离、六字段纯通知和未回复清零、闲置增量防重、序幕和实际送达图文的 `add_message_pair` 成对回写、NAI 降级均闭环；完整覆盖见 [M7.2](./02-host-hooks-and-deploy/README.md)。
- [ ] 停机顺序为置标志 → 取消心跳与挂起闲置任务并限时等待 → 逆序 `await mod.teardown()` → 关闭所有通道及自有外部 `aiohttp.ClientSession` → 关闭 SQLite 并刷新/关闭日志句柄；本地验证半启动失败、重复卸载、单项清理失败后续仍执行，获确认后在主机 A 验证热重载/停用无泄漏。
- [ ] 全量装配树重跑 [M1 AST 架构红线守护](../README.md#m1-架构红线守护与-m7-回归)，核对三项断言与 12 事件载荷映射，另验薄壳零业务卡带直接导入；获准启用的 CI 必须为绿，未启用不声称 CI 通过。
- [ ] M1～M7 全量单元与端到端集成验收以 100% 通过为目标，按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证；是否将 `tests/test_m7_integration.py` 入库由用户明确确认。未运行或失败的项目据实报出，不得算作通过。
- [ ] 用大白话汇报修改范围、测试结果和待确认事项；用户确认后才能按真实交接部署；实查 Bridge 非 2xx reject、长期记忆钩子与 `takeover` 顺序，以及停机资源回收。部署确认不等于 GitHub 推送许可。

**建议 PR 合并顺序：** M1～M6 全部验收 → M7.1 → M7.2；同 PR 时按该顺序实施与联验。
