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
交付 16 张核心/扩展表及 1 张 schema_migrations 迁移表（共 17 张表）、索引、按事务执行迁移、原子关系/事件/绑定写入、逐表快照及隔离查询。给事务边界、保留字段、授权读档和广播顺序写详细中文注释。用临时库与假 EventBus 验证迁移故障、快照、并发、限幅、隔离及一次广播。
```

## 4. 详细功能规格与防踩坑红线

**建表和迁移。** 异步 SQLite，默认从插件数据目录推导 `world.db`；开启 `PRAGMA journal_mode=WAL` 和 `PRAGMA synchronous=NORMAL`。**16 张核心/扩展表 + 1 张 `schema_migrations` 迁移表（共 17 张表）**（不计 SQLite 内部表）。`schema_migrations(version INT PK, applied_at TEXT)` 记录版本；按版本顺序逐份迁移，每份 SQL 和版本登记同一事务，任何语句失败整份回滚，禁止会隐式提交的 `executescript()`，重启不重复执行已应用版本。所有表按数据契约第四节落地，以下按表核对读档保留与显式索引。

| 表名 | 读档策略与索引 |
|---|---|
| `world_state` | 回滚 `world_time_iso/clock_mode/speed_multiplier/tick_count/prologue_completed/global_weather/player_location_id`；保留 `model_routes/debug_mode/log_level/dry_run_mode/quiet_hours_*/max_*/proactive_cooldown_minutes/tick_interval_minutes/chat_idle_summary_minutes/enabled_modules/module_settings` |
| `player_profile` | 保留最新档案 |
| `regions` | 恢复大区数据；对快照仍存在的大区保留当前本地 `asset://` 底图 `background_image_url` |
| `locations` | 完整回滚；`idx_loc_region` |
| `characters` | 回滚位置/心情/精力/稳定度/活动/心声/认知词/穿搭等；仍存在角色保留最新 `channel_bindings` 及本地 `asset://` `visual.avatar_url`，快照未包含的新角色移除；`idx_char_loc`、`idx_char_tier` |
| `relations` | 完整回滚；`idx_rel_target` |
| `events` | 完整回滚；`idx_evt_time`、`idx_evt_milestone` |
| `event_participants` | 完整回滚；复合主键 `(event_id, character_id)`，`idx_ep_char(character_id, event_id)` |
| `daily_summaries` | 完整回滚，仅公开/世界层面纪要 |
| `story_arcs` | 完整回滚；`idx_arc_status` |
| `secret_diaries` | 完整回滚；`idx_diary_char_date` |
| `todos` | 完整回滚；`idx_todo_active` |
| `snapshots` | 保留历史；`idx_snap_time`，`is_auto INTEGER NOT NULL DEFAULT 0` |
| `compiler_drafts` | 保留待审草案；`idx_draft_status` |
| `proactive_logs` | 保留已送达记录及现实配额；`idx_proactive_char_wall(character_id, wall_date, sent_at_iso)`、`idx_proactive_kind_wall(kind, wall_date, status)` |
| `module_kv` | 保留卡带数据；`namespace TEXT, key TEXT, value_json TEXT, updated_at TEXT, PRIMARY KEY(namespace, key)` |
| `schema_migrations` | 保留基础设施迁移版本，不计入 16 张核心/扩展表 |

`proactive_logs`：`id` 为 INTEGER 主键自增，`character_id` 非空；`event_id/reason/summary/trace_id` 默认 `''`；`kind` 默认 `text` 且非空（`text/image`），`status` 默认 `sent` 且非空（`sent/skipped/dry_run/failed`）；现实 `sent_at_iso` 和 `wall_date`（`YYYY-MM-DD`）非空；`is_dry_run`、`answered` 为非空整数，默认 `0`。提供发送/发图现实日配额、按角色现实冷却及连续未回复查询与清零辅助；玩家回复后只将该角色未回复记录设 `answered=1`，演练/失败/跳过不当成已送达。

**状态只从一个入口落盘。**

