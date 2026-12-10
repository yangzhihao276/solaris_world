# M5 · 对话反哺、主动联系与 NAI 生图

## 1. 元信息

| 项 | 说明 |
|---|---|
| 编号 / 层级 / 阶段 | M5 / Layer 2 可插拔卡带 / 阶段 3 |
| 前置验收 | [M1 微内核地基](../01-kernel-core/README.md)与 [M2 运行底座](../02-kernel-runtime/README.md) |
| 并行性 | 可与 [M3 世界内容](../03-world-content/README.md)、[M4 世界导演](../04-world-director/README.md)并行；M5 三张卡带可三路并行，严禁互相 `import` |
| 后续集成 | [M6 控制台](../06-world-console-ui/README.md)按契约读取日志、查询和保存待办；[M7 总装](../07-assembly-and-deploy/README.md)接 AstrBot 钩子与真实回调 |
| GitHub | 建议 Milestone `v2.0 / M5`；Labels `module:m5`、`layer:2`、`backend` |
| 导航 | [模块任务总索引](../README.md) |

## 2. 模块定位与红线

- 私聊卡带提供隔离上下文与闲置反哺；主动卡带控制发送节奏；视觉卡带提供可失败降级的配图。三者只依赖内核契约，通过 `EventBus`、`Registry` 与注入回调协作，不能横向调用其他卡带。
- `mod_chat_bridge` 在 `setup()` 向 `kernel/registry.py` 注册 `PromptInterceptor`（默认 `priority=100`），在 `teardown()` 注销。M7 命中启用绑定后先执行拦截链并写回 Prompt，再发布一次纯通知 `chat.before_llm`，只含 `character_id`、`session_umo`、`persona_mode`、`is_face_to_face`、`location_id`、`trace_id` 六项（后两项按数据契约可选）。事件不携带 Prompt 或私密记忆，也不接受订阅者回填。`mod_proactive` 据此清零该角色的未回复计数，并刷新 `last_player_activity_at_iso` 以立即退出低功耗巡航（不解除暂停）。
- `takeover` 的前置注入块首尾均声明忽略宿主默认通用助手设定、严格扮演当前角色，并保留且参考下文长期记忆插件追加的历史事实；`append` 只追加世界状态卡。私聊 L3 仅选本人亲历或公开里程碑，优先近期且相关，默认至多 15 条、约 1500 字符，先到先停。
- 闲置反哺在 `module_kv` 以 `namespace="mod_chat_bridge"`、`key="idle_watermark:{character_id}:{session_umo}"` 保存 `last_message_count`、`last_message_hash`、`last_summarized_at_iso` 及宿主提供的 `conversation_id`。同一宿主会话只消费水位之后的完整问答，同一绑定下 `/new` 换 CID 或重建历史后从头消费新历史，排除 `[系统情境：...]` 锚点对。无有效玩家新增（如仅寒暄、有效字符不足 8 且无明确约定关键词）只推进水位线，不调 LLM；有新增时反哺与水位线同事务提交，失败不推进，读档不重放已消费消息。
- 角色差异由档案与配置驱动；不硬编码角色 ID、宿主路径或通道凭据。勿扰、日配额、冷却与闲置倒计时用现实墙钟（+08:00）；演练不向手机发送且不写入正式会话。关系用内核原子入口，通道无状态，日志与 API 必须脱敏。
- 暴露给 M6 的文本一律视为不可信；联调按 M6 的 `textContent` / `escapeHtml()`、三视口、浅深双主题与 60fps 规范验收。实现用详细中文注释解释隔离、时钟、发送与数据库边界，不为凑行数牺牲可读性。

## 3. 子模块树与分派策略

| 子模块 | 交付与分派 | 契约衔接 |
|---|---|---|
| [M5.1 对话桥接](./01-chat-bridge/README.md) | Prompt 拦截器、闲置反哺和待办路由 | 通过 Registry 把拦截器交给 M7；与 M5.2 只经标准事件交换信息 |
| [M5.2 主动联系](./02-proactive-messenger/README.md) | 每角色限频、分段发送、上下文回写、记录与配额 | 订阅玩家发言与导演请求；文字实际送达后发布携带已锁定绑定的媒体事件 |
| [M5.3 NAI 视觉](./03-visual-nai/README.md) | 媒体适配器、只读标签库、配图与日志查询 | 订阅媒体事件；用注入 NAI/上下文回调及 Registry 通道 |

## 4. 必读参考材料

