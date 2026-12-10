# M4 · 世界导演引擎

## 1. 元信息

| 项目 | 约定 |
|---|---|
| 模块 / 层级 / 阶段 | M4 · Layer 2 可插拔卡带层 · 阶段 3 |
| 启动门槛 | [M1 微内核地基](../01-kernel-core/README.md)和 [M2 运行底座](../02-kernel-runtime/README.md)均验收通过 |
| 并行关系 | M4、[M3 世界内容](../03-world-content/README.md)、[M5 互动与媒体](../05-interaction-and-media/README.md)同层，可并行实施，彼此不 `import`；M4.1 与 M4.2 共用源码，不得并行写入 |
| 建议 GitHub Milestone / Labels | `v2.0 · 阶段 3：业务卡带` / `module:m4`、`layer:2`、`phase:3` |
| 导航 | [模块任务总索引](../README.md) |

## 2. 模块定位与红线

M4 是世界导演卡带，负责三级记忆、定场、微型剧场、结算、暗线推进、序幕和世界跨日。它只提出主动联系建议，不直接发消息或画图。

- **定场与演绎。** Step 1 读取角色当前 `short_term_goal`、`aftermath_hook`，感知 `world_time_iso` 基准下未来 24 世界小时内临期和已逾期的 `pending` `PlayerTodo`；只有 `due_hint` 不推断逾期。Step 2 为每位出场角色显式传入 `character_knowledge_scope`，由 `world_knowledge` 与该角色可见 L1/L2/L3 派生，区分已知事实与跨界盲区。角色有独立立场，不替玩家说话、移动或承诺；私密日记不进公开日结。
- **结算与通知。** Step 3 调用 [M1.6](../01-kernel-core/06-database-and-snapshots/README.md) 的 `commit_event_with_moves(...)` 单事务写事件、参与索引、位置、角色动态态（含 `short_term_goal`、`aftermath_hook`）及关系；失败整体回滚。`planned_moves` 是校验后的计划及预览信息，`moves` 是复核后实际提交的移动；远程两者皆空。数据库单点落盘、限幅和广播，导演不写裸 SQL、不重发数据库事件；`world.tick.before` 只通知、不接收状态补丁。
- **调度与预览。** 推演与读档、闲置反哺共享调度 `asyncio.Lock`；`llm_router` 单步默认 `60s`，`mod_director` 单轮默认 `180s`，异常或超时在 `finally` 释放锁。联动 M2.1 推导低功耗心跳间隔；`dry_run` 走完整三步但仅返回内存预览与 Trace，不写库、不计数、不改序幕状态、不写跨日三产物、不发正式事件或外发推送。卸载时取消心跳并释放本卡带资源。
- **架构与脱敏。** 只用内核注入服务、`EventBus`、`Registry` 和强类型契约，不横向导入或按角色 ID 写分支。关键路径写详细中文注释；统一 `trace_id` 串联并脱敏，非调试响应省略底层 `trace`，路径不写死主机目录。

## 3. 子模块树与分派策略

> **M4.1 和 M4.2 是 `modules/mod_director.py` 的两个切面。必须按 `01 → 02` 串行实施，或在同一个 PR / 同一实施批次中合并交付；严禁并发修改同一文件。** 共用验证文件若获准入库，也由同一实施者维护或串行交接。

| 子模块 | 负责范围 | 分派策略 |
|---|---|---|
| [M4.1 推演核心管线](./01-simulation-pipeline/README.md) | 三级记忆、3 步推演、隐私与玩家主权、原子结算 | 先定内核接口与管线边界、先验收核心流程；交接调用入口、事件顺序及 Mock 场景 |
| [M4.2 生命周期、跨日与路由](./02-lifecycle-and-routes/README.md) | 心跳锁、序幕、空投、主动建议、双时钟跨日、HTTP 声明 | 在 M4.1 交接后接入；也可由一名代理在同一批次完成两部分 |

| 用途 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 共用源码 | `../../../modules/mod_director.py` | `modules/mod_director.py` |
| 规划验证文件（获准才入库） | `../../../tests/test_m4_director.py` | `tests/test_m4_director.py` |