- `apply_relation_delta(source_id,target_id,affection_delta,trust_delta,source_module,...)` 用 `BEGIN IMMEDIATE` 原子读改写；玩家边只允许 `source_id=角色, target_id=PLAYER_ID("player")`，角色间互评保留方向。按来源钳制导演 ±12、聊天闲置反哺 ±8，最终 `[0,100]`，保留 `tags/latest_impression/ext`；依据 `acquaintance(25/25)`、`trusted(50/50)`、`close(72/70)`、`bonded(90/88)` 阈值，单次最多升/降一档、不跳档。业务卡带禁直接更新关系，模型路由不得限幅；角色动态数值统一经数据库原子入口。
- `commit_event_with_moves(...)`：`scene_mode="remote"` 且 `moves` 非空时抛 `ValueError`，整次不落盘；`in_person` 须同大区可达，跨区经 `beacon` 显式体现于 `planned_moves`。同一事务写事件，重写时先按 `event_id` 删除旧 `event_participants` 再插新索引，同时更新 `characters.current_location_id` 列与 `data_json.current_location_id`，不出现半更新。不得替玩家移动。
- `WorldDatabase` 可选注入 `EventBus`，只在提交成功后由数据库单点为每次落盘关系变更或角色移动广播一次 `relation.changed` / `character.moved`，回滚不发，上层不重发；导演在提交后单独发 `world.event.committed`。
- 通道绑定保存/启用时在同一写事务验证 `(channel_type, 非空 bound_session_umo)` 仅归一个角色；`enabled=False` 不占名额，同一角色可绑多个不同会话，冲突保留原绑定并抛特定异常，供接口映射 `409 SESSION_BINDING_CONFLICT`。

**快照与可见查询。** 新增 `is_auto=1` 自动快照时同事务滚删超额最旧项，只留最近 14 份；`is_auto=0` 手动快照永久保留，可经 `delete_snapshot(snapshot_id)` 按需删除。`rollback_snapshot(snapshot_id)` 先验证目标存在（无则抛 `KeyError`/`ValueError`，HTTP 404，绝不建空备份），找到后先建安全备份，再按表恢复；不倒转已推送现实配额、不删除素材文件。

`query_character_visible_events` 用 `event_participants` 支持角色 L1 最近 6 条亲历 + 同大区公开大事件；导演 L1 最近 8 条全局。L2 最近 7 个世界日公开日结，不含任何私密日记；`query_character_diaries` 仅角色本人最近 3 篇。角色 L3 永久里程碑只允许本人亲历或 `is_public=True`。查询与清理按角色、自然日、消息类型和状态明确筛选；世界时间不影响现实配额。

## 5. 完成定义与验收标准（DoD）

- [ ] 用临时库检查 WAL/NORMAL、17 张应用表及索引；对新旧库重复启动、迁移版本登记与故障中断回滚给出证据，无 `executescript()`。
- [ ] 逐表验证回滚/保留及 `world_state` 字段边界、仍存在角色的新绑定与头像、大区底图；缺失目标不建备份，有效读档先备份。超过 14 份自动快照正确滚删且不碰手动存档；手动可删，不存在可映射 404。
- [ ] 关系方向、导演 ±12/聊天 ±8、最终夹紧、单次升降一档、原字段保留和并发读改写通过；验证提交后仅一次广播，失败不发。
- [ ] `remote` 非空移动拒绝且库不变；现场移动原子同步 JSON 和列，覆写事件没有陈旧参与者索引，提交后移动只广播一次。
- [ ] 多角色同时绑定、停用不占名额、换类型及冲突保留旧值；按角色查询可见事件、日记和里程碑，验证全局日结无私密内容、现实配额与按角色清零不串。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

M1.1、M1.2 先合；本 PR 合并后再接 M1.5 与 M4/M5 消费方。PR 附迁移失败、原子提交、逐表恢复和路径隔离的离线证据；推送前请用户审阅确认，注明合并顺序，不附内部审阅文本。
