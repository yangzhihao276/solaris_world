# M5.2 · 主动联系与发送节奏

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 2 / 阶段 3 |
| 所属 | [M5 对话与媒体](../README.md) · [任务总索引](../../README.md) |
| 前置 | [事件总线与注册表](../../01-kernel-core/02-event-bus-and-registry/README.md)、[数据库](../../01-kernel-core/06-database-and-snapshots/README.md)、[双时钟](../../02-kernel-runtime/01-clock-and-weather/README.md)、[模型路由](../../02-kernel-runtime/02-llm-router/README.md)、[无状态通道](../../02-kernel-runtime/03-channel-adapters/README.md) |
| 并行与交接 | 与 [M5.1 对话](../01-chat-bridge/README.md)、[M5.3 视觉](../03-visual-nai/README.md)并行；只通过事件衔接；[M7.2 宿主钩子](../../07-assembly-and-deploy/02-host-hooks-and-deploy/README.md)注入 AstrBot 上下文回写 |

## 2. 引用材料与路径清单

必读 [协作规范](../../../../AGENTS.md)、[总架构](../../../arch/01_ARCHITECTURE.md)第六节、[数据契约](../../../arch/02_DATA_CONTRACT.md)的双时钟/日志/事件、[API 契约](../../../arch/03_API_CONTRACT.md)的 `proactive/*`、[UI 规范](../../../arch/04_UI_SPEC.md)的记录副页签及 [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

| 相对本文件目标路径 | 仓库根路径 | 用途 |
|---|---|---|
| `../../../../modules/mod_proactive.py` | `modules/mod_proactive.py` | 本任务实现 |
| `../../../../modules/base.py`、`../../../../kernel/contracts.py`、`../../../../kernel/database.py` | `modules/base.py`、`kernel/contracts.py`、`kernel/database.py` | 前置契约与持久化 |
| `../../../../kernel/clock.py`、`../../../../kernel/llm_router.py`、`../../../../kernel/channels/vocechat_dm.py` | `kernel/clock.py`、`kernel/llm_router.py`、`kernel/channels/vocechat_dm.py` | 时钟、actor 与通道 |
| `../../../../tests/test_m5_bridges.py` | `tests/test_m5_bridges.py` | 联验参考，入库待确认 |

## 3. 实施提示词

```text
只实现 mod_proactive，按 02/03 契约接入事件、无状态通道、数据库与注入式上下文回调。用两个角色、可控墙钟、假 actor 和假通道验证独立限频、分段、回复清零、先文后图及演练。禁止互相导入卡带、写死角色 ID、向真实手机发送或默认保存测试文件；对限频计数与失败分支写详细中文注释。交付代码路径、调用契约与离线实证。
```

## 4. 详细功能规格与防踩坑红线

1. **订阅与卸载**：`setup()` 订阅 `chat.before_llm` 与 `world.proactive.requested`，注册本卡带声明的能力。异步 `teardown()` 对称撤销订阅和注册，取消并清理卡带自有任务、释放自有资源，支持部分启动失败和重复调用。
2. **收到玩家回复**：`chat.before_llm` 是纯通知，仅含 `character_id`、`session_umo`、`persona_mode`、`is_face_to_face` 四个必填字段及可选 `location_id`、`trace_id`，不含 Prompt 或私密记忆。将对应角色尚未回复的主动记录 `proactive_logs.answered` 置 `1`，清零该角色连续未回复计数；不影响其他角色、不退还已用配额。通过内核更新现实墙钟 `last_player_activity_at_iso` 并重新排程，立即退出低功耗巡航，不解除暂停。
3. **导演请求与绑定选择**：`world.proactive.requested` 必填 `character_id`、`event_id`、`reason`、`urgency`、`dry_run`、`trace_id`；可选 `suggest_image`、`image_scene_hint`、`target_binding_index`。读取最新角色档案，休眠或无合格绑定不发。显式索引按原始数组零基索引选取，不合格则跳过并记原因，不改投；未指定优先启用且可发送的 `is_primary=True` 绑定，否则选数组中首个合格项（启用、注册通道具备发送能力且目标配置完整）。本次图文与回写锁定同一绑定，在每次 `send_text(binding, text)` 显式传入该绑定，不在适配器缓存角色密钥。
4. **现实节流**：用 `+08:00` 现实墙钟校验勿扰（含跨午夜）与冷却；日配额全员共享，冷却和连续未回复上限按角色独立。游戏倍速/暂停不改变这些口径。正式发送决定写 `proactive_logs(kind="text")` 和脱敏结构化日志，记录 `sent/skipped/failed`、中文理由与摘要、`sent_at_iso`、`wall_date` 和 `trace_id`。纯只读演练不发、不回写、不落盘、不发布正式业务事件；仍可查询历史 `dry_run` 记录，不计配额。
5. **分段与成对回写（P0-2）**：actor 按当前关系阶段生成角色文本，拆 2～3 条，间隔 1～3 秒。调用宿主注入回调，用锁定绑定的 `bound_session_umo` 查 `get_curr_conversation_id(umo)`，无会话先 `new_conversation(umo)`，再统一用 `add_message_pair`：`user` 写轻量 `[系统情境：索拉里斯加密终端收到来自{character_name}的新联络]`，`assistant` 按原顺序合并所有实际送达的片段为 **一条完整角色文本**。部分送达仅回写已达片段、按一次主动联系计量，在 `proactive_logs` 留脱敏失败详情；全部失败不回写。序幕同一协议；禁止 `append_message()` 或单条裸写。
6. **先文后图**：有文字实际送达且 `suggest_image=True` 才发布 `world.media.requested`。必填 `character_id`、`event_id`、`media_type="image"`、`scene_hint`、`dry_run`、`trace_id`，可选 `caption_hint`；文字触发的配图必须随事件带本次 `channel_type`、`target_binding_index` 及 `target_binding_ref={channel_type, bot_uid, target_id, bound_session_umo}`，不传 `api_key`。M5.3 仅向同一绑定发送；失败/跳过/演练不发布真实媒体请求，不直接导入视觉卡带。
7. **记录与配额 RouteSpec**：声明 `route_namespace="proactive"`，以 [API 契约](../../../arch/03_API_CONTRACT.md) 为准：
   - `GET console/mod/proactive/logs`：`DeliveryLogQuery={character_id?, status?, wall_date?, page?, page_size?}`，默认第 1 页每页 20 条（`page_size` 范围 `1..100`），`wall_date` 为现实自然日，其他筛选省略即不限制。返回 `{items: ProactiveLog[], total: int}`，按 `sent_at_iso`、`id` 降序。`ProactiveLog` 含 `id`、`character_id`、`event_id`、`kind`（`text` 或 `image`）、`status`（`sent/skipped/dry_run/failed`）、`reason`、`summary`、`sent_at_iso`、`wall_date`、`is_dry_run`、`answered`、`trace_id`，布尔值不传 SQL 0/1，未关联事件或链路为空字符串。理由用中文、摘要脱敏；未送达的 `sent_at_iso` 是尝试或决策时间。非法筛选、日期、分页返回 `400 INVALID_REQUEST`。
   - `GET console/mod/proactive/quota`：无 Query，返回 `{quiet_hours_active, text_used, text_limit, image_used, image_limit, characters: [{character_id, consecutive_unreplied, unreplied_limit, cooldown_remaining_minutes, next_allowed_at_iso}]}`。用量仅计当日真实送达，`characters` 仅含有当前启用绑定的主角色；冷却剩余向上取整且不小于 0。`next_allowed_at_iso` 是预估最早时间，当前可发则为当前时间，达未回复上限须等回信则为 `null`。无专用错误码，适用卡带停用与统一 `500` 规则。

## 5. DoD 清单

- [ ] 两角色离线验证勿扰、现实日切、全局上限、独立冷却/未回复停发；收到六字段纯通知后只清零对应角色，立即刷新活跃时间并恢复基础心跳，暂停不被解除；验证日志脱敏，纯只读演练不产生新日志或扣配额。
- [ ] 核对显式索引、启用主绑定、首个合格绑定及无效索引不回退；分段间隔、会话缺失创建、全成功/部分送达/全失败的回写与计量正确。只允许 `add_message_pair`，部分失败留原因；文字实际送达才以非密钥标识锁定同会话触发配图。
- [ ] 核对 `logs` 同含文本/图片、分页/过滤/错误及 `quota` 精确键名与真实送达口径；模块可独立加载、无兄弟卡带 `import`，部分启动后与重复 `teardown()` 均无订阅、注册或自有任务残留。按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证；是否将 `tests/test_m5_bridges.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M5`；Labels `module:m5`、`submodule:proactive-messenger`。PR 独立列出限流和事件串联实证，建议在对话桥接后、视觉前合并；不含凭据，未经用户审阅确认不推送。
