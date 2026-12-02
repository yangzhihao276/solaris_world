# M4.1 · 世界导演推演核心管线

## 1. 元信息

| 项目 | 约定 |
|---|---|
| 归属 | [M4 世界导演引擎](../README.md) · Layer 2 · 阶段 3 |
| 前置 | M1、M2 已验收；与外部同层卡带不互相依赖 |
| 导航 | [模块任务总索引](../../README.md) |

> **与 [M4.2 生命周期与路由](../02-lifecycle-and-routes/README.md) 共用 `modules/mod_director.py`：必须按 `01 → 02` 串行实施，或在同一个 PR / 同一实施批次中合并交付；严禁并发修改同一文件。**

## 2. 引用材料与路径清单

先读[协作分工规范](../../../../AGENTS.md)、[总架构](../../../arch/01_ARCHITECTURE.md)、[数据契约的记忆、场景和原子写入](../../../arch/02_DATA_CONTRACT.md)、[接口契约](../../../arch/03_API_CONTRACT.md)和[会话手册的全局调度与验收准则](../../../arch/05_SESSION_PLAYBOOK.md)。前置任务参见 [M1 模型与契约](../../01-kernel-core/01-models-and-contracts/README.md)、[事件总线与注册表](../../01-kernel-core/02-event-bus-and-registry/README.md)、[结构化日志](../../01-kernel-core/03-logger/README.md)、[数据库与快照](../../01-kernel-core/06-database-and-snapshots/README.md)、[M2 双时钟](../../02-kernel-runtime/01-clock-and-weather/README.md)和[模型路由](../../02-kernel-runtime/02-llm-router/README.md)。

| 用途 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 前置：模型与载荷 | `../../../../kernel/models.py`、`../../../../kernel/contracts.py` | `kernel/models.py`、`kernel/contracts.py` |
| 前置：数据库、总线、日志 | `../../../../kernel/database.py`、`../../../../kernel/event_bus.py`、`../../../../kernel/logger.py` | `kernel/database.py`、`kernel/event_bus.py`、`kernel/logger.py` |
| 前置：时钟、模型路由、卡带基类 | `../../../../kernel/clock.py`、`../../../../kernel/llm_router.py`、`../../../../modules/base.py` | `kernel/clock.py`、`kernel/llm_router.py`、`modules/base.py` |
| 产出：同 M4.2 共用导演源码 | `../../../../modules/mod_director.py` | `modules/mod_director.py` |
| 规划验证文件（获准才入库） | `../../../../tests/test_m4_director.py` | `tests/test_m4_director.py` |

## 3. 实施提示词

```text
你是 Claude CLI 实施代理，负责索拉里斯世界引擎 v2.0 的 M4.1。确认 M1、M2 已验收，先读 AGENTS.md、docs/arch/ 下的 01_ARCHITECTURE.md、02_DATA_CONTRACT.md、03_API_CONTRACT.md、05_SESSION_PLAYBOOK.md、本任务 README、前置内核与 modules/base.py。仅写 modules/mod_director.py 的推演核心；与 M4.2 按 01→02 串行，或同一 PR/同一批次合并实施，禁止并发写入。实现全局近 8 条 L1、近 7 天纯公开 L2、永久里程碑 L3，控制在 4k~8k 上下文。Step1 按 70/20/10 默认权重定场，读最近 5 次地点/主题指纹，校验同大区可达、跨区 beacon 显式 planned_moves、remote 不移动。Step2 生成 4~6 轮微型剧场，隔离每位角色知情视角，守住 5 档关系红线、跨世界认知盲区、角色独立立场和玩家主权。Step3 只通过数据库 commit_event_with_moves 和 apply_relation_delta(..., source_module="mod_director") 原子落盘，角色关系按角色→PLAYER_ID；数据库独占移动和关系广播。按契约发布定场、演绎、提交事件，将已结算事件和候选信息交生命周期层决定主动建议；贯穿 run_tick 传入的 trace_id。详细中文注释；不导入同层卡带、不写具体角色 ID 分支。用离线 Mock 和 SQLite 验证，动态控内存 <90%，回报测试实证与给 M4.2 的交接入口。共享测试文件是否入库由用户确认；未经确认不推送、不部署。
```

