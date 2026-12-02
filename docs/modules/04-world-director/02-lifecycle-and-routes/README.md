# M4.2 · 世界导演生命周期、跨日与路由

## 1. 元信息

| 项目 | 约定 |
|---|---|
| 归属 | [M4 世界导演引擎](../README.md) · Layer 2 · 阶段 3 |
| 前置 | M1、M2 已验收；M4.1 管线接口交接，或两项由同一实施批次整合 |
| 命名空间 | `director` |
| 导航 | [模块任务总索引](../../README.md) |

> **与 [M4.1 推演核心](../01-simulation-pipeline/README.md) 共用 `modules/mod_director.py`：必须按 `01 → 02` 串行实施，或在同一个 PR / 同一实施批次中合并交付；严禁并发修改同一文件。**

## 2. 引用材料与路径清单

先读[协作分工规范](../../../../AGENTS.md)、[总架构的事件与双时钟](../../../arch/01_ARCHITECTURE.md)、[数据契约的载荷和快照](../../../arch/02_DATA_CONTRACT.md)、[接口契约的导演路由](../../../arch/03_API_CONTRACT.md)、[会话手册的全局调度与验收准则](../../../arch/05_SESSION_PLAYBOOK.md)。前置任务参见 [M1 模型与契约](../../01-kernel-core/01-models-and-contracts/README.md)、[事件总线与注册表](../../01-kernel-core/02-event-bus-and-registry/README.md)、[结构化日志](../../01-kernel-core/03-logger/README.md)、[控制台服务](../../01-kernel-core/05-console-service/README.md)、[数据库与快照](../../01-kernel-core/06-database-and-snapshots/README.md)、[M2 双时钟](../../02-kernel-runtime/01-clock-and-weather/README.md)和[模型路由](../../02-kernel-runtime/02-llm-router/README.md)。联验对照 [M3.3 首发包](../../03-world-content/03-starter-packs-data/README.md)、[M5 主动联系](../../05-interaction-and-media/02-proactive-messenger/README.md)，不导入其卡带。

| 用途 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 前置：模型、契约 | `../../../../kernel/models.py`、`../../../../kernel/contracts.py` | `kernel/models.py`、`kernel/contracts.py` |
| 前置：数据库、总线、日志 | `../../../../kernel/database.py`、`../../../../kernel/event_bus.py`、`../../../../kernel/logger.py` | `kernel/database.py`、`kernel/event_bus.py`、`kernel/logger.py` |
| 前置：时钟、模型路由、卡带基类 | `../../../../kernel/clock.py`、`../../../../kernel/llm_router.py`、`../../../../modules/base.py` | `kernel/clock.py`、`kernel/llm_router.py`、`modules/base.py` |
| 序幕数据参考（离线可用合成数据） | `../../../../world_packs/arcs/prologue_arrival.json` | `world_packs/arcs/prologue_arrival.json` |
| 产出：续写 M4.1 的导演源码 | `../../../../modules/mod_director.py` | `modules/mod_director.py` |
| 规划验证文件（获准才入库） | `../../../../tests/test_m4_director.py` | `tests/test_m4_director.py` |

## 3. 实施提示词

```text
你是 Claude CLI 实施代理，负责索拉里斯世界引擎 v2.0 的 M4.2。确认 M1、M2 已验收及 M4.1 管线交接；先读 AGENTS.md、docs/arch/ 下的 01_ARCHITECTURE.md、02_DATA_CONTRACT.md、03_API_CONTRACT.md、05_SESSION_PLAYBOOK.md、本任务 README 和前置内核契约。只写 modules/mod_director.py 的生命周期、跨日和路由；按 01→02 串行或同一批次按序交付，禁止并发写共享文件。按本页实现共享调度锁、总超时释放、对接 M7 低功耗心跳、纯只读三步演练、纯通知 world.tick.before、原子序幕标记、空投、主动建议及合并跨日。继承 WorldModule，声明 route_namespace="director" 和 5 条 RouteSpec，实现幂等 teardown()。给锁、门禁、跨日和隐私写详细中文注释；离线按 DoD 留证，动态控内存 <90%。未经用户确认不新增测试文件、不推送、不部署。
```

## 4. 详细功能规格与防踩坑红线