## 4. 必读参考材料

| 文档 | 重点 |
|---|---|
| [协作分工规范](../../../AGENTS.md) | 主线程统筹验收，Claude CLI 查文件、实施、执行；本规范优先 |
| [总架构](../../arch/01_ARCHITECTURE.md) | 标准事件、记忆分层、双时钟、可达性与玩家主权 |
| [数据契约](../../arch/02_DATA_CONTRACT.md) | `WorldEvent`、关系边、参与者索引、日记隔离、事件载荷与快照 |
| [接口契约](../../arch/03_API_CONTRACT.md) | `director/*`、真实 403/409、脱敏与非调试 trace 隐藏 |
| [会话手册](../../arch/05_SESSION_PLAYBOOK.md) | 阶段 3 前置与全局验收准则 |

## 5. 主线程统筹编排提示词

```text
负责阶段 3 的 M4 统筹与验收。先确认 M1、M2 已验收；按 AGENTS.md 先确认 T3 编排能力，再通过 delegate_task 派给 Claude CLI（默认 claudeAgent / group/smart-split）。不可用就报告，不改为主线程亲自执行。M4.1 → M4.2 串行派发，或统一由同一代理同一批次完成，严禁两个代理同时写 modules/mod_director.py。把对应 README、前置契约、允许修改范围和全量 Mock 验收点写入任务书。M3/M5 可并行，M4 在离线验证中使用合成内容、时钟/模型/事件订阅替身，不导入同层卡带。要求代理回报改动、命令、实证和未验证项，主线程只读复核并汇报子线程链接。未经用户审阅确认不推送 GitHub、不部署。
```

## 6. 汇总验收标准（DoD）与建议 PR 合并顺序

- [ ] 离线 Mock 跑通序幕 → 连续 3 次推演；覆盖近 5 次防复读、L1 全局近 8 条、L2 近 7 天纯公开、L3 里程碑、临期/逾期 `pending` 待办、角色目标与余波。同区可达、跨区信标和远程不移动通过；4～6 轮剧场逐角色验证已知事实/跨界盲区，无越权知情或代玩家行动。
- [ ] 验证 `planned_moves` 到 `moves` 的交接，同一事务同步事件、`event_participants`、位置列/JSON、角色动态态及关系；故障注入确认整笔回滚。覆盖同 ID 参与索引清理、关系方向、内核限幅和提交后单点广播，`world.tick.before` 纯通知不回填。
- [ ] 序幕事件与 `prologue_completed` 同提交，失败投递不清标记；验证重复触发 `409 PROLOGUE_ALREADY_COMPLETED`、非调试重置 `403 DEBUG_MODE_REQUIRED`。空投及纯只读三步演练符合契约：回预览与 Trace，没有写库、计数/标记变化、跨日三产物、正式业务事件或外发。真实主动建议六项必填及配图提示齐全，休眠/未绑定角色不触发，日志和事件共用 `trace_id`。
- [ ] 推演重入、推演中读档和读档中推演均返回 `409 TICK_IN_PROGRESS`；模型异常、单步 `60s` 或单轮 `180s` 超时后释放共享锁。低功耗阈值、唤醒间隔、活跃重新排程、暂停及重启规则正确；`WorldModule.teardown()` 取消并等待心跳、撤销注册/订阅，无资源残留。
- [ ] 高倍速单次跨多日合并一次 `world.day.ended`，生成一份纯公开日结、每主角色一篇隔离日记及一份自动快照，自动快照保留最近 14 份。五条导演路由逐条核对 API 契约 DTO 和错误码，非调试省略 `trace`。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m4_director.py` 入库由用户明确确认。

**建议 PR 合并顺序：** 先合 M1、M2，再按 M4.1 → M4.2 顺序合并（后续 PR 基于前者），或一个 M4 PR 一次交付；不建立两个并发改同一文件的 PR。总结验收证据和顺序，不含内部审阅文本。推送前先请用户审阅确认。
