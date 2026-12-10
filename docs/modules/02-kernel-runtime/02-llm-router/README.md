# M2.2 · 动态模型路由与结构化解析

## 1. 子模块元信息

| 项目 | 内容 |
|---|---|
| ID / 所属 | M2.2 · [M2 微内核运行时](../README.md) |
| 架构层 | Layer 1 微内核 |
| 前置子模块 | [M1.1 模型与契约](../../01-kernel-core/01-models-and-contracts/README.md)、[M1.2 注册表](../../01-kernel-core/02-event-bus-and-registry/README.md)、[M1.3 日志](../../01-kernel-core/03-logger/README.md)、[M1.6 数据库用量入口](../../01-kernel-core/06-database-and-snapshots/README.md) |
| 并行属性 | M1 验收后，与 [M2.1 时钟](../01-clock-and-weather/README.md)、[M2.3 通道](../03-channel-adapters/README.md) 并行；事先对齐调试接口注入 |
| 建议 GitHub Issue / Labels / 分支 | `M2.2 实现热切换模型路由、JSON 修复与测速` / `module:m2`、`area:llm` / `feat/m2-llm-router` |

## 2. 引用材料与路径清单

- [AGENTS.md](../../../../AGENTS.md)；[总架构](../../../arch/01_ARCHITECTURE.md)第二、四、五节：路由、分层、日志调试。
- [数据契约](../../../arch/02_DATA_CONTRACT.md)第二节 §1、§4 与第五节 §3：用途字典、数据库唯一限幅、结构化日志；[API 契约](../../../arch/03_API_CONTRACT.md)第二节 §2～3：热保存、测速返回。
- [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则；[M1.5 控制台](../../01-kernel-core/05-console-service/README.md)调用测速，调试门禁不下沉到路由。

| 前置依赖代码（只读） | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 世界配置、契约及用途注册 | `../../../../kernel/models.py`、`../../../../kernel/contracts.py`、`../../../../kernel/registry.py` | `kernel/models.py`、`kernel/contracts.py`、`kernel/registry.py` |
| 结构化日志 | `../../../../kernel/logger.py` | `kernel/logger.py` |
| 现实日用量持久化入口；关系业务限幅唯一归属 | `../../../../kernel/database.py` | `kernel/database.py` |

| 允许实现目标 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 动态用途路由器 | `../../../../kernel/llm_router.py` | `kernel/llm_router.py` |
| 共享离线回归（需用户确认且指定负责人） | `../../../../tests/test_m2_infra.py` | `tests/test_m2_infra.py` |

## 3. 实施提示词

```text
优先遵循 AGENTS.md，实施 M2.2；读 docs/arch/01～03 的路由、日志与测速部分及 05 的全局调度与验收准则。只写 kernel/llm_router.py；共享回归须用户批准且指定负责人。禁止改数据库、卡带、控制台或宿主接线。
用注入的 Provider 解析按用途热路由，剥离 think/thinking 区块与孤立结束标签，解 JSON 并用 Pydantic 强校验；失败反馈错误只修复重试一次。提供含重试的单步超时、外部取消、现实日用量登记及 Trace / test_purpose 测速结果；日志先脱敏，不写数值限幅。用详细中文注释说明用途扩展、标签清理和失败边界，用假 Provider 离线验收。
```

## 4. 详细功能规格与防踩坑红线

- 从**当前** `WorldState.model_routes` 按任意用途字符串选择 AstrBot Provider：首发 `director`（导演/推演）、`actor`（演绎/主动聊天）、`compiler`（总结/编译），未来 Registry 新用途无需改路由层。空配置跟随 AstrBot 默认；热改立即生效，不缓存旧路由结果。宿主 Provider 选择/调用由可替换依赖注入，错误提供明白的中文诊断。
- 所有输出先清洗 `<think>...</think>` / `<thinking>...</thinking>`，剥离成对区块及孤立 `</thinking>` 残留，再解析 JSON。用调用方指定的 Pydantic 模型做强校验，失败带上解析/校验原因请求修复，**最多自动重试 1 次**；再次失败应明确返回/抛出错误，不能吞掉、循环或假造结构化结果。
- **超时与外部取消**：单步默认 `120s`，可在「设置中心 → 模型用途路由」通过 `llm_timeout_seconds` 热修改为 15～600 秒。每步读取配置并生成截止时间，修复重试共用该截止时间。支持外部取消，不吞掉 `CancelledError`、不把取消当成重试，让 M4 的 `180s` 推演总熔断取消未完成步骤，并由上层在 `finally` 释放全局调度锁。实际失败提供脱敏诊断；纯只读演练不落持久日志。
- **现实日用量**：每次实际发起的 Provider 调用都登记（含已发请求的重试或切换；未发请求不计）；结束后通过 [M1.6 数据库](../../01-kernel-core/06-database-and-snapshots/README.md) 原子累加发起时所属 `+08:00` 自然日的 `llm_usage_today`。`module_kv` 使用 `namespace="llm_router"`、`key="llm_usage_today:{YYYY-MM-DD}"`，记录 `call_count`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`by_purpose`（每用途前四项）；缺报 Token 用 0，不估算。重启与读档保留。纯只读演练不写入用量，即使实际上游调用仍可能计费。
- 结果提供可关联的 Trace（模型/Provider、耗时、Token），接入结构化 Logger 和调用链 `trace_id`，日志与样本只用脱敏摘要。`test_purpose(purpose)` 使用简短结构化探针，返回 `{ok, provider_id, latency_ms, sample_preview, detail_zh, usage?: TokenUsage}`，`usage` 仅上游报告时提供。Provider 不可用、超时、拒绝或 JSON 不合法为探测失败，由控制台返回 HTTP 200、`ok=false`；未选中 Provider 或无样本各回空字符串、未发请求耗时为 0。注册用途校验与 `debug_mode` 门禁由控制台处理。
- 路由层不做关系限幅、阶段推导或剧情回写；限幅只在数据库的关系增量逻辑中执行，供 `apply_relation_delta` 及复合事务入口复用。

## 5. 完成定义与验收标准（DoD）

- [ ] Mock Provider 验证首发用途、自定义用途、空配置默认及热换 Provider，不需要真 AstrBot。
- [ ] 验证成对思考区块和孤立 `</thinking>` 被剥离且合法 JSON 保留；非法 JSON 与 Pydantic 字段错误分别反馈错误并仅再调用一次；二次失败无假结果。
- [ ] 以假 Provider 验证默认 120 秒、可配置总步长、重试共用截止时间，以及外部取消立即传播、不重试、不遗留调用；联验 M4 180 秒总熔断可释放调度锁。
- [ ] 验证 `+08:00` 日界、并发累加、每次实际上游调用单独计数、缺报 Token 为 0、按用途聚合以及重启读档后保留；只读演练与未发请求不写。
- [ ] 验证 Trace、日志脱敏、成功/失败的探测字段与可选 `usage`；探测失败在控制台为 HTTP 200、`ok=false`。证明业务数值不在路由器被夹紧。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

合并 M1 后，本 PR 可与 M2.1、M2.3 独立合并；先稳定解析/测速后交下游。推送前请用户审阅确认，PR 附离线重试次数、返回字段和合并顺序，不附内部审阅文本或真实模型回复。
