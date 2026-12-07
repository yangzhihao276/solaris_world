# M1 · 微内核地基与跨模块契约

## 1. 模块元信息

| 项目 | 内容 |
|---|---|
| 模块代号 | M1 · `01-kernel-core` |
| 架构层级 | Layer 0 开放式数据契约 + Layer 1 微内核基础服务；同时交付 Layer 2 卡带基类 |
| 阶段波次 | 阶段 1，必须最先完成；离线验收 100% 通过后才进入阶段 2 |
| 前置主模块 | 无 |
| 下游解锁 | 阶段 2：[M2 运行时底座](../02-kernel-runtime/README.md)、[M6 前端控制台](../06-world-console-ui/README.md)，两者可并行；M1 与 M2 共同解锁 [M3 世界内容](../03-world-content/README.md)、[M4 世界导演](../04-world-director/README.md)、[M5 互动与媒体](../05-interaction-and-media/README.md)；[M7 总装与部署](../07-assembly-and-deploy/README.md) 等 M1～M6 全部验收 |
| 建议 GitHub Milestone / Labels | `v2.0 · M1 微内核地基` / `module:m1`、`layer:kernel` |

[返回模块总索引](../README.md)

## 2. 模块定位与架构红线

- 先稳定公开模型、12 事件、插槽和存储语义，再交付可离线调用的基础服务。控制台聚合不依赖 AstrBot HTTP 对象；运行时和宿主能力通过注入接口接入，不让 M1 反向依赖 M2、业务卡带或前端。
- [AGENTS.md](../../../AGENTS.md) 优先：主线程规划、分派与验收；Claude CLI 实施、查文件和执行验证。依赖单向向下，同层业务卡带不互相 `import`，用 EventBus 与 Registry 协作。
- 角色就是数据；禁止按具体角色 ID 分支。默认地点为 `DEFAULT_LOCATION_ID`，版本目录在首发播种时校验引用，信标增量同步修复退役地点上的位置。路径按插件/数据根目录跨平台推导、支持配置覆盖；禁止硬编码主机路径。给公开接口、事务、校验和隔离边界写详细中文注释，不设僵化行数限制。
- 冻结方案 A：核心第三方运行依赖仅 `pydantic>=2.0` 与 `aiohttp`；SQLite 使用标准库 `sqlite3`、`asyncio.Lock` 与 `asyncio.to_thread`，不新增数据库驱动。共 **18 张核心/扩展表 + 1 张 `schema_migrations` 迁移表（共 19 张表）**；按[数据契约第四节](../../arch/02_DATA_CONTRACT.md)逐表逐字段恢复，运行设置、迁移版本、现实日用量和对话水位线不回滚。
- `WorldState` 冻结 `low_power_enabled`、`low_power_idle_hours`、`low_power_multiplier`、`last_player_activity_at_iso`；`CharacterProfile` 的 `short_term_goal`、`aftermath_hook` 随动态态回滚，`ChannelBinding.is_primary` 控制默认发信目标。
- `PromptInterceptContext` 与 `PromptInterceptor` 定义在 `kernel/registry.py`。`world.tick.before` 与 `chat.before_llm` 都只通知，后者仅有 `character_id/session_umo/persona_mode/is_face_to_face/location_id/trace_id`，不携带 Prompt 或记忆摘要；Prompt 由拦截链在通知前改写。
- `WorldModule` 声明 `async def teardown(self) -> None`，通道适配器及自建客户端声明 `async def close(self) -> None`，清理均幂等。SQLite 与日志提供安全关闭入口，由 M7 停止新任务及按装配逆序清理后调用，不关闭借用的宿主资源。

## 3. 子模块树与分派策略

| 子模块 | 核心规划产出 | 依赖与排期 |
|---|---|---|
| [M1.1 模型与契约](./01-models-and-contracts/README.md) | 方案 A 依赖、开放模型、12 事件、路由与生命周期协议、红线守护蓝图 | 首批，与 M1.4 可并行；基类只依赖协议，不能反向导入注册表实现 |
| [M1.2 事件总线与注册表](./02-event-bus-and-registry/README.md) | 强校验通知总线、含 `PromptInterceptor` 的六类注册、七字段 Manifest | M1.1 后；与 M1.3 并行，日志接口提前约定，集成时接 M1.3 |
| [M1.3 脱敏日志](./03-logger/README.md) | 结构化日志、轮转过滤、清空导出 DTO 与停机刷新关闭 | M1.1 日志模型定稿后，与 M1.2 并行 |
| [M1.4 本地素材](./04-assets/README.md) | 安全上传/读取、内容哈希幂等复用与 `asset://` 引用 | 独立；首批，待 M1.1 对齐引用字段 |
| [M1.5 控制台服务](./05-console-service/README.md) | 控制台主干 DTO、调试门禁与脱敏错误协议 | M1.1～M1.4、M1.6 后联调；可提前按稳定接口配离线替身 |
| [M1.6 数据库与快照](./06-database-and-snapshots/README.md) | 原子迁移、单事务复合结算、压缩快照与互斥读档、角色隔离查询 | M1.1、M1.2 后；与 M1.4 无写入冲突，在 M1.5 前验收 |

