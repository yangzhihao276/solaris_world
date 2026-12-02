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
你是 Claude CLI 实施代理，负责索拉里斯世界引擎 v2.0 的 M4.2。确认 M1、M2 已验收及 M4.1 管线交接；先读 AGENTS.md、docs/arch/ 下的 01_ARCHITECTURE.md、02_DATA_CONTRACT.md、03_API_CONTRACT.md、05_SESSION_PLAYBOOK.md、本任务 README 和前置内核契约。只写 modules/mod_director.py 的生命周期、跨日和路由；按 01→02 串行或同一 PR/实施批次合并交付，禁止并发写共享文件。以 asyncio.Lock 保护 run_tick(force_proactive=False, god_drop=None, dry_run=None)，重入拒绝 409，忽略 dormant；每次生成统一 trace_id，演练不真实推送。主动建议仅挑非休眠且有启用 binding，ProactiveRequestedPayload 显式给 character_id/event_id/reason/urgency/dry_run/trace_id，可加 suggest_image/image_scene_hint；只发事件，不导入发信或生图模块。实现第 0 幕序幕（已完成序幕重置受 debug_mode 保护）及空投；遵照双时钟，单次跨多日合并 1 次 world.day.ended，产出 1 份纯公开日结、每主角色 1 篇私密日记、1 份自动快照（保留最近 14 份）。继承 WorldModule，声明 route_namespace="director" 和全部 5 条 RouteSpec，非调试隐藏底层 trace。给锁、门禁、跨日和隐私写详细中文注释。离线 Mock 跑 M4 全链路，动态控内存 <90%，报告命令、实证与未验证项；测试文件与推送部署须用户确认。
```

## 4. 详细功能规格与防踩坑红线

1. **心跳互斥与统一 trace。** 用同一全局 `asyncio.Lock` 保护 `run_tick(force_proactive=False, god_drop=None, dry_run=None)`（后台与手动推演共用，不另开绕过锁入口）；正在推演时拒绝第二次进入，路由返回 `409 TICK_IN_PROGRESS`，不排队偷偷多跑。每次生成一个 `trace_id`，强类型发布 `world.tick.before`（含 `tick_id`、`world_time_iso`、`trace_id`，按需附 `god_drop`/`dry_run`），管线、日志和后续事件沿用。休眠角色不参与。演练是预览，不向手机真实推送；`dry_run_mode` 和手动演练/强推控制仅在开启调试后生效。
2. **主动建议只发布事件。** 结算后仅从 `active_tier != "dormant"` 且至少有一条启用 `channel_binding` 的角色中挑选，无合格角色即不发；`force_proactive` 也不绕过资格或下游配额。通过 `EventNames.WORLD_PROACTIVE_REQUESTED` 发布 `ProactiveRequestedPayload`，显式给齐 `character_id`、`event_id`、`reason`、`urgency`（`low`/`normal`/`high`）、`dry_run`、`trace_id` 六项，并按需附 `suggest_image` / `image_scene_hint`。发送、限频、配图由订阅卡带处理，禁止直接导入 `mod_proactive` 或 `mod_visual_nai`，也不提前发布生图事件。
3. **第 0 幕与空投。** 从序幕数据触发终端加密频段初遇，保持玩家主权和原子结算，记录 `prologue_completed` 防重复；只在 `debug_mode=True` 时允许重置已完成序幕。`god_drop` 接收造物主指定的事件信息，由导演管线结算为 `god_drop` 类别；`trigger_now` 也服从心跳互斥。
4. **双时钟跨日。** 心跳唤醒、勿扰、主动/配图日配额与角色冷却按现实墙钟（+08:00）；跨日判断使用 `clock` 返回的游戏日历结论，停机恢复只平滑对齐、最多补跑一次，不按每个漏掉的 tick 补跑。单次跨越一个或多个世界日统一只发布 1 次 `world.day.ended`，包含 `ended_world_date`、`new_world_date`、`skipped_days`、`trace_id`，按需传 `dry_run`。该次跨日只落 1 份 L2 纯公开合并日结、各 `main` 角色 1 篇独立私密日记、1 份内核自动快照（`is_auto=1`，滚动保留最近 14 份，手动快照不受影响）。公开压缩输入只用公开内容，不读取私密日记；不同角色日记不互串。
5. **路由与门禁。** `WorldModule.route_namespace="director"`，`web_routes()` 声明下表 `RouteSpec`；薄壳挂载 `console/mod/director/`。混合调试权限的路由按动作判断（关闭调试仍可普通推进和首次序幕）；拒绝受限操作时返回 `403 DEBUG_MODE_REQUIRED`。所有响应脱敏，非调试隐藏底层 trace。

| 方法与 `path` | 入参与约束 |
|---|---|
| `POST tick` | `{force_proactive?, dry_run?}`；强推和演练受调试门禁，重入返回 409 |
| `POST god_drop` | `{location_id?, title, description, trigger_now?}`；造物主空投 |
| `POST prologue` | 手动执行或重置序幕；重置已完成序幕需开启调试 |
| `GET events` | `page, page_size, region_id, character_id, category, milestone_only`；用参与者索引筛选，返回 `scene_mode`、`planned_moves`；仅调试时展开底层 `trace` |
| `GET diaries` | 按 `character_id, page, page_size` 分页查询该角色的私密日记，不混入公开编年史 |

## 5. DoD 验收清单

- [ ] 离线 Mock 跑第 0 幕序幕与已完成重置门禁，串联 3 次推演、空投、演练不真实推送；拒绝并发重入并可正常释放锁；确认休眠角色不参加推演或主动建议。
- [ ] 主动建议六项必填齐全、含配图建议的路径可用、无启用绑定配角必被排除，强推不跳过门禁与筛选；一次推演的结构化日志与事件使用同一 `trace_id`。
- [ ] 快速跨多日只触发 1 次 `world.day.ended`，仅一份公开日结、每主角色一篇私密日记、一份自动快照；证明私密内容不进日结、滚动保留 14 份自动快照且手动快照不删。
- [ ] 五条 `RouteSpec` 及参数完整，离线检查 403、409、非调试 trace 隐藏和分页筛选；按 [M4 汇总 DoD](../README.md)补齐 M4.1 防复读、L1 近 8 条、可达与远程、原子坐标/参与者索引、`角色 → player` 证据。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m4_director.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Issue 标题 `M4.2 心跳、序幕、跨日及导演路由`，使用 M4 Milestone/Labels，标注依赖 M4.1。待 M4.1 交接后串行实施，建议在 M4.1 后合并，或一个 PR / 同一批次完成。列出全量离线实证、仍需总装联验的接口及建议合并顺序，不含内部审阅文本；推送前先请用户审阅确认。
