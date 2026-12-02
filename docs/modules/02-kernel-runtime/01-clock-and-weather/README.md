# M2.1 · 双时钟、跨日合并与天气

## 1. 子模块元信息

| 项目 | 内容 |
|---|---|
| ID / 所属 | M2.1 · [M2 微内核运行时](../README.md) |
| 架构层 | Layer 1 微内核 |
| 前置子模块 | [M1.1 世界状态与事件契约](../../01-kernel-core/01-models-and-contracts/README.md)、[M1.2 事件总线](../../01-kernel-core/02-event-bus-and-registry/README.md)（跨日集成验证） |
| 并行属性 | M1 验收后，与 [M2.2 路由](../02-llm-router/README.md)、[M2.3 通道](../03-channel-adapters/README.md) 独立并行 |
| 建议 GitHub Issue / Labels / 分支 | `M2.1 实现双时钟、跨日合并和天气` / `module:m2`、`area:clock` / `feat/m2-clock-weather` |

## 2. 引用材料与路径清单

- [AGENTS.md](../../../../AGENTS.md)；[总架构](../../../arch/01_ARCHITECTURE.md)第三～五节：跨日、停机保护和双时钟。
- [数据契约](../../../arch/02_DATA_CONTRACT.md)第一节、第二节 §1～2、第五节 §1：模式、天气与 `world.day.ended`；[API 契约](../../../arch/03_API_CONTRACT.md)第二节 §1～2：时钟、状态与计数。
- [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则；[M4 跨日生命周期](../../04-world-director/02-lifecycle-and-routes/README.md)消费合并跨日结果，[M7 心跳](../../07-assembly-and-deploy/02-host-hooks-and-deploy/README.md)负责宿主调度。

| 前置依赖代码（只读） | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 世界状态、推荐常量和事件契约 | `../../../../kernel/models.py`、`../../../../kernel/contracts.py` | `kernel/models.py`、`kernel/contracts.py` |
| 集成参考：总线和控制台服务 | `../../../../kernel/event_bus.py`、`../../../../kernel/console_service.py` | `kernel/event_bus.py`、`kernel/console_service.py` |

| 允许实现目标 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 时间与天气底座 | `../../../../kernel/clock.py` | `kernel/clock.py` |
| 共享离线回归（需用户确认且指定负责人） | `../../../../tests/test_m2_infra.py` | `tests/test_m2_infra.py` |

## 3. 实施提示词

```text
以 AGENTS.md 为先实施 M2.1。读 docs/arch/01～03 对应章节及 05 的全局调度与验收准则；只写 kernel/clock.py，共享回归仅用户批准并指派时可写。不改导演、薄壳、数据库或设置 API。
提供可注入的真实时间源，按 +08:00 墙钟处理勿扰、现实心跳与低功耗巡航，按模式推进世界时间并返回一次合并跨日结果；提供重启对齐，最多补一次推演。开放天气字符串，处理局部天气与无音区。详细中文注释区分两套日期、跨午夜边界和调度/结算所有权；用假时钟输出证据。
```

## 4. 详细功能规格与防踩坑红线

| 时间基准 | 规则 |
|---|---|
| 现实墙钟（+08:00） | 勿扰 `quiet_hours_start/end`（支持跨午夜，同值关闭）、基础间隔 `tick_interval_minutes`（默认 90，范围 5～1440）、低功耗巡航、`chat_idle_summary_minutes`（默认 10，新消息复位）、单角色主动冷却与现实自然日配额；世界倍率不改变这些口径 |
| 游戏世界日（`world_time_iso`，ISO-8601 +08:00） | `realtime` 按 1x，内部 `accelerated` 按 1x～48x（HTTP 投影为 `scaled`），`paused` 不推进游戏时间；用于剧情日结、主角色日记与每日自动快照 |

- **低功耗巡航**：`low_power_enabled=true` 时，以现实墙钟 `last_player_activity_at_iso` 为闲置起点（默认 `""`；无记录以首次启用时刻为基准），达到 `low_power_idle_hours`（默认 48，正整数）进入 `low_power_mode`。巡航状态下 `effective_tick_interval_minutes = min(1440, ceil(tick_interval_minutes * low_power_multiplier))`，`low_power_multiplier` 默认 `3.0`、范围 `1.0..48.0`；未进入巡航或关闭开关时，返回基础间隔。间隔向上取整，不修改世界倍率；暂停仍报告派生间隔，但不调度常规心跳。
- **活动恢复原频**：绑定会话中的玩家聊天（纯通知 `chat.before_llm`）或显式控制台玩家操作即时刷新 `last_player_activity_at_iso` 并按基础间隔重新排程，不解除暂停。启用 `mod_proactive` 时由其订阅处理私聊活动，未启用由 M7 薄壳调用内核更新入口兜底。后台轮询与纯只读演练不刷新。时钟提供计算与排程依据，状态落盘和实际宿主调度走注入边界。
- 单次推进返回 `day_changed`、`ended_world_date`、`new_world_date`、`skipped_days`，含义和日期差边界需明确注释。同日不发；跨一日或 48x 跨多日都只产生**一个合并跨日结果**，由 M4 发布一次 `world.day.ended`（含日期、跳过天数、`trace_id`，可选 `dry_run`）。下游生成 1 份公开合并日结、每主角色 1 篇私密日记和 1 份自动快照；时钟不直接重复发布或执行这些写入。
- 提供重启平滑对齐入口：根据持久状态和当前墙钟推进/对齐，尊重暂停；停机数小时或跨多日最多允许补跑 1 次推演，禁止 `while` 补齐所有漏掉心跳。后台调度由 M7 调用，不在本模块启动宿主定时任务。
- 推进索拉里斯天气和无音区波动：`global_weather`、局部 `current_weather`（空则跟随全局）、`tacet_anomaly`；推荐 `clear/cloudy/rain/retroact_rain/tacet_storm`，扩展天气仍为开放字符串，不以固定枚举拒绝新天气，不按角色 ID 分支。

## 5. 完成定义与验收标准（DoD）

- [ ] 注入假时间验证现实同步、1x/48x、倍速与暂停；断言现实预算和基础唤醒间隔不受倍速影响，暂停仍报告派生间隔而不触发心跳。
- [ ] 假墙钟覆盖首次无活动记录、未达/达到默认 48 小时、关开关、3 倍降频、向上取整、1440 分钟封顶。验证绑定私聊（含卡带禁用兜底）与显式控制台操作立即恢复原频，轮询/演练不刷新、暂停不解除。
- [ ] 验证 +08:00 跨午夜勿扰进入、持续、退出、非跨午夜区间及起止相同；日配额与冷却用墙钟而非游戏时间。
- [ ] 构造同日、跨一天、48x 跨多日，比对四个跨日字段；Mock 消费方只处理一个合并事件，不能循环结算。
- [ ] 模拟长停机重启，只平滑对齐并至多补一次；验证暂停和开放天气/无音区状态演进。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

M1 先合；本 PR 与 M2.2、M2.3 可独立合并，之后由 M4/M7 消费接口。推送前请用户审阅确认，PR 只附边界用例、离线实证和合并顺序，不附内部审阅文本。
