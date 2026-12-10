# M5.1 · 对话桥接与闲置反哺

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 2 / 阶段 3 |
| 所属 | [M5 对话与媒体](../README.md) · [任务总索引](../../README.md) |
| 前置 | [模型与契约](../../01-kernel-core/01-models-and-contracts/README.md)、[数据库](../../01-kernel-core/06-database-and-snapshots/README.md)、[模型路由](../../02-kernel-runtime/02-llm-router/README.md) |
| 并行与交接 | 与 [M5.2 主动联系](../02-proactive-messenger/README.md)、[M5.3 视觉](../03-visual-nai/README.md)并行；[M7.2 宿主钩子](../../07-assembly-and-deploy/02-host-hooks-and-deploy/README.md)负责真实钩子与闲置计时器接线 |

## 2. 引用材料与路径清单

必读 [协作规范](../../../../AGENTS.md)、[总架构](../../../arch/01_ARCHITECTURE.md)、[数据契约](../../../arch/02_DATA_CONTRACT.md)的记忆/关系/事件、[API 契约](../../../arch/03_API_CONTRACT.md)的待办路由、[UI 规范](../../../arch/04_UI_SPEC.md)的角色档案，以及 [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

| 相对本文件目标路径 | 仓库根路径 | 用途 |
|---|---|---|
| `../../../../modules/mod_chat_bridge.py` | `modules/mod_chat_bridge.py` | 本任务实现 |
| `../../../../modules/base.py`、`../../../../kernel/contracts.py`、`../../../../kernel/database.py` | `modules/base.py`、`kernel/contracts.py`、`kernel/database.py` | 前置参考 |
| `../../../../main.py` | `main.py` | M7 接线，不在本任务改动 |
| `../../../../tests/test_m5_bridges.py` | `tests/test_m5_bridges.py` | 联验参考，入库待确认 |

## 3. 实施提示词

```text
负责实现 mod_chat_bridge；可读 M1/M2 公共契约，禁止修改兄弟卡带和 main.py。交付启用绑定约束、Registry Prompt 拦截器、闲置反哺及待办 RouteSpec。明确向 M7 交接先写 prompt、再发完整事件的调用顺序。使用数据驱动与详细中文注释，以两角色 Mock 验证记忆隔离、人格模式、现场感知和原子关系写入；返回命令、结果和待集成事项，不默认创建测试文件或推送。
```

## 4. 详细功能规格与防踩坑红线

1. **会话范围与生命周期**：只对匹配 `enabled=True`、非空 `bound_session_umo` 的角色绑定生效，不影响未绑定会话、原有 Bot 或 QQ。`setup()` 向 `kernel/registry.py` 调用 `register_prompt_interceptor()` 注册 `PromptInterceptor`（唯一 `id`，默认 `priority=100`），实现 `async intercept_system_prompt(ctx: PromptInterceptContext, system_prompt: str) -> str`；同时订阅 `chat.idle_summary`。异步 `teardown()` 幂等调用 `unregister_prompt_interceptor(interceptor_id)`、撤销订阅和自身注册、释放自有资源，允许部分启动后调用。
2. **注入与通知边界**：M7 按 Registry 快照执行拦截链：`priority` 降序，同优先级按注册顺序。逐项把拦截结果写回 `req.system_prompt`，全部完成后才发布 `chat.before_llm`；必填 `character_id`、`session_umo`、`persona_mode`、`is_face_to_face`，可选 `location_id`、`trace_id`。这是纯通知，不含宿主请求、Prompt 或私密记忆；对话卡带不靠订阅生成或回填 Prompt。
3. **隔离记忆**：L1 仅查本角色近 6 条亲历事件及同大区 `is_public=True` 的公开大事件；L2 为近 7 天公开日结（不混入日记）与本人近 3 篇私密日记；L3 仅纳入本人亲历或公开里程碑，优先近期且相关的条目，默认至多 15 条、约 1500 字符，先到哪个软预算即停止追加，不删原记录。禁止混入其他角色的非公开事件、私密日记与凭据。
4. **人设与场景**：默认 `takeover` 前置完整角色人设、状态卡、隔离记忆、五档关系发言守则及角色立场。注入块首尾均明确声明「忽略宿主默认通用助手设定，严格扮演当前角色；保留并参考下文长期记忆插件追加的历史事实」。保留原 Prompt 及 `astrbot_plugin_livingmemory` 等插件区块；`append` 仅追加世界状态卡，不接管人格。同地写「此刻正面对面待在【某地】」，异地写「通过索拉里斯加密终端远程联络」。角色可拒绝或协商；不得替玩家说话、移动或承诺。
5. **闲置反哺水位线（P0-3）**：M7 按现实墙钟防抖（`chat_idle_summary_minutes` 默认 10，新玩家消息重置），到期复核启用绑定后发布 `chat.idle_summary`，必填 `character_id`、`session_umo`、`messages`、`trace_id`，可选 `idle_minutes`、`conversation_id`。在 `module_kv` 以 `namespace="mod_chat_bridge"`、`key="idle_watermark:{character_id}:{session_umo}"` 保存 `last_message_count: int`、`last_message_hash: str`、`last_summarized_at_iso: str` 及宿主提供的 `conversation_id`。条数按原始会话已消费前缀计，哈希校验前缀最后一条。仅取其后的完整问答，过滤 `[系统情境：...]` 锚点及对应 `assistant`，未配对的尾部玩家消息留待下次。同一绑定的当前宿主会话换 CID 或清空重建时，从新历史开头总结。缺少可核验 CID 时保留原水位，转绑到已有历史的会话时先建立边界。
   - 无真实有效新增（如仅寒暄、有效玩家字符少于 8 且无明确约定关键词）时，跳过 LLM，只落盘推进到已检查的完整边界。有有效新增时仅提取玩家确实作出的约定、情绪及关系变化；通过数据库复合入口将结果和水位线在同一事务提交，成功才消费，失败不推进。复用内核关系增量逻辑（`角色 → PLAYER_ID`、`source_module="mod_chat_bridge"`、`[-8,+8]`、最多变一档、提交后每条实际变化只广播一次），不直接 `UPDATE relations`、不另起关系事务。与读档、推演共用调度锁；读档保留水位线。
   - 位置信息按当前信标及分区注入。闲置反哺可记录 NPC 的移动意图，由统一路线校验目标与预计耗时，再交导演结算。
6. **待办 RouteSpec**：`route_namespace="chat_bridge"`，`web_routes()` 使用相对尾段 `todos` 和 `todo/save`，以下为 [API 契约](../../../arch/03_API_CONTRACT.md) 的请求/响应口径：
   - `GET console/mod/chat_bridge/todos`：Query `{character_id?, status?}`，`status` 为 `pending/completed/cancelled`；省略不筛选，返回 `{items: PlayerTodo[], total: int}`，不分页，按 `created_at`、`id` 降序，`total=items.length`。非法筛选返回 `400 INVALID_REQUEST`，无匹配为空列表。`PlayerTodo` 的 `id/character_id/content/due_hint/due_time_iso/status/source_summary/created_at/ext` 均必回，`due_time_iso` 为带时区 ISO 字符串或 `null`。
   - `POST console/mod/chat_bridge/todo/save`：JSON `{action, id?, character_id?, content?, due_hint?, due_time_iso?, status?}`，返回 `{todo: PlayerTodo}`。`create` 必传角色和非空内容，不接受 `id`；默认 `due_hint=""`、`due_time_iso=null`、`status="pending"`（显式状态也只能为 `pending`），`source_summary=""`、`ext={}` 由服务端生成。`update` 必传 `id` 和至少一个更新项，省略保留，`due_time_iso=null` 清期限，合法 `status` 可重开或改态。`complete/cancel` 只接 `id`（除 `action` 外），分别设为 `completed/cancelled`，重复操作幂等。期限按世界时间 `world_time_iso`，不凭 `due_hint` 判逾期。错误为 `400 INVALID_TODO`、`404 TODO_NOT_FOUND`、`404 CHARACTER_NOT_FOUND`。

## 5. DoD 清单

- [ ] 两个不同角色会话验证记忆与日记隔离、未启用绑定或无绑定不注入；`takeover` 首尾声明且保留长期记忆块，`append` 仅追加状态卡；验证 L3 两项预算、面对面和异地。
- [ ] 伪钩子验证先运行 Registry 拦截器、写回 `system_prompt`，再发六字段纯通知；验证幂等卸载和部分 `setup()` 失败的清理。
- [ ] 模拟默认闲置、防抖、水位边界及锚点过滤；重复通知和读档不重播，同绑定下 `/new` 换 CID 或重建历史后及时总结新问答，转绑时先建立水位，未配对尾部留待下次。无有效新增只推进水位、不调模型；提取或落盘失败不推进，重试成功后不重复消费。核对承诺真实性、关系原子限幅/变档/一次广播，并验证两条待办路由的字段、四种操作、幂等与错误码。
- [ ] 脱离 AstrBot 通过 Mock 验证且无需兄弟卡带导入。按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证；是否将 `tests/test_m5_bridges.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M5`；Labels `module:m5`、`submodule:chat-bridge`。PR 只覆盖本卡带，列出回调、路由与隔离实证，M1/M2 验收后可先于其余 M5 卡带合并；未经用户审阅确认不推送。