## 4. 必读参考材料

- [仓库协作规范](../../../AGENTS.md)：角色分工、强制委派、任务书和验收。
- [总架构](../../arch/01_ARCHITECTURE.md)：第二～五节分层、插槽、文件归属及原子写入，第六节宿主接线对照。
- [数据契约](../../arch/02_DATA_CONTRACT.md)：第一～三节模型与声明，第四节存储，第五节事件、日志与素材。
- [API 契约](../../arch/03_API_CONTRACT.md)：第一节响应与门禁，第二节主干，第三节卡带命名空间。
- [会话手册](../../arch/05_SESSION_PLAYBOOK.md)：全局调度与验收准则。

## 5. 主线程统筹编排提示词

```text
统筹 v2.0 M1。先读 AGENTS.md 和 docs/arch/01～03 对应章节及 05 的全局调度与验收准则；冲突以 AGENTS.md 为准。主线程只规划、分派、验收；按规范通过 T3 Code 将查阅、实现、验证交给 Claude CLI。以 docs/modules/01-kernel-core 下各子模块 §2 授权文件、§3 任务书、§5 验收为界，不扩范围。
先派 M1.1 与 M1.4，再派 M1.2 与 M1.3，之后 M1.6，最终完成 M1.5 集成；共享离线测试如获授权由单一负责人汇总，不并写。保持单向依赖、角色数据驱动、跨平台路径、详细中文注释；先定契约，不改核心字段。数据库按数据契约第四节创建 18 张核心/扩展表和 1 张 schema_migrations 迁移表，共 19 张表。
根据 CPU 和可用内存控制验证并发，峰值内存 <90%。逐项收结果、文件清单和失败实证；全部通过才放行 M2/M6。未获用户审阅确认不推送，不把内部审阅文本放进 PR。
```

## 6. 汇总验收标准与建议 PR 合并顺序

| 用途 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 规划离线回归文件（入库需用户确认，由主线程指定单一负责人） | `../../../tests/test_m1_kernel.py` | `tests/test_m1_kernel.py` |

- [ ] 验证方案 A 的两项运行依赖、12 个载荷及开放模型；覆盖 `WorldState` 四项巡航字段、`CharacterProfile.short_term_goal` / `aftermath_hook` 与 `ChannelBinding.is_primary`。验证停机、部分初始化清理及重复 `teardown()`／`close()` 幂等。
- [ ] 验证事件校验、优先级、异常隔离；`world.tick.before` 只通知，`chat.before_llm` 只含六项元数据（四必填、两可选），先运行 Prompt 拦截链再通知；六类注册、拦截器独立注册/注销与七字段 Manifest 符合契约。
- [ ] 验证日志递归脱敏、轮转 ≤5MB×5、500 条内存环、小文件尾读、查询/导出/清空 DTO 及停机刷盘；素材校验解码边界、魔数、路径围栏、同内容复用及短哈希碰撞不覆盖。
- [ ] 离线覆盖 控制台主干 DTO、真实 HTTP 状态、403 门禁、探测失败 HTTP 200、未捕获异常脱敏 500、热保存及掩码保留密钥。
- [ ] 验证 WAL、19 张表、迁移整份回滚、压缩快照逐表恢复/保留、读档互斥与家园回退；缺失或推演中不建备份、14 份自动快照滚删、手动永久保留。
- [ ] 故障注入验证事件、参与者、位置、动态态和关系单事务回滚，提交后单点通知；验证同角色数组和跨角色绑定冲突、角色可见查询、现实配额、`llm_usage_today` 与消费水位线。
- [ ] 按[架构红线守护蓝图](../README.md#m1-架构红线守护与-m7-回归)逐项离线留证：AST 检查卡带零互 `import`、生产代码零硬编码角色 ID/主机绝对路径、12 事件名与载荷双向精确对齐。获准后在 `tests/test_architecture_guardrails.py` 实现；最简 GitHub Actions `push` / `pull_request` 单 Python job 检出、安装依赖、运行 `python -m pytest -q tests/test_architecture_guardrails.py`，无需密钥或外部服务，启用后未通过不放行。本轮仅同步蓝图，不新增测试或 workflow，不标记 CI 已通过。
- [ ] 六个子模块 DoD 逐项通过，离线回归 100% 通过，禁止空测试或占位。按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

建议 PR 合并：M1.1 与 M1.4 → M1.3 与 M1.2（可并行审阅，日志集成先就绪）→ M1.6 → M1.5 → 经同意的共享离线回归；M1 全部验收通过再解锁阶段 2。推送前交用户审阅确认，PR 只保留变更范围、验收结果与建议合并顺序，不附内部审阅文本。
