# 《索拉里斯世界引擎》v2.0 可插拔前后端通信契约（API_CONTRACT）

> 契约版本：`CONTRACT_VERSION = "2.0"`
> 路由前缀：`/astrbot_plugin_solaris_world/console`
> 通信方式：AstrBot 原生 `window.AstrBotPluginPage` Bridge SDK（自动复用 AstrBot 鉴权，零 nginx 改动）
> 扩展原则：**微内核提供稳定主干接口 + `GET console/manifest` 动态能力清单 + 卡带命名空间 `/console/mod/<module_id>/*`，以后新增任意卡带都不破坏已有接口。**

---

## 一、统一响应与安全脱敏约定

### 成功包裹（HTTP 200）
```json
{
  "status": "ok",
  "data": { ... },
  "server_time_iso": "2026-12-01T23:40:00+08:00"
}
```

### 错误包裹（HTTP 400 / 403 / 404 / 409 / 500）
```json
{
  "status": "error",
  "code": "TICK_IN_PROGRESS",
  "message": "世界正在推演中，请稍候片刻再操作"
}
```
- **中文友好**：`message` 必须为萌新能看懂的大白话中文提示；
- **调试模式门禁**：所有 `/console/debug/*` 诊断测试接口在 `debug_mode=False` 时强制拒绝，返回 `HTTP 403` 与 `code: "DEBUG_MODE_REQUIRED"`（提示“请先在设置中心开启「开发者调试模式」后再执行此操作”）；
- **密钥安全脱敏**：所有 `GET` 接口、日志查询与排障导出包中，`channel_bindings[].api_key` 及任何 `token`/`secret` 统一脱敏为 `"***已配置***"` / `"***REDACTED***"`；保存时若前端原样回传 `"***已配置***"`，后端保留原密钥不覆盖。

---

## 二、微内核主干接口（永远稳定）

### 1. 能力清单与首屏聚合（前端启动仅需 2 次轻请求秒开）
| 方法与短路径 | 作用说明 | 核心返回字段 |
|---|---|---|
| `GET console/manifest` | **动态能力清单**（前端外壳靠它自动渲染导航菜单、设置项、可用通道/媒体/采集源） | `contract_version`, `panels: UIPanelSpec[]`, `modules: [{id, name, desc, enabled, settings_schema: SettingFieldSpec[]}]`, `llm_purposes: [{key, label, desc}]`, `channels[]`, `media_providers[]`, `content_sources[]` |
| `GET console/bootstrap` | **首屏数据聚合**（一次拿全初始渲染状态） | `world_state`, `player_profile`, `regions[]`, `locations[]`, `characters[]`, `relations[]`, `active_arcs[]`, `pending_todos[]`, `available_providers[]`, `available_sessions[]`（供萌新下拉点选 AstrBot 会话绑定）, `badges`（待审批草案数、近 24 小时报错数 `recent_error_count`） |
| `GET console/status` | 轻量轮询增量检查 | `tick_count`, `tick_running`, `debug_mode`, `world_time_iso`, `global_weather`, `latest_event_id`, `today_proactive_count`, `today_image_count`, `recent_error_count` |

### 2. 时间控制、玩家位置、自由设置与时光机存档
| 方法与短路径 | 作用说明 | 请求参数 / 核心返回 |
|---|---|---|
| `POST console/clock` | 切换时间模式（现实同步 / 倍速 / 暂停）与心跳间隔 | `{clock_mode, speed_multiplier?, tick_interval_minutes?}` → `world_state` |
| `POST console/player/move` | 移动玩家在地图上的当前位置 | `{location_id}` → `{world_state, present_characters[]}` |
| `POST console/settings/save` | **统一设置中心热保存**（三用途/动态用途模型切换、防打扰参数、`debug_mode` 与 `log_level`、玩家身份、卡带启停开关、各卡带自定义设置） | `{world_settings?, player_profile?, enabled_modules?, module_settings?}` → 热生效无需重启 |
| `GET console/snapshots` | 获取时光机存档列表 | `{items[{id, label, created_at_iso, tick_count}]}` |
| `POST console/snapshots/create` | 手动创建时光机存档 | `{label}` → 新快照信息 |
| `POST console/snapshots/restore` | 一键读档回滚（先校验快照存在，不存在返回 `404`；回滚前自动生成安全备份；**仅回滚剧情数据，保留运行配置、Bot 密钥与已送达日志**） | `{snapshot_id}` → `{restored_id, backup_id}` |
| `POST console/assets/upload` | **本地素材上传**（角色头像 / 大区手绘底图，限 `png/jpg/webp` ≤ 5MB，防路径穿越；走 Bridge SDK JSON 传 Base64，零鉴权问题） | `{filename, mime_type, data_base64}` → `{asset_name, size_bytes}` |
| `GET console/assets/get` | **本地素材读取**（Query `?name=<filename>`，走 Bridge SDK 返回 `data_url`，前端内存缓存秒开、永不 401/裂图） | Query: `name` → `{filename, mime_type, data_url}` |

