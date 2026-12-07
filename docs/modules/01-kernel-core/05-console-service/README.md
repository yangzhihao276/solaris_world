# M1.5 · 控制台主干与调试服务

## 1. 子模块元信息

| 项目 | 内容 |
|---|---|
| ID / 所属 | M1.5 · [M1 微内核地基](../README.md) |
| 架构层 | Layer 1 微内核；不包含 Layer 3 HTTP 接线 |
| 前置子模块 | [M1.1 契约](../01-models-and-contracts/README.md)、[M1.2 注册表](../02-event-bus-and-registry/README.md)、[M1.3 日志](../03-logger/README.md)、[M1.4 素材](../04-assets/README.md)、[M1.6 数据库](../06-database-and-snapshots/README.md) |
| 并行属性 | 依注入接口可先用离线替身开发，依赖链完成后合并；M2 接线不阻塞 M1 验收 |
| 建议 GitHub Issue / Labels / 分支 | `M1.5 实现控制台主干与统一调试门禁` / `module:m1`、`area:console-api` / `feat/m1-console-service` |

## 2. 引用材料与路径清单

- [AGENTS.md](../../../../AGENTS.md)；[总架构](../../../arch/01_ARCHITECTURE.md)第二、五、六节：分层、调试模式、宿主桥接。
- [数据契约](../../../arch/02_DATA_CONTRACT.md)第二、四、五节：设置、快照、日志与素材；[API 契约](../../../arch/03_API_CONTRACT.md)第一、二节全量与第三节命名空间；[会话手册](../../../arch/05_SESSION_PLAYBOOK.md)的全局调度与验收准则。

| 前置依赖代码（只读） | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 模型、路由与事件契约 | `../../../../kernel/models.py`、`../../../../kernel/contracts.py` | `kernel/models.py`、`kernel/contracts.py` |
| Registry 与日志服务 | `../../../../kernel/registry.py`、`../../../../kernel/logger.py` | `kernel/registry.py`、`kernel/logger.py` |
| 素材、快照、持久化 | `../../../../kernel/assets.py`、`../../../../kernel/database.py` | `kernel/assets.py`、`kernel/database.py` |

模型测速、通道与时钟、宿主会话/Provider 枚举由 [M2](../../02-kernel-runtime/README.md) 和 [M7](../../07-assembly-and-deploy/README.md) 后续注入，不列为 M1 源码依赖。前端消费方见 [M6 设置与调试](../../06-world-console-ui/06-panel-settings-and-debug/README.md)。

| 允许实现目标 | 相对本文件目标路径 | 仓库根路径 |
|---|---|---|
| 控制台聚合服务 | `../../../../kernel/console_service.py` | `kernel/console_service.py` |
| 共享离线回归（需用户确认且指定负责人） | `../../../../tests/test_m1_kernel.py` | `tests/test_m1_kernel.py` |

## 3. 实施提示词

```text
实施 M1.5，以 AGENTS.md 为先，读 docs/arch/03 第一、二节以及 01、02、05 对应条款。只写 kernel/console_service.py；共享测试需用户批准并指定负责人。禁止修改下游薄壳或实际外部服务。通过注入聚合 Registry、数据库、日志、素材、时钟/模型/通道/宿主能力；落实所有主干与调试接口、统一 403 门禁、中文错误、脱敏和设置热保存。详注门禁、事务交接和掩码保留原因，用离线替身验证。
```

## 4. 详细功能规格与防踩坑红线

`ConsoleService` 提供框架无关的处理入口。处理器返回 `(status_code, data_or_error)`，约定 M7 薄壳包装成功 `{status:"ok",data,server_time_iso}` 或错误 `{status:"error",code,message}`，状态码 HTTP 200/400/403/404/409/500 与中文提示真实对应。后端完整前缀 `/astrbot_plugin_solaris_world/console`，Bridge 短路径 `console/...` 无前导斜杠、不重复插件名或 `/console`；AstrBot 请求读取、methods 列表和 `JSONResponse` 只能由 M7 接线。

以下 `data` 形状与 [API 契约第一节 §4、第二节](../../../arch/03_API_CONTRACT.md) 一致，不透传存储模型。`?` 表示可省略，`null` 不等同于省略；GET 只接 Query，POST 只接 JSON。未列入 DTO 的请求字段默认拒绝（注册式字典与 `ext` 例外）。