[协作规范](../../../AGENTS.md)优先；读 [总架构](../../arch/01_ARCHITECTURE.md)第六节（实查接线）、[数据契约](../../arch/02_DATA_CONTRACT.md)的双时钟、关系、记忆与事件、[API 契约](../../arch/03_API_CONTRACT.md)的命名空间与脱敏、[UI 规范](../../arch/04_UI_SPEC.md)的相关消费场景，以及 [会话手册](../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

| 相对本文件目标路径 | 仓库根路径 |
|---|---|
| `../../../kernel/models.py`、`../../../kernel/contracts.py`、`../../../kernel/database.py` | `kernel/models.py`、`kernel/contracts.py`、`kernel/database.py` |
| `../../../kernel/event_bus.py`、`../../../kernel/registry.py`、`../../../kernel/logger.py` | `kernel/event_bus.py`、`kernel/registry.py`、`kernel/logger.py` |
| `../../../kernel/clock.py`、`../../../kernel/llm_router.py`、`../../../kernel/channels/vocechat_dm.py` | `kernel/clock.py`、`kernel/llm_router.py`、`kernel/channels/vocechat_dm.py` |
| `../../../modules/base.py` | `modules/base.py` |
| `../../../modules/mod_chat_bridge.py`、`../../../modules/mod_proactive.py`、`../../../modules/mod_visual_nai.py` | `modules/mod_chat_bridge.py`、`modules/mod_proactive.py`、`modules/mod_visual_nai.py` |
| `../../../main.py`（M7 负责） | `main.py` |
| `../../../tests/test_m5_bridges.py`（入库待确认） | `tests/test_m5_bridges.py` |

## 5. 主线程统筹编排提示词

```text
先核验 M1、M2 验收状态。按 AGENTS.md 通过 T3 delegate_task 向 claudeAgent 派发 M5.1～M5.3，明确各自可读契约、独占写入文件、验收用例；三路并行但卡带不得互相 import。先对齐纯通知事件、Registry 拦截链、发送/成对回写回调、时钟和路由，再各自以离线 Mock 验证。安排先文后图与玩家回复清零的跨卡带联验；main.py 接线交 M7，不抢写。仅由主线程在收齐子代理的路径、实证与未验证项后做只读验收；未经用户审阅确认不推送、不开实机发送。
```

## 6. 汇总验收标准与 PR 合并顺序

- [ ] 三卡带独立装载、无任何横向 `import`；两角色的近 6 条亲历记忆、近 3 篇私密日记互不串读，公开事件/里程碑依可见性规则过滤。
- [ ] 验证 `setup()` 注册、`teardown()` 注销拦截器；`takeover` 首尾均有覆盖声明且保留长期记忆，`append` 仅追加状态卡。L3 在软预算内；同地点/异地语境正确，未绑定和停用会话不改 Prompt、不广播；先写回 Prompt，再发六字段通知。
- [ ] 用默认 10 分钟、防抖与多轮问答验证增量反哺：重复通知和读档不重复消费，锚点对及无效新增不调模型，失败不推进。关系通过复合入口复用内核原子逻辑（`角色 → player`、`[-8,+8]`、最多变一档、只广播一次）；核对 `GET console/mod/chat_bridge/todos` 与 `POST console/mod/chat_bridge/todo/save` 的精确 DTO。
- [ ] 以两个角色验证现实勿扰、现实自然日全局上限、独立冷却和未回复停发互不连坐；模拟玩家发言，`chat.before_llm` 只清零发言对应角色并刷新活跃时间。验证发送、跳过、失败与旧演练日志可区分，纯只读演练不写新记录。
- [ ] 验证 2～3 段间隔 1～3 秒，图文锁定同一目标绑定；仅将实际送达片段合为一条角色文本，缺失会话先创建，再经 `add_message_pair` 与 `[系统情境：...]` 锚点成对回写；全部失败不回写，发图仅真实送达后回写。演练只预览、不发手机；Danbooru 缓存只读，NAI 缺失、签名变更或失败可降级纯文字；三卡带卸载后无注册、订阅或自有资源残留。
- [ ] 验证 `proactive/logs`、`proactive/quota`、`visual_nai/logs` 的查询、分页（日志）、现实日配额与脱敏口径。脱离 AstrBot 用 Mock 全量运行。按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，记录命令、观测结果及失败输出；是否将 `tests/test_m5_bridges.py` 入库由用户明确确认。

建议先合 M1 → M2，再按 M5.1 → M5.2 → M5.3 依事件流顺序审阅/合并（实现可并行），全部离线联验后交 M7。PR 说明应列文件、契约、实测与建议合并顺序，不带内部审阅稿、凭据；未经用户审阅确认不推送。