### 3. 开发者调试工具与结构化日志接口（需开启 `debug_mode = True` 方可调用，否则 `403`）
| 方法与短路径 | 作用说明 | 请求参数 / 核心返回 |
|---|---|---|
| `POST console/debug/channel/test` | **一键测试通信通道**（读取该角色最新 `ChannelBinding` 传给无状态通道适配器实时探测，热改 Key 立刻生效，可选发握手测试消息） | `{character_id, binding_index?, send_handshake?: bool}` → `{ok, latency_ms, detail_zh}` |
| `POST console/debug/llm/test` | **一键测速模型**（检验指定用途模型能否正常返回结构化 JSON 与响应耗时） | `{purpose: "director" \| "actor" \| "compiler" \| string}` → `{ok, provider_id, latency_ms, sample_preview, detail_zh}` |
| `GET console/debug/logs` | **结构化实时日志查询**（从内存环/滚动 JSONL 快速筛选） | Query: `level?`, `module?`, `trace_id?`, `keyword?`, `limit=100` → `{items: LogRecord[], recent_error_count, log_file_size_bytes}` |
| `GET console/debug/logs/export` | **一键导出全自动脱敏排障包**（供萌新直接发给 AI 定位 Bug，零密钥泄露） | 返回 JSON 排障包（插件/契约版本、脱敏 `world_state`、启用卡带、最近 300 条日志与全部近期 `ERROR` 堆栈） |
| `POST console/debug/logs/clear` | 归档并清空当前日志视图 | `{archive?: bool}` → `{cleared_count}` |

---

## 三、首发 6 张卡带的命名空间接口（未来新卡带照此格式自由扩展）

### 1. 世界内容包卡带（`mod_world_packs`）
- `POST console/mod/world_packs/region/save` — 新增/编辑大区（自动锁定人工改过的字段）
- `POST console/mod/world_packs/location/save` — 新增/编辑/拖拽保存地图节点坐标与连线
- `POST console/mod/world_packs/location/delete` — 删除节点并清理相连边
- `POST console/mod/world_packs/character/save` — 新增/编辑角色档案、切换活跃层级、修改衣橱或增删 `channel_bindings`（事务内校验同一 `channel_type` 下非空 `bound_session_umo` 唯一归属 1 个角色，冲突保留原绑定并返回 `409 SESSION_BINDING_CONFLICT`）
- `POST console/mod/world_packs/relation/save` — 上帝视角手动微调关系阶段/好感/信任/标签
- `GET  console/mod/world_packs/export` — 一键导出全部世界内容包 JSON 备份

### 2. 世界导演卡带（`mod_director`）
- `POST console/mod/director/tick` — 立即推进一次世界演化（互斥锁保护，`409` 防重复；入参支持 `{force_proactive?, dry_run?}`，其中 `dry_run` 预览与强推控制由调试模式解锁，演练模式下仅预览待发消息与配图提示词，不真发手机）
- `POST console/mod/director/god_drop` — 造物主空投突发事件（`{location_id?, title, description, trigger_now?}`）
- `POST console/mod/director/prologue` — 手动触发或重置第 0 幕序幕（调月莉音终端加密信号初遇；重置已完成的序幕需开启 `debug_mode` 防误点）
- `GET  console/mod/director/events` — 分页/筛选查询世界编年史与后台微型剧场（`page, page_size, region_id, character_id, category, milestone_only`，按 `event_participants` 索引加速筛选，返回含 `scene_mode` 与 `planned_moves`；仅 `debug_mode=True` 时完整展开底层 `trace`）
- `GET  console/mod/director/diaries` — 分页查看角色私密日记（`character_id, page, page_size`）

### 3. 对话与待办卡带（`mod_chat_bridge`）
- `GET  console/mod/chat_bridge/todos` — 查看玩家与角色的约定待办
- `POST console/mod/chat_bridge/todo/save` — 手动新增、完成或取消待办

### 4. 内容采集编译器卡带（`mod_content_compiler`）
- `POST console/mod/content_compiler/compile` — 发起采集与 AI 编译（`{draft_type, source_type, query_or_url_or_text, extra_notes?}`）→ 返回草案 + Diff 对比
- `GET  console/mod/content_compiler/drafts` — 获取待审批草案列表
- `POST console/mod/content_compiler/commit` — 审批入库（接受微调后的 JSON，严格保护已有 `locked_fields`）
- `POST console/mod/content_compiler/discard` — 丢弃草案

> **未来扩展示例**：以后如果你加一张 `mod_moments`（朋友圈）或 `mod_memory_recall`（旧事检索）卡带，它只需在自己的 `web_routes()` 里声明 `GET console/mod/moments/feed` 和 `POST console/mod/moments/comment`（由 `main.py` 统一挂到 AstrBot Web API），在 `register_routes(bus)` 里订阅事件，并在 `manifest` 里声明一个 `{id: "moments", title: "索拉里斯动态", module_js: "./js/panels/moments.js"}`，前端外壳就会自动把它挂载进顶部导航，**零改动任何已有接口与外壳代码**！