| 方法与短路径 | 请求 → `data` | 专用拒绝或约束 |
|---|---|---|
| `GET console/manifest` | 无 → `Manifest`（见下） | 能力数组只列已注册项 |
| `GET console/bootstrap` | 无 → `{world_state, player_profile, regions, locations, characters, relations, active_arcs, pending_todos, available_providers, available_sessions, badges, llm_usage_today, map_status, supported_versions, max_upload_bytes}` | 首屏聚合，空列表不省略 |
| `GET console/status` | 无 → `{tick_count, tick_running, debug_mode, world_time_iso, global_weather, latest_event_id, today_proactive_count, today_image_count, recent_error_count, low_power_mode, effective_tick_interval_minutes, llm_usage_today, map_status, supported_versions}` | 无事件回 `latest_event_id=null`；今日配额计实际送达 |
| `POST console/clock` | `ClockPatch` → `{world_state: WorldState}` | `400 INVALID_CLOCK_CONFIG`；整体合并和校验 |
| `POST console/player/move` | `{location_id: string}` → `{world_state, present_characters, journey_id, total_minutes, map_version, steps, world_time}` | 方案 B 同事务提交位置、世界钟与行程。重复到当前点耗时为零，`journey_id=null` |
| `POST console/settings/save` | `{world_settings?: WorldSettingsPatch, player_profile?: Partial<Omit<PlayerProfile, "id">>, enabled_modules?: Record<string, bool>, module_settings?: Record<string, JsonObject>}` → `{world_state, player_profile, enabled_modules, module_settings}` | `400 INVALID_SETTINGS` / `400 INVALID_CLOCK_CONFIG` / `403 DEBUG_MODE_REQUIRED` / `404 LOCATION_NOT_FOUND` |
| `GET console/snapshots` | 无 → `{items: SnapshotSummary[]}` | 含三类快照，按 `created_at_iso` 的时间降序、同刻按 `id` 降序 |
| `POST console/snapshots/create` | `{label: string}` → `{snapshot: SnapshotSummary}` | 标签非空，否则 `400 INVALID_REQUEST`；手动存档 `is_auto=false`，不参与轮转 |
| `POST console/snapshots/restore` | `{snapshot_id: string}` → `{restored_id: string, backup_id: string, warnings?: string[]}` | `400 INVALID_REQUEST` / `404 SNAPSHOT_NOT_FOUND` / `409 TICK_IN_PROGRESS`；缺失或推演中均不备份；无警告省略该键 |
| `POST console/snapshots/delete` | `{snapshot_id: string}` → `{deleted_id: string}` | `400 INVALID_REQUEST` / `400 AUTO_SNAPSHOT_PROTECTED` / `404 SNAPSHOT_NOT_FOUND` |
| `POST console/assets/upload` | `{filename, mime_type, data_base64}` → `{asset_name, asset_url, content_hash, size_bytes}` | `400 INVALID_ASSET` / `409 ASSET_HASH_COLLISION`；委派 [M1.4 素材](../04-assets/README.md) |
| `GET console/assets/get` | Query `{name: string}` → `{filename, mime_type, content_hash, size_bytes, data_url}` | `400 INVALID_ASSET_NAME` / `404 ASSET_NOT_FOUND` |
| `POST console/debug/channel/test` | `{character_id: string, binding_index?: int, send_handshake?: bool}` → `{ok: bool, latency_ms: int, detail_zh: string}` | `400 INVALID_REQUEST` / `400 INVALID_BINDING_INDEX` / `404 CHARACTER_NOT_FOUND`；预期探测失败 HTTP 200、`ok=false` |
| `POST console/debug/llm/test` | `{purpose: string}` → `{ok: bool, provider_id: string, latency_ms: int, sample_preview: string, detail_zh: string, usage?: TokenUsage}` | `400 INVALID_REQUEST` / `400 INVALID_LLM_PURPOSE`；预期探测失败 HTTP 200、`ok=false` |
| `GET console/debug/logs` | Query `{level?, module?, trace_id?, keyword?, limit?}` → `{items: LogRecord[], recent_error_count: int, log_file_size_bytes: int}` | `400 INVALID_REQUEST`；`limit` 默认 100、范围 `1..500` |
| `GET console/debug/logs/export` | 无 → `LogExport`：`{exported_at_iso, plugin_version, world_state_summary, manifest_summary, recent_logs, recent_traces, error_summary}` | 仅七键，完整类型和排序见 [M1.3 日志](../03-logger/README.md#4-详细功能规格与防踩坑红线) |
| `POST console/debug/logs/clear` | `{archive?: bool}` → `{cleared_count: int, archived_file?: string \| null}` | `400 INVALID_REQUEST`；默认归档，只回文件名；不归档只清内存和活动视图，不删磁盘历史 |

地图目录、路线预览及 Bridge 图片读取由 `ConsoleService` 提供。瓦片和叠加层的二进制 HTTP 路由由薄壳注册。首屏和状态显示 `map_status`，首屏的 `max_upload_bytes` 用于客户端上传前检查。 [地图 API](../../../arch/03_API_CONTRACT.md#3-版本地图与图片)

### Manifest 展开项

| 顶层键 | 冻结形状 |
|---|---|
| `contract_version` | `"2.0"` |
| `panels` | `UIPanelSpec[]`，每项 `id/title/icon/order/module_js/badge_key`；无角标用空串 |
| `modules` | 每项 `id/route_namespace/name/desc/enabled/settings_schema`，设置项为 `SettingFieldSpec[]` |
| `llm_purposes` | 每项 `key/label/desc` |
| `channels` | 每项 `channel_type/label/desc/enabled/supports_image` |
| `media_providers` | 每项 `provider_id/label/desc/enabled/media_types`（`string[]`） |
| `content_sources` | 每项 `source_type/label/desc/enabled/input_kind`（`"query"` / `"url"` / `"text"`） |

`SettingFieldSpec` 含 `key/label/description/field_type/default/options/min_val/max_val`；`field_type` 仅 `bool/int/float/string/text/select/time`，`options` 为 `{value: string, label: string}[]`，上下界允许 `null`。清单不返回拦截器、凭据或私有配置。

### 聚合、时钟与副作用边界

- `available_providers`: `{id: string, label: string, driver_type: string}[]`；`available_sessions`: `{session_umo: string, channel_type: string, label: string, bound_character_id: string | null}[]`，按 `(channel_type, session_umo)` 匹配启用绑定，未占用回 `null`。`badges` 精确为 `{pending_drafts: int, pending_todos: int, recent_errors: int}`；最近错误为过去 24 小时 `ERROR` 数，与 `recent_error_count` 同口径；`pending_todos` 数组只返回 `pending`，大区内节点与顶层扁平 `locations` 来自同一视图。
- `TokenUsage` 为 `{prompt_tokens: int, completion_tokens: int, total_tokens: int}`；`PurposeUsage = TokenUsage & {call_count: int}`；`LlmUsageToday = PurposeUsage & {date: DateYmd, by_purpose: Record<string, PurposeUsage>}`，从 `+08:00` 现实自然日账本读取，计实际发出的 Provider 调用（含重试/切换）；无用量回零及 `{}`。`low_power_mode` 为当前降频状态，不是配置开关；暂停仍返回计算出的 `effective_tick_interval_minutes`，但不调度常规心跳。
- `ClockPatch` 的 `clock_mode/speed_multiplier/tick_interval_minutes/low_power_enabled/low_power_idle_hours/low_power_multiplier` 全可选，默认依次为 `realtime/1.0/90/true/48/3.0`；空补丁不改。HTTP 只接受 `realtime/scaled/paused`，与内部 `accelerated` 互相投影，不改存储枚举。`scaled` 倍率 `1.0..48.0`；切回 `realtime` 归一为 1.0，显式非 1.0 拒绝；切至 `scaled` 或 `paused` 且省略倍率时保留原值。基础间隔 `5..1440`，巡航阈值为正整数，巡航倍数 `1.0..48.0`；玩家活动与派生间隔见 [M2.1](../../02-kernel-runtime/01-clock-and-weather/README.md#4-详细功能规格与防踩坑红线)。
- `WorldSettingsPatch` 含 `ClockPatch` 的六个字段，以及可选 `debug_mode/log_level/dry_run_mode/quiet_hours_start/quiet_hours_end/max_proactive_per_day/max_images_per_day/proactive_cooldown_minutes/max_unanswered_proactive/chat_idle_summary_minutes/model_routes`。热保存整体合并校验后原子提交，返回同一提交的状态。勿扰用 `HH:MM`，支持跨午夜，同值为关闭；文字/图片上限为 `0..30` / `0..15`，冷却 `5..1440`、未回复 `1..5`、闲置 `1..120`。`model_routes` 按键合并，仅注册用途和可用 Provider ID（空串跟随宿主）；`enabled_modules` 按键合并，`module_settings` 按模块 ID 和 `settings_schema[].key` 合并，单项整体替换。`player_profile.id` 不可改，`home_location_id` 必须存在，`ext` 传入时整体替换。关闭调试时关闭演练；显式启用演练要求合并后 `debug_mode=true`。
- `SnapshotSummary` 精确为 `{id, label, is_auto, created_at_iso, world_time_iso, tick_count}`，`is_auto` 为布尔值。恢复按 [M1.6](../06-database-and-snapshots/README.md) 互斥、先备份、再原子恢复，保留运行配置及应保留的素材引用、密钥和现实历史。
- 通道探测按原始数组的零基 `binding_index` 选最新启用项；省略优先启用主绑定，否则取首个启用项；无可用项或显式索引越界/停用为 `400 INVALID_BINDING_INDEX`。`send_handshake` 默认 `false`。连接、鉴权或握手失败仍为 HTTP 200。模型探测用途必须已注册；Provider 不可用、超时、拒绝或 JSON 不合法仍为 HTTP 200。未选 Provider 时 `provider_id=""`、无样本时 `sample_preview=""`，两个探测未发请求时 `latency_ms=0`；模型 `usage` 仅在上游报告时返回，样本和详情脱敏。

### 统一门禁与脱敏兜底

- 请求形状、类型或取值有误默认 `400 INVALID_REQUEST`，专用码优先；已知但停用卡带的业务路由 `409 MODULE_DISABLED`，不执行也不排队。全部 `console/debug/*`、`RouteSpec.require_debug=True` 及混合路由的特权参数，在副作用前统一做 `403 DEBUG_MODE_REQUIRED` 判定，提示“请先在设置中心开启「开发者调试模式」后再执行此操作”。
- 所有路由的未捕获异常由薄壳边界写可关联脱敏日志并真实返回 HTTP 500：`{"status":"error","code":"INTERNAL_ERROR","message":"服务内部异常，请查看调试日志"}`。即使调试开启也不回堆栈、密钥或原始请求/上游报文。预期的探测失败或业务拒绝不是 500。
- 所有响应（含 POST、嵌套 `ext`、日志及导出）递归脱敏；角色 `api_key` 未配置为 `""`、已配置固定为 `"***已配置***"`，其他秘密值掩码为 `"***REDACTED***"`。仅角色保存允许回传已配置掩码保留对应旧密钥，不能按数组下标误配；绑定冲突返回 `409 SESSION_BINDING_CONFLICT`，不变更原绑定。

## 5. 完成定义与验收标准（DoD）

- [ ] 逐一覆盖 主干 DTO，按契约断言准确键集、嵌套形状、类型、可空/可省略字段及短路径。核对 Manifest、首屏角标/会话/Provider、状态与现实日用量；验证时钟模式投影、巡航字段、移动幂等、热保存合并及失败无部分更新。
- [ ] 开关 `debug_mode` 验证全部调试路由、卡带 `require_debug` 和混合路由特权参数；403 不触发副作用。开启时验证两个探测的预期失败都返回 HTTP 200、`ok=false`，不是 500；验证日志三项 DTO、真实归档及失败状态。
- [ ] 核对快照 `400 AUTO_SNAPSHOT_PROTECTED`、`409 TICK_IN_PROGRESS`、`404 SNAPSHOT_NOT_FOUND`、备份与可选警告；核对素材上传/读取哈希与错误、绑定冲突保留原值、停用卡带不执行。
- [ ] 在 bootstrap、日志导出、保存和异常路径注入假密钥；即使调试开启，未捕获异常也须仅回固定 500 `INTERNAL_ERROR` JSON，脱敏日志可关联，不泄露堆栈或上游报文。原样掩码回传不覆盖旧值，合法新密钥可替换。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

M1.1～M1.4、M1.6 先合并，再合服务层；M2/M7 后续做注入和真实 HTTP 接线。推送前交用户审阅确认，PR 附离线状态码和字段矩阵证据并注明合并顺序，不附内部审阅文本。
