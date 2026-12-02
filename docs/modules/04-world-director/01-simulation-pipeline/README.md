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
你是 Claude CLI 实施代理，负责索拉里斯世界引擎 v2.0 的 M4.1。确认 M1、M2 已验收；先读 AGENTS.md、docs/arch/ 下的 01_ARCHITECTURE.md、02_DATA_CONTRACT.md、03_API_CONTRACT.md、05_SESSION_PLAYBOOK.md、本任务 README、前置内核与 modules/base.py。仅写 modules/mod_director.py 的推演核心；与 M4.2 按 01→02 串行，或同一批次按序合并实施，禁止并发写入。按本页实现三级记忆、定场读取临期/逾期 pending 待办及角色目标/余波、逐角色知情范围、4~6 轮演绎和单事务复合结算。交接已校验的 planned_moves 到 moves、纯只读预览分支，以及单轮 180s/模型单步 60s 的取消与锁释放契约。沿用 run_tick 的 trace_id，明确数据库广播和导演通知边界。详细中文注释；不导入同层卡带、不写具体角色 ID 分支。用离线 Mock 和 SQLite 按 DoD 留证，动态控内存 <90%；未经用户确认不新增测试文件、不推送、不部署。
```

## 4. 详细功能规格与防踩坑红线

1. **三级记忆（4k～8k 上下文）。** 导演视角的 L1 取全局最近 8 条事件（不是私聊的近 6 条）；L2 只取近 7 天的公开日结，**禁止混入任何角色私密日记**；L3 取永久里程碑，按相关性和预算拼装。导演定场可使用全局信息，但不得原样灌给台词生成：角色只知亲历、允许公开及已获得的信息，L3 对角色也要按亲历或公开过滤。
2. **Step 1 · 定场。** 常规事件按 70% 日常 / 20% 社交波澜 / 10% 危机选择；序幕和空投走各自入口。读最近 5 次的地点/主题指纹和角色当前的 `short_term_goal`、`aftermath_hook`。以 `world_time_iso` 为基准，只感知有结构化 `due_time_iso`、已逾期或未来 24 世界小时内临期的 `status="pending"` `PlayerTodo`；不凭 `due_hint` 推断期限。读取活跃 `StoryArc` 的当前节拍与伏笔，不把导演掌握的伏笔泄给不知情角色。现场 `in_person` 校验同大区可达，跨区经 `beacon` 并显式写入 `planned_moves`；终端联络用 `scene_mode="remote"` 且 `planned_moves=[]`。排除 `dormant`，未校验场景不得继续。
3. **Step 2 · 微型剧场。** 为每位出场角色显式构建并单独传入 `character_knowledge_scope`，标明已知事实和跨界盲区。它由该角色 `world_knowledge` 与角色可见的 L1（本人亲历事件、同大区公开大事件）、L2（公开日结及仅本人可见的私密日记）、L3（本人亲历或 `is_public=True` 的里程碑）派生。导演的全局近 8 条、他人私密日记及未获知的幕后秘密不能混入台词或行动上下文。模型路由生成可回放的 4～6 轮，保留 `mini_scene` 的 `speaker_id/speaker_name/action/dialogue`；角色遵守五档关系边界，可拒绝、协商或配合。不得代玩家发言、移动或承诺。
4. **Step 3 · 单事务复合结算。** `WorldEvent.planned_moves` 是定场提出并经可达性校验的行动计划，供事件、Trace 和 API 预览，不表示已移动；`moves` 是结算时按当前状态复核后由计划转成的实际角色位置写入，仅提交校验通过、确需执行的移动，不接受未计划的移动。`remote` 固定空计划、空 `moves`；数据库对 `remote` 的非空 `moves` 抛 `ValueError`。
   - 真实结算只调用一次 [M1.6](../../01-kernel-core/06-database-and-snapshots/README.md) 的 `commit_event_with_moves(...)`：同一 `BEGIN IMMEDIATE` 写事件、清除旧并重建 `event_participants`、同步位置列与 `data_json`、写角色动态态（含 `short_term_goal`、`aftermath_hook`）及关系变更。任一写入失败整笔回滚；序幕事件和完成标记也同事务，不另发独立写入。
   - 关系变更作为复合入口的输入，玩家边为 `角色 → PLAYER_ID`，NPC 互评保留有向边。由数据库按 `source_module="mod_director"` 执行 `[-12,+12]` 增量限幅、`[0,100]` 最终限幅及单次最多升/降一档。导演不单独调用关系写入、不写裸 SQL、不在模型路由限幅。提交后数据库为每次实际变更单点广播 `character.moved` / `relation.changed`，导演随后才发 `world.event.committed`。
   - `dry_run` 完整运行三步，但拟结算只构造内存预览、绝不调用写入入口或发布正式事件。向 M4.2 交付事件预览与 Trace，不返回可作为正式落盘结果使用的 ID。
5. **超时、通知与交接。** `llm_router` 单步默认 **60s**（包含重试），`mod_director` 单轮默认 **180s**。由 M4.2 的 `run_tick` 在持有共享 `asyncio.Lock` 时给管线套总时限；异常或超时取消未完成流程，按数据库契约等待在途事务收尾，在 `finally` 释放锁。正式执行记录脱敏 `ERROR`；演练仅返回内存错误诊断、不落持久日志。`world.tick.before` 由生命周期入口纯通知，正式管线再依次发布 `world.scene.framed`、`world.scene.played`、提交后的 `world.event.committed`。使用 `EventNames` 与数据契约载荷，保持统一 `trace_id`；供 M4.2 决定主动建议，不直接导入其他卡带。

## 5. DoD 验收清单

- [ ] Mock 连续推进 3 次，验证近 5 次避重指纹、L1 全局近 8 条、L2 近 7 天纯公开、L3 永久里程碑；覆盖同区可达、不可达拒绝、跨区信标与 `remote` 零移动。用假世界时钟验收已逾期、临期和 24 小时临界点，排除超过范围、非 `pending` 或仅有 `due_hint` 的条目，确认定场读取当前目标/余波。
- [ ] 离线检查每位角色实际收到的 `character_knowledge_scope` 及回放：同场的异界来客不凭空知道本地事实，其他角色不泄露异界身份、他人私密日记或导演专属信息；获知后才能引用。另验 4～6 轮、五档边界、休眠过滤及不代玩家行动。
- [ ] SQLite 确认 `planned_moves` 与实际 `moves` 的交接、远程非法移动拒绝、同 ID 无旧参与者；成功时事件、参与索引、位置列/JSON、角色动态态/目标/余波、关系同步。注入后段写入失败验证全部回滚且不发移动、关系变更或结算成功通知；验证方向、限幅和单点广播。
- [ ] Mock 验证默认单步 `60s`、整轮 `180s`，单步异常、总超时或取消后调度锁可再取得，无挂起任务或虚假提交。联验 [M4 汇总 DoD](../README.md) 的完整三步只读预览、序幕、空投、主动建议、调试门禁和跨日，确认管线能与 M4.2 接通。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m4_director.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Issue 标题 `M4.1 三级记忆与三步推演`，使用 M4 Milestone/Labels。先合 M1、M2，再合本任务，M4.2 基于本任务交接继续；也可同一个 PR / 同一批次完成。PR 列出共享文件责任、事件顺序、原子写入实证和建议合并顺序，不含内部审阅文本；推送须先经用户审阅确认。
