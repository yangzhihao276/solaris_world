# M1.6 · 原子数据库与精准快照

## 1. 子模块元信息

| 项目 | 内容 |
|---|---|
| ID / 所属 | M1.6 · [M1 微内核地基](../README.md) |
| 架构层 | Layer 1 微内核 |
| 前置子模块 | [M1.1 模型与契约](../01-models-and-contracts/README.md)、[M1.2 事件总线与注册表](../02-event-bus-and-registry/README.md) |
| 并行属性 | 契约和总线就绪后可与 [M1.4 素材](../04-assets/README.md) 等独立工作并行，先于 [M1.5 控制台服务](../05-console-service/README.md) 联调 |
| 建议 GitHub Issue / Labels / 分支 | `M1.6 实现原子 SQLite 存储和安全读档` / `module:m1`、`area:persistence` / `feat/m1-database-snapshots` |

## 2. 引用材料与路径清单

- [AGENTS.md](../../../../AGENTS.md)；[总架构](../../../arch/01_ARCHITECTURE.md)第二、四、五节：唯一写入、双时钟、三级记忆。
- [数据契约](../../../arch/02_DATA_CONTRACT.md)第二节 §3～4、第四节、第五节 §1：字段、索引、读档归属、事件；[API 契约](../../../arch/03_API_CONTRACT.md)第二节 §2、第三节：快照与绑定冲突。
- [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则；下游消费边界见 [M4 推演](../../04-world-director/01-simulation-pipeline/README.md)、[M5 对话](../../05-interaction-and-media/01-chat-bridge/README.md)与[主动联系](../../05-interaction-and-media/02-proactive-messenger/README.md)。

| 前置依赖代码（只读） | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 模型及载荷契约 | `../../../../kernel/models.py`、`../../../../kernel/contracts.py` | `kernel/models.py`、`kernel/contracts.py` |
| 可选广播依赖 | `../../../../kernel/event_bus.py` | `kernel/event_bus.py` |

| 允许实现目标 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 首版迁移 | `../../../../kernel/migrations/001_init.sql` | `kernel/migrations/001_init.sql` |
| SQLite 数据库与快照 | `../../../../kernel/database.py` | `kernel/database.py` |
| 共享离线回归（需用户确认且指定负责人） | `../../../../tests/test_m1_kernel.py` | `tests/test_m1_kernel.py` |

## 3. 实施提示词

```text
实施 M1.6；优先遵循 AGENTS.md。读 docs/arch/02 第二、四、五节，再核对 01、03、05 中原子写入与快照责任。只写 kernel/database.py 和 kernel/migrations/001_init.sql；共享测试需用户批准并指定负责人。不改卡带、控制台或契约。
用标准库 sqlite3 方案 A 交付 16 张核心/扩展表和 1 张 schema_migrations 迁移表（共 17 张表）、索引、原子迁移、复合推演、绑定双重校验、压缩快照、互斥读档、现实日用量和优雅关库。给事务、保留字段、调度互斥和广播顺序写详细中文注释。用临时库与假 EventBus 验证迁移故障、快照、并发、限幅、隔离及一次广播。
```

## 4. 详细功能规格与防踩坑红线

**方案 A、迁移与关库。** 使用标准库 `sqlite3`、`asyncio.Lock`、`asyncio.to_thread`，不新增第三方 SQLite 驱动。由插件数据目录推导 `world.db`；启用 `PRAGMA journal_mode=WAL` 和 `PRAGMA synchronous=NORMAL`。共享连接用 `check_same_thread=False`、`isolation_level=None`；同一连接锁串行化所有操作，阻塞 I/O 交给线程，整个同步事务在同一个工作函数内显式 `BEGIN IMMEDIATE / COMMIT / ROLLBACK`。调用协程被取消也必须持锁等到工作线程真正结束，不能提前复用/关闭连接。提供幂等 `async def close(self) -> None`，在同一锁下等待在途操作并安全释放连接，不再受理新操作；部分初始化或已关闭时无副作用。

共 **16 张核心/扩展表 + 1 张 `schema_migrations` 迁移表（共 17 张表）**（不计 SQLite 内部表）。`schema_migrations(version INT PK, applied_at TEXT)` 记录版本；按版本顺序逐份迁移，用 `sqlite3.complete_statement` 识别完整语句并逐条执行；禁止 `executescript()` 与按分号盲切（如裸 `split(";")`）。每份 SQL 与版本登记同一事务，任一失败整份回滚，重启不重跑已登记版本。

**保留表外键禁令。** `proactive_logs`、`compiler_drafts`、`module_kv`、`snapshots`、`player_profile` 严禁对任一回滚表建 `FOREIGN KEY`，`PRAGMA foreign_keys = ON` 也不得阻断恢复；历史角色/地点/事件引用由应用层解释或校验。以下逐表核对读档与索引。

| 表名 | 读档策略与索引 |
|---|---|
| `world_state` | 回滚 `world_time_iso/clock_mode/speed_multiplier/tick_count/prologue_completed/global_weather/player_location_id`；保留 `schema_version/model_routes/debug_mode/log_level/dry_run_mode/quiet_hours_*/max_*/proactive_cooldown_minutes/tick_interval_minutes/chat_idle_summary_minutes/low_power_enabled/low_power_idle_hours/low_power_multiplier/last_player_activity_at_iso/enabled_modules/module_settings`；`ext` 按下文归类 |
| `player_profile` | 保留最新档案，仅修复读档后悬空的 `home_location_id` |
| `regions` | 恢复大区数据；对快照仍存在的大区保留当前本地 `asset://` 底图 `background_image_url` |
| `locations` | 完整回滚；`idx_loc_region` |
| `characters` | 回滚位置、心情、精力、稳定度、活动、心声、认知词、穿搭及 `short_term_goal`、`aftermath_hook`；仍存在角色保留最新 `channel_bindings` 及本地 `asset://` `visual.avatar_url`，快照未包含的新角色移除；`idx_char_loc`、`idx_char_tier` |
| `relations` | 完整回滚；`idx_rel_target` |
| `events` | 回滚业务态，不回滚调试 Trace；`idx_evt_time`、`idx_evt_milestone` |
| `event_participants` | 完整回滚；复合主键 `(event_id, character_id)`，`idx_ep_char(character_id, event_id)` |
| `daily_summaries` | 完整回滚，仅公开/世界层面纪要 |
| `story_arcs` | 完整回滚；`idx_arc_status` |
| `secret_diaries` | 完整回滚；`idx_diary_char_date` |
| `todos` | 完整回滚；`idx_todo_active` |
| `snapshots` | 保留历史；`idx_snap_time`，`is_auto INTEGER NOT NULL DEFAULT 0` |
| `compiler_drafts` | 保留待审草案；`idx_draft_status` |
| `proactive_logs` | 保留已送达记录及现实配额；`idx_proactive_char_wall(character_id, wall_date, sent_at_iso)`、`idx_proactive_kind_wall(kind, wall_date, status)` |
| `module_kv` | 保留运行数据、日用量和闲置反哺水位线；`namespace TEXT, key TEXT, value_json TEXT, updated_at TEXT, PRIMARY KEY(namespace, key)` |
| `schema_migrations` | 保留基础设施迁移版本，不计入 16 张核心/扩展表 |

`world_state.ext["<模组名>"]["story"]` 回滚、`["runtime"]` 保留，未分类旧键保留当前值；其他实体的 `ext` 跟随实体或所属子结构（如绑定的 `ext` 随绑定保留）。需独立保留的数据放 `module_kv`，不混入剧情扩展。

`proactive_logs`：`id` 为 INTEGER 主键自增，`character_id` 非空；`event_id/reason/summary/trace_id` 默认 `''`；`kind` 默认 `text` 且非空（`text/image`），`status` 默认 `sent` 且非空（`sent/skipped/dry_run/failed`）；现实 `sent_at_iso` 和 `wall_date`（`YYYY-MM-DD`）非空；`is_dry_run`、`answered` 为非空整数，默认 `0`。提供发送/发图现实日配额、按角色现实冷却及连续未回复查询与清零辅助；玩家回复后只将该角色未回复记录设 `answered=1`，演练/失败/跳过不当成已送达。

**状态统一经数据库原子入口落盘。**

- 独立增量写入 `apply_relation_delta(source_id,target_id,affection_delta,trust_delta,source_module,...)` 用 `BEGIN IMMEDIATE` 原子读改写；玩家边只允许 `source_id=角色, target_id=PLAYER_ID("player")`，角色间互评保留方向。按来源钳制导演 ±12、聊天闲置反哺 ±8，最终 `[0,100]`，保留 `tags/latest_impression/ext`；依据 `acquaintance(25/25)`、`trusted(50/50)`、`close(72/70)`、`bonded(90/88)` 阈值，单次最多升/降一档、不跳档。业务卡带禁直接更新关系，模型路由不得限幅；角色动态数值统一经数据库原子入口。
- 独立的手动赋值原子入口（如 `save_relation_manual`）按绝对值覆盖传入字段，未传字段保留，沿用相同的关系方向约束；不走 `[-8, +8]` 等增量限幅，不按数值自动变档。成功提交且关系确有变更才由数据库广播一次 `relation.changed`。
- 导演只调用 `commit_event_with_moves(...)`：在同一 `BEGIN IMMEDIATE` 事务写事件、按 `event_id` 删除旧 `event_participants` 并重建索引、同步 `characters.current_location_id` 列和 `data_json.current_location_id`、更新角色动态态（含 `short_term_goal`、`aftermath_hook`）并应用关系变更。复用关系增量写入的事务内限幅与阶段逻辑，不另起关系事务；任一步失败整体回滚。序幕结算时同事务写 `WorldState.prologue_completed=True`，与实际送达无关。`scene_mode="remote"` 且 `moves` 非空硬拒绝（`ValueError`）；`in_person` 须同大区可达，跨区经 `beacon` 显式列于 `planned_moves`。不得替玩家移动。
- `WorldDatabase` 可选注入 `EventBus`。只在成功提交后由数据库为实际关系变化或角色移动各广播一次 `relation.changed` / `character.moved`，回滚不发，上层不重发；导演随后另发 `world.event.committed`。闲置反哺也复用同一套事务内关系逻辑，将反哺结果和消费水位线同事务写入；失败不推进水位线。
- 绑定保存/启用时，在同一写事务按 `(channel_type, 非空 bound_session_umo)` 先查同角色数组重复（包含停用条目），再查启用绑定是否与其他角色启用项冲突（停用不占跨角色名额）。任一步冲突返回 `409 SESSION_BINDING_CONFLICT`，拒绝整笔写入并保留旧值，不静默丢弃条目。每角色最多一个启用的 `is_primary=True`，否则 `400 INVALID_CHANNEL_BINDING`。

**压缩快照与安全读档。**

- 将待恢复的业务状态序列化为 UTF-8 JSON，去除冗余调试 Trace（`events.trace` 不入快照，恢复默认 `{}`），再用 `zlib` 压缩写入 `payload_blob BLOB`；同时保存 `payload_codec TEXT`（首版 `"zlib"`）和 `payload_format_version INTEGER`（首版 `1`），读档按记录的格式解压校验。验收记录原始 JSON 字节数及 `payload_blob` 压缩后字节数，不新增存储列或公开 DTO 字段。
- 新增 `is_auto=1` 自动快照时同事务滚删超额最旧项，只留最近 14 份；手动和保护性备份 `is_auto=0`，永久保留，可用 `delete_snapshot(snapshot_id)` 按需删除。自动快照禁止手动删除（`400 AUTO_SNAPSHOT_PROTECTED`），不存在为 `404 SNAPSHOT_NOT_FOUND`。
- 后台心跳、手动推演、闲置反哺、读档共用同一调度互斥，与连接锁分开。`rollback_snapshot(snapshot_id)` 先确认目标存在（缺失 `404 SNAPSHOT_NOT_FOUND`）并校验格式；未取得推演互斥直接 `409 TICK_IN_PROGRESS`，不排队。两种拒绝均不建备份。取得互斥后先创建并提交保护性备份，再原子恢复；若恢复失败，备份仍保留。读档不反转已送达日志、不删除素材文件。
- 恢复剧情后、提交前检查 `player_profile.home_location_id`；若悬空，优先回退首个有效 `safehouse`，其次 `hub`，同类按地点 ID 稳定排序；无有效锚点则拒绝恢复、不提交悬空引用。恢复返回 `restored_id`、`backup_id`，有警告才返回 `warnings`。保留 `module_kv` 的 `namespace="mod_chat_bridge"` / `key="idle_watermark:{character_id}:{session_umo}"` 消费边界，默认不重放已消费聊天。

**现实日用量与可见查询。** 提供按 `+08:00` 现实自然日读取、原子累加的持久化入口。`module_kv` 的 `namespace="llm_router"`、`key="llm_usage_today:{YYYY-MM-DD}"` 存 `call_count`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`by_purpose`（每个用途同样记录前四项）。实际发出的 Provider 重试/切换另计，缺报 Token 计零，只读演练不写入，读档不回滚；当日无记录时投影为当日 `date`、零计数与空 `by_purpose`。

`query_character_visible_events` 用 `event_participants` 支持角色 L1 最近 6 条亲历 + 同大区公开大事件；导演 L1 最近 8 条全局。L2 最近 7 个世界日公开日结，不含任何私密日记；`query_character_diaries` 仅角色本人最近 3 篇。角色 L3 永久里程碑只允许本人亲历或 `is_public=True`。查询与清理按角色、自然日、消息类型和状态明确筛选；世界时间不影响现实配额。

## 5. 完成定义与验收标准（DoD）

- [ ] 检查 WAL/NORMAL、17 张应用表和索引；测试含引号、注释或语句内部的分号，迁移故障整份回滚且不登记版本，重启不重跑。模拟调用取消、在途操作及重复/部分初始化的 `close()`，确认无线程抢用已关闭连接。
- [ ] 实测五张保留表无指向回滚表的外键，启用外键检查仍可恢复；核对 UTF-8 JSON / `zlib` 版本字段、解压回读、默认空 Trace，并记录压缩前后大小。超过 14 份自动存档时只滚删自动项；删除自动项报 `400 AUTO_SNAPSHOT_PROTECTED`。
- [ ] 逐表比对恢复与保留：`schema_version`、低功耗字段、`ext.story` / `ext.runtime` / 旧键、角色短期目标和余波、绑定与素材；验证 `404 SNAPSHOT_NOT_FOUND` / `409 TICK_IN_PROGRESS` 不建备份，恢复失败保留先前提交的保护备份。模拟悬空家园按稳定顺序回退、无安全锚点拒绝恢复；并发读档与闲置反哺/推演互斥，不重放已消费聊天。
- [ ] 故障注入覆盖事件、参与者、位置、动态态和关系，确保 `commit_event_with_moves(...)` 整体提交或整体回滚；验证列与 JSON 同步、`remote` 非空移动拒绝、覆写无陈旧索引、序幕标记同事务。关系方向、增量按来源限幅、单档变化及提交后一次广播须正确，回滚不发。
- [ ] 验证 `save_relation_manual` 原子覆盖传入字段（取相差超过 8 分且跨越阈值的绝对值，确认不触发增量限幅或自动变档），未传字段保留；实际变更提交后只广播一次 `relation.changed`，重复同值或事务回滚均不广播。
- [ ] 验证同角色数组内重复含停用项、跨角色只查启用项、主绑定唯一、换类型及冲突保留旧值；按角色查询可见事件、日记和里程碑，验证全局日结无私密内容及现实配额不串。
- [ ] 验证 `+08:00` 跨日、并发累加、重试另计、缺报 Token 为零、按用途分项；重启/读档保留 `llm_usage_today` 和闲置水位线，演练不写。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

M1.1、M1.2 先合；本 PR 合并后再接 M1.5 与 M4/M5 消费方。PR 附迁移失败、原子提交、逐表恢复和路径隔离的离线证据；推送前请用户审阅确认，注明合并顺序，不附内部审阅文本。
