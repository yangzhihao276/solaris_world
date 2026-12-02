# M1.2 · 异步事件总线与统一注册表

## 1. 子模块元信息

| 项目 | 内容 |
|---|---|
| ID / 所属 | M1.2 · [M1 微内核地基](../README.md) |
| 架构层 | Layer 1 微内核 |
| 前置子模块 | [M1.1 模型与契约](../01-models-and-contracts/README.md)；实装日志在集成时对接 [M1.3](../03-logger/README.md) |
| 并行属性 | 契约定稿后可与 M1.3、M1.4 并行；提前约定日志注入点 |
| 建议 GitHub Issue / Labels / 分支 | `M1.2 实现异步事件总线和动态注册表` / `module:m1`、`area:event-bus` / `feat/m1-event-bus-registry` |

## 2. 引用材料与路径清单

- [AGENTS.md](../../../../AGENTS.md)；[总架构](../../../arch/01_ARCHITECTURE.md)第二～四节：事件、扩展插槽、分层。
- [数据契约](../../../arch/02_DATA_CONTRACT.md)第三节、第五节：声明、载荷与 Protocol；[API 契约](../../../arch/03_API_CONTRACT.md)第二节：Manifest。
- [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则；[M6 外壳](../../06-world-console-ui/01-theme-and-shell/README.md)与 [M6 设置面板](../../06-world-console-ui/06-panel-settings-and-debug/README.md)是消费方。

| 前置依赖代码（只读） | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 事件、扩展、路由协议 | `../../../../kernel/contracts.py` | `kernel/contracts.py` |
| 面板/设置模型 | `../../../../kernel/models.py` | `kernel/models.py` |
| 卡带基类 | `../../../../modules/base.py` | `modules/base.py` |
| 日志（集成时） | `../../../../kernel/logger.py` | `kernel/logger.py` |

| 允许实现目标 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 异步总线 | `../../../../kernel/event_bus.py` | `kernel/event_bus.py` |
| 注册表 | `../../../../kernel/registry.py` | `kernel/registry.py` |
| 共享离线回归（需用户确认且指定负责人） | `../../../../tests/test_m1_kernel.py` | `tests/test_m1_kernel.py` |

## 3. 实施提示词

```text
实施 M1.2，优先遵循 AGENTS.md，读 docs/arch/01 第三节、02 第三/五节、03 第二节、05 的 M1/M6。只写 kernel/event_bus.py、kernel/registry.py；共享回归只由用户批准的唯一负责人写。不要修改契约、日志实现、前端或卡带。
实现两种 on 签名、合法事件检查、Pydantic 发布前强校验、优先级与单处理器隔离；实现六类注册、独立 Prompt 拦截器协议和七字段 manifest。通过注入日志接口保持可离线验证，给派发顺序、异常处理和动态声明写详细中文注释，报告验证结果。
```

## 4. 详细功能规格与防踩坑红线

- `on(event_name, handler=None, priority=0)` 同时接受 `bus.on("事件名", fn)` 和 `@bus.on("事件名")`，注册时校验事件名。按优先级执行已订阅的异步处理器，定义并注释排序与同优先级顺序；不靠卡带互相调用保证次序。
- `publish(event_name, payload)` 先用 `PAYLOAD_MODELS` 对标准事件进行 Pydantic 强校验，再分发。错误事件名、漏必填或错误类型及时抛错，不触发处理器；校验失败不落入订阅器异常隔离。单个处理器执行失败记录事件、处理器与可用 `trace_id`，通过结构化日志脱敏，后续处理器继续收事件。
- `world.tick.before` 与 `chat.before_llm` 都是纯通知；总线不采集订阅者返回值，不回填状态或 Prompt。`chat.before_llm` 只接收 `character_id`、`session_umo`、`persona_mode`、`is_face_to_face` 与可选 `location_id`、`trace_id`（均默认空串），`extra="forbid"`，不携带 Prompt、宿主请求或私密摘要。薄壳先执行拦截链再发通知；`mod_proactive` 消费通知以清零未回复计数和刷新活跃时间，`mod_chat_bridge` 通过注册拦截器注入，不依赖订阅该通知。
- `Registry` 管理六类注册插槽：模组、`PromptInterceptor`、通道、媒体、采集源、前端面板。`EventBus` 独立，不计作插槽。通道按类型只注册共享适配器，不注册角色凭据；设置、面板及用途从卡带声明汇总。
- 在 `kernel/registry.py` 实现 [M1.1 约定的 `PromptInterceptContext` 与 `PromptInterceptor`](../01-models-and-contracts/README.md#4-详细功能规格与防踩坑红线)。`register_prompt_interceptor(interceptor: PromptInterceptor) -> None` 拒绝重复 `id`；`unregister_prompt_interceptor(interceptor_id: str) -> None` 重复调用无副作用；`get_prompt_interceptors() -> tuple[PromptInterceptor, ...]` 返回调用快照，按 `priority` **降序**、同优先级按注册顺序。M7 薄壳逐项传递上一个成功返回的 Prompt；单项异常记脱敏 `ERROR`（不记录 Prompt 或私密摘要）、保留上一结果并继续，最后发布一次通知。
- `manifest()` 顶层**精确七字段**：`contract_version`（`"2.0"`）、`panels`、`modules`、`llm_purposes`、`channels`、`media_providers`、`content_sources`。内层形状见 [M1.5 的 Manifest 字段](../05-console-service/README.md#manifest-展开项)；能力数组仅含注册项，`enabled` 表示启用状态；`modules[].desc` 对应基类 `description`。不额外公开拦截器、密钥或私有数据。

## 5. 完成定义与验收标准（DoD）

- [ ] 离线验证直接订阅与装饰器、非法事件名拒绝、有序派发；注入一个失败处理器，确认日志保留事件/Trace 且后续照常执行。
- [ ] 以 12 个载荷做正例及缺字段、错误类型负例；无效发布触发处理器次数为零。验证两类纯通知不消费返回值，`chat.before_llm` 拒绝额外字段。
- [ ] 验证六类插槽、拦截器 ID 唯一、注销幂等、降序与同优先级顺序及快照隔离；用薄壳替身验证中间拦截器失败仍继续，保留上一 Prompt、日志脱敏，链结束后才发布一次通知。
- [ ] 增加模拟卡带声明，无需改变注册核心即可出现对应能力；核对 Manifest 七键、嵌套项、中文设置与启停状态，不泄露拦截器私有信息或凭据。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

M1.1 先合并；本 PR 在日志注入契约可用后合并，随后解锁 [M1.6 数据库](../06-database-and-snapshots/README.md) 和 [M1.5 控制台服务](../05-console-service/README.md) 的集成。推送前请用户审阅确认；PR 给出测试实证与依赖顺序，不附内部审阅文本。