1. **共享调度锁与纯通知。** `mod_director` 的调度 `asyncio.Lock` 由后台心跳、手动 `run_tick(force_proactive=False, god_drop=None, dry_run=None)`、序幕触发/重置、立即空投、时光机读档和闲置反哺共享，独立于 SQLite 连接锁。推演中读档返回 `409 TICK_IN_PROGRESS`（不建保护备份）；读档中推演或推演重入也返回 `409 TICK_IN_PROGRESS`，不排队补跑。异常或超时按 M4.1 在 `finally` 释放锁。真实推演的 `world.tick.before` 是纯通知，含 `tick_id`、`world_time_iso`、`trace_id`，按契约可附 `god_drop` / `dry_run`；不读取订阅返回值、不接受节日/天气或其他状态补丁。一次推演共用 `trace_id`，休眠角色不参与。
2. **纯只读演练。** `dry_run` 完整运行定场、剧场、拟结算三步，返回内存预览事件与脱敏 Trace。严禁写库、自增 `tick_count`、修改 `prologue_completed`、推进持久世界时间、持久入队或消费空投、生成入库日结/日记/快照、落持久日志/用量以及刷新玩家活跃时间；不发布正式业务事件，不向外推送文字或图片、不写 `proactive_logs`、不回写 AstrBot 会话。演练可能真实调用模型并产生上游费用。仅调试态允许显式演练和强主动建议；调试态启用全局 `dry_run_mode` 时，请求 `dry_run=false` 不能退出演练。
3. **主动建议只发布事件。** 真实结算后仅从 `active_tier != "dormant"` 且至少有一条启用 `channel_bindings` 项的角色中挑选，无合格角色即不发；`force_proactive` 只提高建议意愿，不绕过资格、勿扰、冷却或配额。通过 `EventNames.WORLD_PROACTIVE_REQUESTED` 发布 `ProactiveRequestedPayload`，给齐 `character_id`、`event_id`、`reason`、`urgency`（`low`/`normal`/`high`）、`dry_run`、`trace_id`，按需附 `suggest_image`、`image_scene_hint` 或 `target_binding_index`。发送、限频和配图由订阅卡带处理，导演不直接导入、不提前发布生图事件。
4. **第 0 幕与空投。** `prologue_completed` 只表示序幕事件已在数据库原子结算，和通道送达无关。真实触发保持玩家主权，序幕事件与 `prologue_completed=True` 同事务，提交后才尝试发信；投递失败保留标记、记录 `proactive_logs`，不重复生成。已完成再次 `trigger` 返回 `409 PROLOGUE_ALREADY_COMPLETED`；`reset` 不论当前标记为何都要求调试模式，否则 `403 DEBUG_MODE_REQUIRED`，成功只清标记，不删除历史、不重发。空投由导演结算为 `god_drop` 类别；立即触发走共享锁，不在锁拒绝时顺带入队。全局演练下立即空投只作临时候选，显式仅排队仍正常入队。
5. **低功耗调度与跨日。** 心跳唤醒、勿扰、现实日配额与冷却按现实墙钟（+08:00）。用 [M2.1 时钟](../../02-kernel-runtime/01-clock-and-weather/README.md) 的墙钟及巡航判定计算间隔，闲置达到阈值且开启巡航时取 `min(1440, ceil(tick_interval_minutes * low_power_multiplier))` 分钟（默认 48 小时、3 倍）。没有活跃记录以首次启用巡航的现实时间为准；玩家私聊、显式控制台玩家操作刷新 `last_player_activity_at_iso` 并恢复基础间隔/重新排程，后台轮询和只读演练不算活动。巡航不改世界流速，不取消暂停；暂停不调度常规心跳，长停机对齐后最多补跑一次。
   - 正式推演跨一个或多个游戏世界日时，仅按 `clock` 合并结果发 1 次 `world.day.ended`（`ended_world_date`、`new_world_date`、`skipped_days`、`trace_id`，可选 `dry_run`）。只落 1 份 L2 纯公开日结、每位 `main` 角色各 1 篇私密日记、1 份自动快照（`is_auto=1`，保留最近 14 份，不删手动快照）；公开压缩不读私密日记，角色间不互串。
