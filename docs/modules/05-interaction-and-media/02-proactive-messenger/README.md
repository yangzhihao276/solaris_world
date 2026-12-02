# M5.2 · 主动联系与发送节奏

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 2 / 阶段 3 |
| 所属 | [M5 对话与媒体](../README.md) · [任务总索引](../../README.md) |
| 前置 | [事件总线与注册表](../../01-kernel-core/02-event-bus-and-registry/README.md)、[数据库](../../01-kernel-core/06-database-and-snapshots/README.md)、[双时钟](../../02-kernel-runtime/01-clock-and-weather/README.md)、[模型路由](../../02-kernel-runtime/02-llm-router/README.md)、[无状态通道](../../02-kernel-runtime/03-channel-adapters/README.md) |
| 并行与交接 | 与 [M5.1 对话](../01-chat-bridge/README.md)、[M5.3 视觉](../03-visual-nai/README.md)并行；只通过事件衔接；[M7 薄壳](../../07-assembly-and-deploy/01-plugin-shell-and-api/README.md)注入 AstrBot 上下文回写 |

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

1. **收到玩家回复**：订阅 `EventNames.CHAT_BEFORE_LLM`（`chat.before_llm`），将该 `character_id` 下未回复的主动记录 `proactive_logs.answered` 置 `1`，清零该角色的连续未回复计数；不影响其他角色，清零不退还当天已发送配额。
2. **接收导演请求**：订阅 `EventNames.WORLD_PROACTIVE_REQUESTED`（`world.proactive.requested`），必填 `character_id`、`event_id`、`reason`、`urgency`、`dry_run`、`trace_id`，可选 `suggest_image`、`image_scene_hint`。查最新角色档案与启用绑定；`dormant` 或无启用绑定不发。演练模式受调试门禁约束，消费者遵守请求 `dry_run`，只预览、不发手机、不回写正式会话。
3. **现实节流**：按 +08:00 现实墙钟计算勿扰（含跨午夜）和 `proactive_cooldown_minutes`，按现实自然日计算全员共享 `max_proactive_per_day`，冷却与 `max_unanswered_proactive` 分别按 `character_id` 计算。时间倍速或暂停不能改变上述口径。每次发送决定（`sent` / `skipped` / `dry_run` / `failed`）写 `proactive_logs(kind="text")` 和脱敏结构化日志，记录理由、摘要、`sent_at_iso`、`wall_date` 与追踪标识；实际送达、预览与失败须能区分，不能把演练当成功发送计数。
4. **分段与回写**：actor 模型按当前五档关系守则生成短句，拆 2～3 条，间隔 1～3 秒。按 `channel_type` 从 Registry 取无状态 `ChannelAdapter`，每次显式传入最新 `binding`，不缓存角色密钥。成功发送后交注入回调回写对应 `bound_session_umo`；先 `get_curr_conversation_id(umo)`，无会话则 `new_conversation(umo)`，再用 `conversation_store` 写 `assistant` 消息。禁止使用硬编码 `role="user"` 的 `conversation_mgr.append_message()`。
5. **先文后图**：文字发送成功且 `suggest_image=True` 后，才发布 `EventNames.WORLD_MEDIA_REQUESTED`；演练文字预览成功可发布 `dry_run=True` 的媒体预览，不发真实图片。事件必填 `character_id`、`event_id`、`media_type="image"`、`scene_hint`、`dry_run`、`trace_id`；可选 `channel_type`、`caption_hint`。失败/跳过不触发真实生图，不导入视觉卡带。
6. **记录接口**：声明 `route_namespace="proactive"`；`web_routes()` 返回 `RouteSpec`：`GET console/mod/proactive/logs` 按 `character_id`、`status`、`wall_date`、`page`、`page_size` 查询文字日志，返回 `{items, total}`；`GET console/mod/proactive/quota` 返回现实当日全局文字/图片用量以及各主角色冷却剩余分钟和连续未回复次数，供 [编年史面板](../../06-world-console-ui/03-panel-chronicle/README.md)消费。

## 5. DoD 清单

- [ ] 两角色离线验证勿扰、现实日切、全局上限、独立冷却/未回复停发；收到 `chat.before_llm` 后只清零对应角色，停发角色可恢复；四类决定均有脱敏日志。
- [ ] 段数、间隔、身份及缺失会话创建均验证；只以 `assistant` 回写；文字成功才排真实配图，演练只发预览事件且没有实际发送或正式回写。
- [ ] `logs` 分页/过滤与 `quota` 结果符合真实发送口径；模块可独立加载且无兄弟卡带 `import`。按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证；是否将 `tests/test_m5_bridges.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M5`；Labels `module:m5`、`submodule:proactive-messenger`。PR 独立列出限流和事件串联实证，建议在对话桥接后、视觉前合并；不含凭据，未经用户审阅确认不推送。
