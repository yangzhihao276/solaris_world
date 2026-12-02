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

| 方法与短路径 | 输入 → 返回/动作 |
|---|---|
| `GET console/manifest` | Registry 七字段清单，动态渲染能力 |
| `GET console/bootstrap` | `world_state/player_profile/regions/locations/characters/relations/active_arcs/pending_todos/available_providers/available_sessions/badges`；角标含待审批草案与近 24 小时错误，首屏只需 Manifest + Bootstrap |
| `GET console/status` | `tick_count/tick_running/debug_mode/world_time_iso/global_weather/latest_event_id/today_proactive_count/today_image_count/recent_error_count`；两类当日计数按现实自然日 |
| `POST console/clock` | `{clock_mode,speed_multiplier?,tick_interval_minutes?}` → `world_state`；1x、1x～48x、暂停，心跳间隔按现实时间 |
| `POST console/player/move` | `{location_id}` → `{world_state,present_characters}`；只响应玩家明确移动请求 |
| `POST console/settings/save` | `{world_settings?,player_profile?,enabled_modules?,module_settings?}` → 热生效，含路由、勿扰/闲置、日志/调试、玩家、模块开关及设置，无需重启 |
| `GET console/snapshots` | `{items[{id,label,is_auto,created_at_iso,world_time_iso,tick_count}]}` |
| `POST console/snapshots/create` | `{label}` → 手动存档元信息，永久保留 |
| `POST console/snapshots/restore` | `{snapshot_id}` → `{restored_id,backup_id}`；先检查存在，否则 404 不建备份；按数据库读档归属恢复，不回退密钥、配置、素材引用和已送达日志 |
| `POST console/snapshots/delete` | `{snapshot_id}` → `{deleted_id}`；仅手动存档，缺失 404 |
| `POST console/assets/upload` | `{filename,mime_type,data_base64}` → `{asset_name,asset_url,size_bytes}`；委派素材服务校验 |
| `GET console/assets/get` | Query `name` → `{filename,mime_type,data_url}` |
| `POST console/debug/channel/test` | `{character_id,binding_index?,send_handshake?}` → `{ok,latency_ms,detail_zh}`；用最新绑定按次探测，可选握手 |
| `POST console/debug/llm/test` | `{purpose}` → `{ok,provider_id,latency_ms,sample_preview,detail_zh}`；允许任意注册用途 |
| `GET console/debug/logs` | Query `level?/module?/trace_id?/keyword?/limit=100` → `{items,recent_error_count,log_file_size_bytes}` |
| `GET console/debug/logs/export` | 脱敏排障包：插件/契约版本、状态/启用卡带、近 300 条日志与全部近期错误堆栈 |
| `POST console/debug/logs/clear` | `{archive?:bool}` → `{cleared_count,archived_file?}`；默认归档，否则只清环 |

- 统一读取当前 `debug_mode`，默认关闭；所有 `console/debug/*` 及 `RouteSpec.require_debug=True` 都走同一判定，未开启必须在任何业务副作用前返回 `403 DEBUG_MODE_REQUIRED`，提示“请先在设置中心开启「开发者调试模式」后再执行此操作”。
- 所有 GET、日志、导出及返回的敏感配置递归脱敏；角色通道密钥仅显示 `***已配置***` 或约定的 `***REDACTED***` 掩码。保存原样传回 `***已配置***` 时借助最新原值保留，绝不覆盖真实凭据；新密钥经校验后才替换。绑定事务冲突按 `409 SESSION_BINDING_CONFLICT` 透传，不能误报成功。

## 5. 完成定义与验收标准（DoD）

- [ ] 离线逐个覆盖 17 条主干/调试路由，断言输入、必要返回字段、短路径/命名空间、真实状态契约与大白话中文错误；首屏、现实日计数、时钟/移动/热保存及可用会话和 Provider 接入正确。
- [ ] 每个调试接口和 `require_debug` 卡带路由分别验证关/开，403 未触发测速、握手或清日志；开启时探测传入最新绑定，日志清空/归档、过滤和导出完整。
- [ ] 验证读档先验存在性、回滚前备份、手动删除与缺失 404，素材接口验证返回与非法输入映射；绑定冲突按 409 且原值不变。
- [ ] 在 bootstrap、GET/日志导出、保存和异常路径注入假密钥，断言无泄露；掩码回传不覆盖原值，真实新值可热替换。
- [ ] 按 CPU 和可用内存动态调整验证并发，保持峰值内存 **<90%**。当前用已有测试和离线命令/脚本逐项留证，是否将 `tests/test_m*.py` 入库由用户明确确认。

## 6. GitHub 分派与 PR 规范

M1.1～M1.4、M1.6 先合并，再合服务层；M2/M7 后续做注入和真实 HTTP 接线。推送前交用户审阅确认，PR 附离线状态码和字段矩阵证据并注明合并顺序，不附内部审阅文本。