6. **心跳归属与卸载。** M7（`main.py`）唯一负责创建、重排和回收后台定时心跳协程；`mod_director`（M4）仅提供 Tick 执行、调度互斥锁与跨日逻辑，不另起独立心跳定时器。卡带实现幂等的异步 `WorldModule.teardown()`，只回收自身内存状态与资源（含撤销 `setup()` 的注册与订阅）。半启动和重复卸载均可清理；不处理 M7 心跳，不关闭借用的内核服务或删除持久状态。
7. **路由与门禁。** `WorldModule.route_namespace="director"`，`web_routes()` 声明下表 `RouteSpec`；薄壳挂载 `console/mod/director/`。混合调试权限按请求动作/参数判断，副作用前拒绝；关闭调试仍可普通推进和首次序幕。统一分页、错误及递归脱敏遵循 [API 契约](../../../arch/03_API_CONTRACT.md#2-世界导演director)。

`TickResult = {tick_count: int, dry_run: boolean, preview_only: boolean, event: EventView | null, trace_id: string}`。`EventView` 精确使用 `id/tick_id/world_time_iso/region_id/location_id/scene_mode/category/title/summary/participants/dialogues/planned_moves/state_changes/is_milestone/is_public/trace?/ext`；`dialogues` 从内部 `mini_scene` 投影（`speaker_id/speaker_name/action/dialogue`），不双发别名。`planned_moves` 每项为 `{character_id: string, from_location_id: string, to_location_id: string, via_beacon_id?: string}`；远程事件固定 `[]`。`trace` 仅调试态且有数据时才返回脱敏对象；`trace_id` 在 `TickResult` 始终返回。`SecretDiary` 投影仅含 `id/character_id/world_date/title/content/hidden_emotion/created_at/ext`。

| 方法与 `path` | 请求 | 成功 `data` | 专用错误 |
|---|---|---|---|
| `POST tick` | `{force_proactive?: bool, dry_run?: bool}`，均默认 `false`；显式 `true` 受调试门禁 | `TickResult`；演练两个标志同为 `true`，真实执行均为 `false`；`tick_count` 总报实际已提交值，无产物时 `event=null` | `400 INVALID_REQUEST`、`403 DEBUG_MODE_REQUIRED`、`409 TICK_IN_PROGRESS` |
| `POST god_drop` | `{location_id?: string, title: string, description: string, trigger_now?: bool}`；标题和描述非空；默认请求时玩家位置、`trigger_now=false` | `{queued_id: string, triggered: bool, tick_result?: TickResult}`；仅入队时 `triggered=false` 且无 `tick_result`；取得锁并执行推演后 `triggered=true` 且返回 `tick_result`，演练 `queued_id` 为临时 ID | `400 INVALID_REQUEST`、`404 LOCATION_NOT_FOUND`、`409 TICK_IN_PROGRESS`（仅立即触发） |
| `POST prologue` | `{action?: "trigger" \| "reset"}`，默认 `"trigger"` | `{action: "trigger" \| "reset", prologue_completed: bool, event?: EventView, delivery_status?: LogDeliveryStatus}`；重置回 `false`；无产物/投递结果则省略对应键。触发只读演练回预览事件、`delivery_status="dry_run"`，完成标记报真实值 | `400 INVALID_REQUEST`、`403 DEBUG_MODE_REQUIRED`（重置）、`409 PROLOGUE_ALREADY_COMPLETED`、`409 TICK_IN_PROGRESS`（触发/重置） |
| `GET events` | Query `{page?: int, page_size?: int, region_id?: string, character_id?: string, category?: string, milestone_only?: bool}`；默认 `1/20/false`（页/每页/仅里程碑），其余省略不筛选；角色使用参与者索引 | `Page<EventView>` 即 `{items, total, page, page_size}`，按 `world_time_iso`、`tick_id`、`id` 降序，合法无匹配回空页 | `400 INVALID_REQUEST` |
| `GET diaries` | Query `{character_id: string, page?: int, page_size?: int}`，默认 `1/20` | `Page<SecretDiary>`，仅指定角色，按 `world_date`、`created_at`、`id` 降序；角色存在但无日记回空页 | `400 INVALID_REQUEST`、`404 CHARACTER_NOT_FOUND` |

## 5. DoD 验收清单

- [ ] 离线 Mock 跑第 0 幕和连续 3 次推演；模拟结算失败、投递失败和重复触发，验证事件与标记同提交/回滚、投递失败不清标记，重复 `trigger` 返回 `409 PROLOGUE_ALREADY_COMPLETED`。非调试 `reset` 返回 `403 DEBUG_MODE_REQUIRED`，调试重置不删历史、不重发。
- [ ] 普通演练、全局安全开关、序幕预览、即时空投预览均完整执行三步并回预览与 Trace；以数据库前后对照、队列与调用替身验证无写入、无计数/标记变化、无日结/日记/快照、无持久日志/用量、无正式事件和任何外发或会话回写。显式仅排队与合法即时触发按各自契约验证。
- [ ] 后台/手动重入、推演中读档和读档中推演均拒绝为 `409 TICK_IN_PROGRESS`，不附带入队或备份；异常、取消、总超时后锁可再次获取。订阅方试图返回状态补丁不生效。验证后台心跳只由 M7 创建、重排和回收，M4 不另起定时器；`teardown()` 只清理卡带自有内存与资源、撤销注册和订阅，半启动与重复卸载不留资源。
- [ ] 主动建议六项必填与配图提示正确，无启用绑定或休眠角色被排除，强主动建议不绕过门禁、筛选或限额；事件和日志共用 `trace_id`。
- [ ] 用假墙钟验证低功耗阈值、有效间隔、活跃重新排程、非玩家轮询不刷新、暂停不唤醒与重启至多补一次；快速跨多日只发 1 次 `world.day.ended`，仅一份公开日结、每主角色一篇隔离日记及一份自动快照，滚动保留 14 份且不动手动快照。
- [ ] 五条 `RouteSpec` 按契约逐条核对请求、成功 `data` 和错误，并验证分页/排序、`dialogues` 投影与非调试省略 `trace`；按 [M4 汇总 DoD](../README.md)联验 M4.1 的上下文、跨界隔离和原子结算。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m4_director.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Issue 标题 `M4.2 心跳、序幕、跨日及导演路由`，使用 M4 Milestone/Labels，标注依赖 M4.1。待 M4.1 交接后串行实施，建议在 M4.1 后合并，或一个 PR / 同一批次完成。列出全量离线实证、仍需总装联验的接口及建议合并顺序，不含内部审阅文本；推送前先请用户审阅确认。
