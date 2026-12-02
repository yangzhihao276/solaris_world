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
按 AGENTS.md 实施 M1.3，读 docs/arch/01～03 的日志章节及 05 的全局调度与验收准则。只写 kernel/logger.py（共享测试文件须用户确认并指定负责人），不改模型/路由/卡带。实现 UTF-8 字节轮转、500 条内存环、日志桥接、结构化筛选、清空归档、脱敏诊断包与停机刷新关闭；先脱敏再写入任何输出，保留普通中文。对容量边界、尾读小文件和脱敏规则写详细中文注释。离线给出文件计数、字节统计和脱敏实证。
```

## 4. 详细功能规格与防踩坑红线

- `LogRecord` 按 `ts_iso/level/module/trace_id/event/message/detail/traceback` 写 JSONL，`level` 为 `DEBUG/INFO/WARNING/ERROR`，说明写简明中文；支持热改 `log_level` 并桥接 AstrBot 主日志（离线只注入日志接收端）。路径由插件数据目录推导 `logs/solaris.log.jsonl`。
- 活动文件与历史轮转文件**合计 ≤5 份、每份 ≤5MB、总计 ≤25MB**。按 UTF-8 编码后的字节数计算（含 JSON 转义结果与换行），不可按字符数计算；单条超大记录也不得突破上限。`tail_lines()` 对 `≤64KB` 的非空小文件正常返回含内容的尾行，不能因不满读取块而返回空字符串。
- 内存环保留近 500 条；面板查询目标 `<5ms`。落盘、入环、桥接、查询及导出对 `detail`（含嵌套）、`message`、`traceback` 和内嵌文本统一脱敏。匹配 `api_key=`、`x-api-key:`、`Bearer `、`token=`、`secret=`、`sk-`、`tvly-`、`ghp_`、`gho_` 等，用 `***REDACTED***` 替换凭据，不误伤普通中文长句。
- `GET console/debug/logs`：Query `{level?, module?, trace_id?, keyword?, limit?}`；前三项精确匹配，`keyword` 在脱敏后的 `message/event/detail` 中不区分大小写匹配；`limit` 默认 100、范围 `1..500`。返回 `{items: LogRecord[], recent_error_count: int, log_file_size_bytes: int}`；按 `ts_iso` 降序，近 24 小时 `ERROR` 数不受过滤影响，无活动文件时大小为 0。`trace_id` 或 `traceback` 不可用时回空串。
- `export_diagnostic_pack()` 对应 `GET console/debug/logs/export`（无 Query），只回七键：`exported_at_iso`、`plugin_version`、`world_state_summary`、`manifest_summary`、`recent_logs`、`recent_traces`、`error_summary`。`world_state_summary` 只含 `world_time_iso/clock_mode/speed_multiplier/tick_count/global_weather/player_location_id/debug_mode/dry_run_mode/log_level/low_power_enabled/low_power_mode/effective_tick_interval_minutes`；`manifest_summary` 为 `{contract_version: "2.0", enabled_modules: string[]}`。
- `recent_logs` 为最多 300 条日志（时间降序）；`recent_traces` 从这批日志按非空 `trace_id` 分组，每组为 `{trace_id, first_ts_iso, last_ts_iso, records: LogRecord[]}`，最近链路在前、链内按时间升序。`error_summary` 为 `{recent_error_count: int, recent_errors: LogRecord[]}`，包含可用日志视图中近 24 小时全部 `ERROR` 与脱敏堆栈，按时间降序。导出不返回原始配置、请求、绝对路径或原始模型 Prompt。
- `POST console/debug/logs/clear`：JSON `{archive?: bool}`，默认 `true`；返回 `{cleared_count: int, archived_file?: string | null}`，计数为清掉的内存记录数。归档先以时间戳重命名当前 `.jsonl` 并新开日志，再清内存，只回归档文件名；`archive=false` 只清内存和活动视图，不删除磁盘历史、不自动把清掉的记录回灌，后续日志照常显示。轮转与主动归档用途分开。
- 三接口均要求 `403 DEBUG_MODE_REQUIRED` 的统一门禁；非法查询/清空参数返回 `400 INVALID_REQUEST`；导出或归档内部异常由薄壳按统一脱敏 `500 INTERNAL_ERROR` 处理，不报告成功。
- 提供 `close()` 停机入口：刷新待写日志并安全释放自有文件句柄，不关闭借用的 AstrBot 主日志；部分初始化、重复调用跳过未打开或已关闭句柄，刷新失败仍尝试关闭，不能在停机后悄悄重开活动文件。M7 在数据库关闭后执行此清理。

## 5. 完成定义与验收标准（DoD）

- [ ] 模拟超过 500 条、混合中文多字节和边缘大小的写入，断言活动加历史 ≤5 份、各 ≤5MB，近 500 条内存环及级别/模块/Trace/关键字筛选正确。
- [ ] 验证 ≤64KB 非空文件尾读，近 24 小时错误统计、查询字段和查询耗时。
- [ ] 对嵌套凭据、内嵌标记、异常文本、UTF-8 中文原句做回归；检查落盘、内存、AstrBot 桥接、查询和诊断包无原密钥且中文不受损，导出包含规定项目与堆栈。
- [ ] 逐项比对三接口 DTO 的字段、类型、排序、空值和门禁；验证近 24 小时统计独立于筛选、导出七键及 Trace 分组、清空默认归档与 `archive=false` 不删历史且不回灌。归档失败不得报告成功。
- [ ] 验证停机刷新可读、文件句柄关闭；模拟部分初始化、刷新失败、重复关闭与借用宿主日志，确认自有资源无残留、借用资源不受影响。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

M1.1 模型先合并，本 PR 与 M1.2 可并行审阅；日志接线就绪后合入 [M1.5 控制台服务](../05-console-service/README.md)。用户先审阅确认才推送；用脱敏样例报告验收，不附内部审阅文本或原始日志。
