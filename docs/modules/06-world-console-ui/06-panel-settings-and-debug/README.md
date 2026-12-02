# M6.6 · 设置中心、时光机与调试排障

## 1. 元信息

| 项 | 说明 |
|---|---|
| 层级 / 阶段 | Layer 3 / 阶段 2 |
| 所属 | [M6 世界控制台](../README.md) · [任务总索引](../../README.md) |
| 前置与并行起点 | 默认按四阶段依赖图，在 [M1](../../01-kernel-core/README.md)验收后与 [M2](../../02-kernel-runtime/README.md)并行启动 M6；若只依 `03`/`04` 契约提前做 Mock，M1 契约与 `manifest()` 落定后须做一轮字段对齐。 |
| 分派与联调 | 待 [M6.1 外壳](../01-theme-and-shell/README.md)交付公共接口后，与其余四个面板并行；按契约对接 [控制台服务](../../01-kernel-core/05-console-service/README.md)、[数据库与快照](../../01-kernel-core/06-database-and-snapshots/README.md)、[内容包](../../03-world-content/01-world-packs-module/README.md) |

## 2. 引用材料与路径清单

必读 [协作规范](../../../../AGENTS.md)、[总架构](../../../arch/01_ARCHITECTURE.md)第六节的 VoceChat、[数据契约](../../../arch/02_DATA_CONTRACT.md)的双时钟、绑定、快照与日志、[API 契约](../../../arch/03_API_CONTRACT.md)的设置/快照/调试接口、[UI 规范](../../../arch/04_UI_SPEC.md)及 [会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

设计和编码前必看 [界面参考.webp](../../../images/界面参考.webp)，重点观察控件描边、图标和主操作位置。联调设置及日志在不同大区色下的辨识度时，可对照首发的 [今州](../../../images/今州.webp)、[黑海岸](../../../images/黑海岸.webp) 与仅作扩展参考的 [黎那汐塔](../../../images/黎那汐塔.webp)、[拉海洛](../../../images/拉海洛地图.webp)；面板本身不加载大区底图。

| 相对本文件目标路径 | 仓库根路径 | 用途 |
|---|---|---|
| `../../../../views/world_console/js/panels/settings.js` | `views/world_console/js/panels/settings.js` | 本任务实现 |
| `../../../../views/world_console/js/api.js`、`../../../../views/world_console/js/store.js`、`../../../../views/world_console/js/shell.js` | `views/world_console/js/api.js`、`views/world_console/js/store.js`、`views/world_console/js/shell.js` | 公共接口与顶栏联动 |

## 3. 实施提示词

```text
设计和编码前先看第 2 节的界面参考.webp。统一控件描边、淡金选中反馈、图标和桌面右下/窄屏底部主操作节奏；提高高密度设置表单、VoceChat 绑定向导与实时日志排障台的底色不透明度，让纯净态克制、调试态清晰可辨。只写 settings.js；按 manifest 动态渲染卡带及模型用途，完成今日 LLM 用量、低功耗巡航、双时钟、闲置反哺、玩家身份、VoceChat 三步向导、时光机、导出与纯净/调试排障。和外壳对齐错误红点、✦ DEBUG 和共享状态；按 03 处理 409/403 并保持凭据脱敏。写详细中文注释，用 Mock 与 1440/1024/390 浅深双主题验证，回报实证，不创建测试文件或操作真实主机。
```

## 4. 详细功能规格与防踩坑红线

1. **动态设置**：按 `manifest.modules` 的 `enabled`/`settings_schema` 渲染卡带启停和中文说明；按 `manifest.llm_purposes` 与 `bootstrap.available_providers` 渲染模型热切换，空值表示采用 AstrBot 默认，不写死用途列表。`POST console/settings/save` 保存世界设置、玩家身份、卡带和模块设置，成功后同步 store。
2. **双时钟与玩家**：`POST console/clock` 使用 `clock_mode`（`realtime/scaled/paused`）、`speed_multiplier`、`tick_interval_minutes` 切换现实同步、1x～48x 倍速、暂停，读取返回的 `world_state`；明确现实墙钟（+08:00）管勿扰、全局日配额、单角色冷却、心跳及闲置反哺（默认 10 分钟），游戏世界日管日结、私密日记、自动快照。玩家档案可编辑，提交按契约保存。
   - **低功耗巡航**：从 `world_state` 读取 `low_power_enabled`、`low_power_idle_hours`、`low_power_multiplier`，经 `POST console/clock` 更新；用 `GET console/status` 的 `low_power_mode` 与 `effective_tick_interval_minutes` 显示是否降频及实际墙钟间隔，调试台复用。默认启用、48 现实小时无活动时按 3 倍间隔巡航（有效间隔封顶 1440 分钟）；以实际配置生成中文提示，私聊或显式控制台操作恢复，后台轮询不计活动。巡航既不改世界倍速，也不解除暂停。
   - **今日 LLM 调用次数与 Token 消耗**：首屏 `GET console/bootstrap`、之后 `GET console/status` 读 `llm_usage_today={date, call_count, prompt_tokens, completion_tokens, total_tokens, by_purpose}`；按 `+08:00` 现实自然日展示总量，用 `manifest.llm_purposes[].key/label` 映射用途明细。零调用或上游未上报 Token 用后端值（可为 0），不由 UI 估算或重复请求模型，调试台复用此统计。
3. **VoceChat 三步绑定向导**：① 准备独立 Bot 与凭据；② AstrBot 建独立平台收信，解释 Docker 网桥示例 `<DOCKER_BRIDGE_IP>:8081` 与共享本机发信地址的区别；③ 从 `bootstrap.available_sessions` 下拉点选已有会话，设置目标及 `takeover`（默认全权接管人设、兼容长期记忆）或 `append`（只追加世界状态卡），经 `POST console/mod/world_packs/character/save` 保存。支持设置 `is_primary`，每角色最多一个启用主绑定。`bound_character_id` 只用于提示占用，以后端为准；同角色重复非空会话（含停用项）或跨角色启用冲突遇 `409 SESSION_BINDING_CONFLICT`，显示归一化中文 `message` 并保留已填内容。停用不占跨角色名额。不要显示/记录真实密钥，`"***已配置***"` 原样提交表示保留；说明如何配置，不自动创建账号。
4. **时光机与导出**：`GET console/snapshots` 标明每日自动快照只保留最近 14 份，手动快照永久保留、可按需删除；`POST console/snapshots/create|restore|delete` 创建/读档/删除手动快照，允许读自动快照但不能手工删除。删除请求返回 `400 AUTO_SNAPSHOT_PROTECTED` 时不移除列表项并弹中文提示；推演中读档返回 `409 TICK_IN_PROGRESS` 时不视为成功，保留当前页面状态并弹中文提示。读档前明确只回滚剧情并创建安全备份，保留模型/演练等运行配置、通道密钥、已上传素材与已送达记录；`404` 中文提示。内容包走 `GET console/mod/world_packs/export` 下载。
5. **纯净与调试工具箱**：纯净保留普通「推进一次演化」，`POST console/mod/director/tick` 仅发 `{}`，不附高级参数；隐藏诊断、强制主动、演练预览、重置序幕、底层 Trace 与日志管理，近 24 小时错误只在设置标签显示红点及计数（首屏 `badges.recent_errors`，轮询 `recent_error_count`）。`debug_mode=true` 联动 `✦ DEBUG`，展开工具箱与日志台；普通推进请求不变，全局 `dry_run_mode` 打开时明确提示仅预览。
   - 工具箱专有操作：`POST console/mod/director/tick` 发 `{force_proactive:true}` 强制主动或 `{dry_run:true}` 演练；`POST console/mod/director/prologue` 确认后发 `{action:"reset"}`，只重置标记，不删历史或重发。演练 `preview_only=true` 不显示为提交新 Tick，并提示可能消耗上游额度，但不外发、不落盘。后端对这些操作与调试接口统一校验 `403 DEBUG_MODE_REQUIRED`，UI 隐藏不是权限措施。
   - 工具箱还提供演练模式和日志级别设置、`POST console/debug/channel/test` 连通/握手、`POST console/debug/llm/test` 模型/JSON 探测；正常 HTTP 200 的 `ok:false` 展示 `detail_zh` 与 `latency_ms`，不当成接口错误，模型可展开可选 `usage`。
6. **日志与排障**：`GET console/debug/logs` 按 `level/module/keyword/trace_id/limit` 查询，读取 `{items, recent_error_count, log_file_size_bytes}`，支持自动刷新、同链路脱敏堆栈和复制近期报错。提供「清空视图」与「归档并清空」，先提示影响并确认，再向 `POST console/debug/logs/clear` 分别发 `{archive:false}` / `{archive:true}`。前者仅清活动视图、保留磁盘历史且不回灌；后者归档当前文件并开启新日志。成功显示 `cleared_count` 和可选的 `archived_file`（仅文件名）并刷新，失败保留原视图。`GET console/debug/logs/export` 下载脱敏响应 `data`。日志/堆栈均以纯文本安全显示，关闭调试或卸载时停止轮询并清理调试视图。
7. **控件与信息密度**：采用统一细描边、淡金选中反馈和简洁星芒/圆环图标；主操作放桌面右下，窄屏用底部操作区。高密度设置表单、VoceChat 绑定向导和实时日志排障台提高底色不透明度，确保浅深主题下字段、级别标签和堆栈清晰可读。纯净态保持克制；调试态靠 `✦ DEBUG`、文字级别及分区建立识别，不靠加重背景动效。

## 5. DoD 清单

- [ ] Mock 验证动态卡带表单和模型热改、双时钟文案、今日调用次数/输入输出及总 Token/用途明细、巡航设置与实际间隔（核对暂停和轮询行为）、闲置分钟/玩家身份保存、VoceChat 三步/下拉/主绑定/两种人设与 `409` 中文反馈保留输入，所有凭据掩码正确。
- [ ] 时光机创建/恢复/删除、自动快照 14 份、内容包导出可验；Mock 验证删除自动快照返回 `400 AUTO_SNAPSHOT_PROTECTED` 时列表项保留且弹中文提示，推演中读档返回 `409 TICK_IN_PROGRESS` 时不显示成功、保留当前页面状态且弹中文提示。验证纯净红点与调试顶栏同步，纯净普通 Tick 发送 `{}`；仅调试工具箱可强推、演练及发送 `{action:"reset"}` 重置序幕，验证 403、演练结果非提交。验证日志筛选/追踪/复制、清空/归档各自的请求和响应、失败保留视图、关闭后停止轮询及脱敏导出。
- [ ] 在本面板或 M6 汇总时用浏览器实测 1440 / 1024 / 390 px × 浅深双主题，检查表单、日志长行、下拉和抽屉，核对三步向导、日志标签和主操作在两种模式下清晰可辨。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试、离线命令/脚本和浏览器操作逐项留证；若需将 `tests/test_m*.py` 入库，由用户明确确认。

## 6. GitHub 分派与 PR 规范

建议 Milestone `v2.0 / M6`；Labels `module:m6`、`submodule:settings-and-debug`。外壳先合，独立 PR 附门禁、冲突保留输入、快照和六格视口证据；不贴任何密钥、真实主机信息或未脱敏日志，未经用户审阅确认不推送。
