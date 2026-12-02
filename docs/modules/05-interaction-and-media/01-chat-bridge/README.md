# M5.1 · 对话桥接与闲置反哺

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 2 / 阶段 3 |
| 所属 | [M5 对话与媒体](../README.md) · [任务总索引](../../README.md) |
| 前置 | [模型与契约](../../01-kernel-core/01-models-and-contracts/README.md)、[数据库](../../01-kernel-core/06-database-and-snapshots/README.md)、[模型路由](../../02-kernel-runtime/02-llm-router/README.md) |
| 并行与交接 | 与 [M5.2 主动联系](../02-proactive-messenger/README.md)、[M5.3 视觉](../03-visual-nai/README.md)并行；[M7 薄壳](../../07-assembly-and-deploy/01-plugin-shell-and-api/README.md)负责真实钩子与闲置计时器接线 |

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
负责实现 mod_chat_bridge；可读 M1/M2 公共契约，禁止修改兄弟卡带和 main.py。交付会话有效绑定筛选、独立的 Prompt 构建/注入接口、闲置反哺及待办 RouteSpec。明确向 M7 交接先写 prompt、再发完整事件的调用顺序。使用数据驱动与详细中文注释，以两角色 Mock 验证记忆隔离、人格模式、现场感知和原子关系写入；返回命令、结果和待集成事项，不默认创建测试文件或推送。
```

## 4. 详细功能规格与防踩坑红线

1. **会话范围与注入闭环**：仅对匹配 `enabled=True`、非空 `bound_session_umo` 的角色绑定生效，不改未绑定会话、原有 Bot 与 QQ。`main.py` 在 `on_llm_request` 匹配启用绑定后，先调用 `mod_chat_bridge` 的注入/构建接口，生成角色隔离的 `character_memory_digest` 并写回 `system_prompt`；`takeover` 前置人设并保留 `astrbot_plugin_livingmemory`（长期记忆插件）等追加区块。写回后发布 `EventNames.CHAT_BEFORE_LLM`（`chat.before_llm`），必填 `character_id: str`、`session_umo: str`、`persona_mode: Literal["takeover","append"]`、`is_face_to_face: bool`、`character_memory_digest: str`，可选 `location_id`、`trace_id`；通知 `mod_proactive` 清零该角色未回复计数及其他订阅卡带。若桥接也订阅此事件，只作通知用途，不在广播后补摘要、重复注入或依赖事件返回值。
2. **隔离记忆**：`database.query_character_visible_events(char_id, limit=6)` 仅查该角色近 6 条亲历事件以及所在大区公开大事件；`database.query_character_diaries(char_id, limit=3)` 仅查该角色本人近 3 篇私密日记。公开日结近 7 天不混入私人日记；长记忆仅纳入本人亲历或公开的里程碑。禁止把其他角色的非公开事件、私密日记与凭据混入摘要。
3. **人设与场景**：默认 `takeover` 前置完整角色人设、当前世界状态、隔离记忆、五档关系发言守则、角色独立立场，不能清空 `system_prompt`；`append` 保留原人格，仅追加世界状态卡与隔离记忆。比较玩家和角色位置：同地写「此刻正面对面待在【某地】」，异地写「通过索拉里斯加密终端远程联络」。角色可拒绝或协商；不得替玩家说话、移动或承诺。
4. **闲置反哺**：M7 薄壳按现实墙钟防抖，`chat_idle_summary_minutes` 默认 10，新消息重置；从当前匹配会话读取含玩家发言与角色回复的完整多轮问答后发布 `EventNames.CHAT_IDLE_SUMMARY`（`chat.idle_summary`），必填 `character_id`、`session_umo`、`messages`、`trace_id`，可选 `idle_minutes`。本卡带订阅并提取玩家实际作出的约定、情绪与关系变化。关系只调用 `database.apply_relation_delta(character_id, PLAYER_ID, ..., source_module="mod_chat_bridge")`，由数据库集中限幅 `[-8,+8]`、最多变 1 档及广播一次 `relation.changed`；禁止直接 `UPDATE relations` 和应用层重复限幅。
5. **路由**：声明 `route_namespace="chat_bridge"`，由 `web_routes()` 返回 `RouteSpec`：`GET console/mod/chat_bridge/todos` 支持 `character_id`、`status` 筛选；`POST console/mod/chat_bridge/todo/save` 处理新增、完成、取消。保存路径是单数 `todo/save`，以 API 契约为准。

## 5. DoD 清单

- [ ] 两个不同角色会话验证记忆与日记隔离、未启用绑定或无绑定不注入；`takeover` 保留长期记忆块，`append` 保留原人格；面对面和异地各有一例。
- [ ] 伪钩子验证先写回 `system_prompt`、再发五字段事件；订阅方只清零该角色的日志未回复计数。
- [ ] 模拟默认闲置、防抖与完整问答；待办只采纳玩家确实作出的承诺，验证 `角色 → player` 原子写入、单次限幅/档位/一次事件，以及两条待办路由。
- [ ] 脱离 AstrBot 通过 Mock 验证且无需兄弟卡带导入。按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证；是否将 `tests/test_m5_bridges.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M5`；Labels `module:m5`、`submodule:chat-bridge`。PR 只覆盖本卡带，列出回调、路由与隔离实证，M1/M2 验收后可先于其余 M5 卡带合并；未经用户审阅确认不推送。