## 4. 详细功能规格与防踩坑红线

1. **三级记忆（4k～8k 上下文）。** 导演视角的 L1 取全局最近 8 条事件（不是私聊的近 6 条）；L2 只取近 7 天的公开日结，**禁止混入任何角色私密日记**；L3 取永久里程碑，按相关性和预算拼装。导演定场可使用全局信息，但不得原样灌给台词生成：角色只知亲历、允许公开及已获得的信息，L3 对角色也要按亲历或公开过滤。
2. **Step 1 · 定场。** 常规事件按 70% 日常 / 20% 社交波澜 / 10% 危机选择；序幕和空投走各自入口。注入最近 5 次事件的地点与主题组合防重复指纹。涉及暗线时读取 `StoryArc` 的活跃状态、当前节拍和后续伏笔，不把导演掌握的伏笔泄给不知情的角色。校验 `in_person` 参与者能从当前位置同大区可达；跨区须经过地图 `beacon` 链路并显式写入 `planned_moves`。终端远程联系须标 `scene_mode="remote"`、不提交移动。过滤 `dormant`，未校验的场景不能进入后续步骤。
3. **Step 2 · 微型剧场。** 通过模型路由生成可回放的 4～6 轮，按 `mini_scene` 契约保留发言者、动作和台词。遵守 `stranger` / `acquaintance` / `trusted` / `close` / `bonded` 五档关系边界及跨世界认知盲区，角色各自只见可见信息，有权拒绝、协商、有限配合或真诚配合。后台不能生成玩家台词、移动或代理承诺。
4. **Step 3 · 结算。** 只调用 `commit_event_with_moves(...)` 与 `apply_relation_delta(..., source_module="mod_director")` 写事件与关系。前者在同一事务重建参与者索引（覆盖同 ID 时先删旧索引），同步角色位置列和 `data_json`；`remote` 非空移动由原子接口硬拒绝，不产生部分写入。后者只写 `source_id=角色, target_id=PLAYER_ID`，由内核单点执行每次变化 `[-12,+12]`、最终 `[0,100]`、单次最多变动一档。不得直接 `UPDATE`、在模型路由限幅或重发 `character.moved` 和 `relation.changed`。
5. **强类型事件与交接。** `world.tick.before` 由生命周期入口触发，随后管线依次发 `world.scene.framed`、`world.scene.played`、落盘后 `world.event.committed`。使用 `EventNames` 与数据契约载荷，校验必填、传递同一 `trace_id`；结算后将事件供 M4.2 筛选主动建议，不导入 `mod_proactive`、`mod_visual_nai` 或其他同层卡带。

## 5. DoD 验收清单

- [ ] Mock 连续推进 3 次：有最近 5 次避重指纹，L1 全局近 8 条、L2 近 7 天纯公开、L3 永久里程碑；同区可达、不可达拒绝、跨区 `beacon` 计划、`remote` 零移动均有实证。
- [ ] 回放 4～6 轮、五档边界和认知/视角隔离用例中无替玩家发言、移动或承诺，休眠角色不参与。
- [ ] SQLite 验证事件、`event_participants`、位置列及 `data_json` 原子同步；同 ID 覆盖无旧参与者残留；远程非法移动无半写入；`角色 → player`、限幅、每次最多一档及单点广播正确。
- [ ] 联验 [M4 汇总 DoD](../README.md)：由 M4.2 负责整条序幕起点、主动必填字段和配图/绑定筛选、演练、调试门禁、空投、高倍速跨日三产物与并发拒绝重入；本任务验证管线与这些入口可交接。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m4_director.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Issue 标题 `M4.1 三级记忆与三步推演`，使用 M4 Milestone/Labels。先合 M1、M2，再合本任务，M4.2 基于本任务交接继续；也可同一个 PR / 同一批次完成。PR 列出共享文件责任、事件顺序、原子写入实证和建议合并顺序，不含内部审阅文本；推送须先经用户审阅确认。
