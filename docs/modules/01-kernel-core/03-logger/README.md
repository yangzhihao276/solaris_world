# M1.3 · 结构化日志与脱敏排障

## 1. 子模块元信息

| 项目 | 内容 |
|---|---|
| ID / 所属 | M1.3 · [M1 微内核地基](../README.md) |
| 架构层 | Layer 1 微内核 |
| 前置子模块 | [M1.1 模型与契约](../01-models-and-contracts/README.md) 的 `LogRecord` |
| 并行属性 | 日志模型定稿后可与 [M1.2 总线与注册表](../02-event-bus-and-registry/README.md)、[M1.4 素材](../04-assets/README.md) 并行 |
| 建议 GitHub Issue / Labels / 分支 | `M1.3 实现结构化日志、轮转及脱敏导出` / `module:m1`、`area:observability` / `feat/m1-logger` |

## 2. 引用材料与路径清单

- [AGENTS.md](../../../../AGENTS.md)；[总架构](../../../arch/01_ARCHITECTURE.md)第二、四、五节：日志底座、日常与调试模式。
- [数据契约](../../../arch/02_DATA_CONTRACT.md)第五节 §3：`LogRecord`、轮转、脱敏；[API 契约](../../../arch/03_API_CONTRACT.md)第一节、第二节 §3：查询、导出、清空接口；[会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

| 前置依赖代码（只读） | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| `LogRecord` 模型 | `../../../../kernel/models.py` | `kernel/models.py` |

| 允许实现目标 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 日志实现 | `../../../../kernel/logger.py` | `kernel/logger.py` |
| 共享离线回归（需用户确认且指定负责人） | `../../../../tests/test_m1_kernel.py` | `tests/test_m1_kernel.py` |

## 3. 实施提示词

```text
按 AGENTS.md 实施 M1.3，读 docs/arch/01～03 的日志章节及 05 的全局调度与验收准则。只写 kernel/logger.py（共享测试文件须用户确认并指定负责人），不改模型/路由/卡带。实现 UTF-8 字节轮转、500 条内存环、日志桥接、结构化筛选、清空归档与脱敏诊断包；先脱敏再写入任何输出，保留普通中文。对容量边界、尾读小文件和脱敏规则写详细中文注释。离线给出文件计数、字节统计和脱敏实证。
```

## 4. 详细功能规格与防踩坑红线

- `LogRecord` 按 `ts_iso/level/module/trace_id/event/message/detail/traceback` 写 JSONL，`level` 为 `DEBUG/INFO/WARNING/ERROR`，说明写简明中文；支持热改 `log_level` 并桥接 AstrBot 主日志（离线只注入日志接收端）。路径由插件数据目录推导 `logs/solaris.log.jsonl`。
- 活动文件与历史轮转文件**合计 ≤5 份、每份 ≤5MB、总计 ≤25MB**。按 UTF-8 编码后的字节数计算（含 JSON 转义结果与换行），不可按字符数计算；单条超大记录也不得突破上限。`tail_lines()` 对 `≤64KB` 的非空小文件正常返回含内容的尾行，不能因不满读取块而返回空字符串。
- 内存环保留近 500 条，支持 `level/module/trace_id/keyword/limit`，控制台默认返回 100 条并带 `recent_error_count`、`log_file_size_bytes`，近 24 小时错误供角标，面板查询目标 `<5ms`。
- 落盘、入内存环、桥接、日志查询与诊断包对 `detail`（含嵌套）、`message`、`traceback` 和所有导出文本统一脱敏。精准匹配 `api_key=`、`x-api-key:`、`Bearer `、`token=`、`secret=`、`sk-`、`tvly-`、`ghp_`、`gho_` 等，保留有用上下文并用 `***REDACTED***` 替换凭据；严禁把普通中文长句误判为密钥。
- `export_diagnostic_pack()` 产出 JSON：插件/契约版本、脱敏 `world_state`、启用卡带、最近 300 条日志和全部近期 `ERROR` 堆栈；配置输入和拼接文本也脱敏。清空视图返回 `cleared_count`，`archive=True`（默认）时将当前文件按时间戳重命名并开空文件，可返回 `archived_file`；`archive=False` 只清空内存环，历史磁盘文件不删。自动轮转与用户主动归档用途分开。

## 5. 完成定义与验收标准（DoD）

- [ ] 模拟超过 500 条、混合中文多字节和边缘大小的写入，断言活动加历史 ≤5 份、各 ≤5MB，近 500 条内存环及级别/模块/Trace/关键字筛选正确。
- [ ] 验证 ≤64KB 非空文件尾读，近 24 小时错误统计、查询字段和查询耗时。
- [ ] 对嵌套凭据、内嵌标记、异常文本、UTF-8 中文原句做回归；检查落盘、内存、AstrBot 桥接、查询和诊断包无原密钥且中文不受损，导出包含规定项目与堆栈。
- [ ] 验证清空默认归档、新活动文件为空，和 `archive=False` 保留磁盘文件的路径。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

M1.1 模型先合并，本 PR 与 M1.2 可并行审阅；日志接线就绪后合入 [M1.5 控制台服务](../05-console-service/README.md)。用户先审阅确认才推送；用脱敏样例报告验收，不附内部审阅文本或原始日志。
