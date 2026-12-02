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
- `chat.before_llm` 顺序固定：`main.py` 在 `on_llm_request` 拦截匹配**启用绑定**的会话后，先调用 `mod_chat_bridge` 的注入/构建接口生成角色隔离的 `character_memory_digest`，写回 `system_prompt`（`takeover` 前置完整人设且保留 `livingmemory` 等追加区块），再以 `character_id`、`session_umo`、`persona_mode`、`is_face_to_face`、`character_memory_digest` 五个必填字段发布 `EventNames.CHAT_BEFORE_LLM`。`mod_proactive` 据此清零该角色未回复计数，其他扩展可订阅；不依赖总线回填 prompt。
- 角色差异由档案与配置驱动；不硬编码角色 ID、宿主路径或通道凭据。勿扰、日配额、冷却与闲置倒计时用现实墙钟（+08:00）；演练不向手机发送且不写入正式会话。关系用内核原子入口，通道无状态，日志与 API 必须脱敏。
- 暴露给 M6 的文本一律视为不可信；联调按 M6 的 `textContent` / `escapeHtml()`、三视口、浅深双主题与 60fps 规范验收。实现用详细中文注释解释隔离、时钟、发送与数据库边界，不为凑行数牺牲可读性。

## 3. 子模块树与分派策略

| 子模块 | 交付与分派 | 契约衔接 |
|---|---|---|
| [M5.1 对话桥接](./01-chat-bridge/README.md) | 会话匹配、Prompt 构建接口、闲置反哺和待办路由 | 为 M7 提供注入接口；与 M5.2 只经标准事件交换信息 |
| [M5.2 主动联系](./02-proactive-messenger/README.md) | 每角色限频、分段发送、上下文回写、记录与配额 | 订阅玩家发言与导演请求；先文字后发布媒体事件 |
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
先核验 M1、M2 验收状态。按 AGENTS.md 通过 T3 delegate_task 向 claudeAgent 派发 M5.1～M5.3，明确各自可读契约、独占写入文件、验收用例；三路并行但卡带不得互相 import。先对齐必填事件、注入/发送/上下文回调、时钟和路由，再各自以离线 Mock 验证。安排先文后图与玩家回复清零的跨卡带联验；main.py 接线交 M7，不抢写。仅由主线程在收齐子代理的路径、实证与未验证项后做只读验收；未经用户审阅确认不推送、不开实机发送。
```

## 6. 汇总验收标准与 PR 合并顺序

- [ ] 三卡带独立装载、无任何横向 `import`；两角色的近 6 条亲历记忆、近 3 篇私密日记互不串读，公开事件/里程碑依可见性规则过滤。
- [ ] `takeover` 保留长期记忆区块，`append` 保留原人格；同地点/异地语境正确，未绑定和已停用会话不改 prompt、不广播；写回 Prompt 在完整 `chat.before_llm` 广播之前。
- [ ] 用默认 10 分钟闲置、防抖与多轮问答验证承诺待办和情绪反哺；关系仅走 `apply_relation_delta` 按 `角色 → player` 写入，数值 `[-8,+8]`、最多变一档、只广播一次；验证待办查询及新增/完成/取消。
- [ ] 以两个角色验证现实勿扰、现实自然日全局上限、独立冷却和未回复停发互不连坐；模拟玩家发言，`chat.before_llm` 只清零发言对应角色。记录发送/跳过/演练/失败。
- [ ] 验证 2～3 段间隔 1～3 秒、按当前 binding 发送、缺失会话先创建且正确 `assistant` 回写；文字成功才触发真实配图，演练只预览、不发手机；发图成功有上下文锚点，Danbooru 路径可跨平台推导且只读，NAI 不可用/失败时降级纯文字。
- [ ] 验证 `proactive/logs`、`proactive/quota`、`visual_nai/logs` 的查询、分页（日志）、现实日配额与脱敏口径。脱离 AstrBot 用 Mock 全量运行。按 CPU 和可用内存动态调整并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，记录命令、观测结果及失败输出；是否将 `tests/test_m5_bridges.py` 入库由用户明确确认。

建议先合 M1 → M2，再按 M5.1 → M5.2 → M5.3 依事件流顺序审阅/合并（实现可并行），全部离线联验后交 M7。PR 说明应列文件、契约、实测与建议合并顺序，不带内部审阅稿、凭据；未经用户审阅确认不推送。
