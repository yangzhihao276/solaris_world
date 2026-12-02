# 《索拉里斯世界引擎》v2.0 可插拔前后端通信契约（API_CONTRACT）

> 契约版本：`CONTRACT_VERSION = "2.0"`
> 后端完整路由前缀：`/astrbot_plugin_solaris_world/console`
> 前端调用短路径前缀：`console`（**不带插件名，不带开头斜杠**，由 AstrBot Bridge SDK 自动补齐插件名前缀）
> 通信方式：AstrBot v4 原生 `window.AstrBotPluginPage` Bridge SDK（自动复用 AstrBot 后台鉴权，零 nginx 改动）
> 扩展原则：**微内核提供稳定主干接口 + `GET console/manifest` 动态能力清单 + 卡带命名空间 `console/mod/<route_namespace>/*`（`route_namespace` 统一不带 `mod_` 前缀），以后新增任意卡带都不破坏已有接口。**

---

## 一、AstrBot v4 前后端真实接线规范与统一响应（自包含，已实查验证）

### 1. 路径映射铁律（防「双 `/console`」与「带不带 `mod_`」404 坑）

| 场景 | 后端 `register_web_api` 注册的完整路径 | 前端 `Bridge SDK` 传入的短路径 |
|---|---|---|
| 微内核主干接口 | `/astrbot_plugin_solaris_world/console/manifest` | `"console/manifest"` |
| 开发者调试接口 | `/astrbot_plugin_solaris_world/console/debug/logs` | `"console/debug/logs"` |
| 卡带业务接口 | `/astrbot_plugin_solaris_world/console/mod/<route_namespace>/<sub_path>` | `"console/mod/<route_namespace>/<sub_path>"` |
| 示例（导演推进） | `/astrbot_plugin_solaris_world/console/mod/director/tick` | `"console/mod/director/tick"` |

> **命名铁律**：每张业务卡带的 `WorldModule.route_namespace` 统一**去掉 `mod_` 前缀**，首发 6 张卡带的命名空间固定为：`world_packs`、`director`、`chat_bridge`、`content_compiler`、`proactive`、`visual_nai`。

### 2. 后端 AstrBot v4 Web API 注册与响应规范（实查 AstrBot `4.30.0-beta.2`）
- **注册签名**：`self.context.register_web_api(full_path, handler, ["GET"], "中文接口说明")`——注意第 3 参数 `methods` **必须是列表**（如 `["GET"]` 或 `["POST"]`），禁止传字符串；
- **读入参**：处理函数为**无参异步函数**，使用 `from astrbot.api.web import request as web_request` 读取 Query 参数（`dict(web_request.args)` 或 `web_request.args.get("name", "")`）与 JSON 请求体（`await web_request.json(default={})`）；
- **返回真实 HTTP 状态码**：使用 `from fastapi.responses import JSONResponse`（或 `astrbot.api.web.json_response` / `error_response`）将卡带 `RouteSpec` handler 返回的 `(status_code, data_or_err)` 包装为真实 HTTP 200 / 400 / 403 / 404 / 409 响应（严禁把错误字典直接以 HTTP 200 返回！）。

### 3. 前端 Bridge SDK 标准封装示例（自包含模板 · 实查 `plugin_page_bridge.js`）
> 以下为经实查验证的 `views/world_console/js/api.js` 参考写法，`window.AstrBotPluginPage.apiGet(endpoint, params)` 原生支持第 2 个查询参数对象 `params`，无需翻阅其他插件源码：

```javascript
async function getBridge() {
  const deadline = Date.now() + 6000;
  while (!window.AstrBotPluginPage && Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 100));
  }
  if (!window.AstrBotPluginPage) {
    throw new Error("AstrBot Bridge SDK 未就绪，请从 AstrBot 后台插件页打开控制台");
  }
  await window.AstrBotPluginPage.ready();
  return window.AstrBotPluginPage;
}

function unwrap(resp) {
  // 兼容 Bridge 外层包裹，同时透传后端统一 {status, data, code, message} 结构
  if (resp && typeof resp === "object" && "data" in resp && !("status" in resp)) {
    return resp.data;
  }
  return resp || {};
}

export async function apiGet(endpoint, params = undefined) {
  const bridge = await getBridge();
  const res = unwrap(await bridge.apiGet(endpoint, params));
  if (res.status === "error") throw Object.assign(new Error(res.message || "请求失败"), res);
  return res.data;
}

export async function apiPost(endpoint, body = {}) {
  const bridge = await getBridge();
  const res = unwrap(await bridge.apiPost(endpoint, body));
  if (res.status === "error") throw Object.assign(new Error(res.message || "操作失败"), res);
  return res.data;
}
```

### 4. 统一响应包裹与安全脱敏约定

#### 成功包裹（HTTP 200）
```json
{
  "status": "ok",
  "data": { ... },
  "server_time_iso": "2026-12-02T19:00:00+08:00"
}
```

#### 错误包裹（HTTP 400 / 403 / 404 / 409 / 500）
```json
{
  "status": "error",
  "code": "TICK_IN_PROGRESS",
  "message": "世界正在推演中，请稍候片刻再操作"
}
```
- **中文友好**：`message` 必须为萌新能看懂的大白话中文提示；
- **调试模式门禁**：所有 `console/debug/*` 接口（及 `RouteSpec.require_debug=True` 的卡带路由）在 `debug_mode=False` 时强制拒绝，返回 `HTTP 403` 与 `code: "DEBUG_MODE_REQUIRED"`（提示“请先在设置中心开启「开发者调试模式」后再执行此操作”）；
- **密钥安全脱敏**：所有 `GET` 接口、日志查询与排障导出包中，`channel_bindings[].api_key` 及任何 `token`/`secret` 统一脱敏为 `"***已配置***"` / `"***REDACTED***"`；保存时若前端原样回传 `"***已配置***"`，后端保留原密钥不覆盖。

---

## 二、微内核主干接口（由 `kernel/console_service.py` 与 `kernel/assets.py` 实现）

### 1. 能力清单与首屏聚合（前端启动仅需 2 次轻请求秒开）
| 方法与短路径 | 作用说明 | 核心返回字段 |
|---|---|---|
| `GET console/manifest` | **动态能力清单**（前端外壳靠它自动渲染导航菜单、设置项、模型用途、可用通道/媒体/采集源） | `contract_version`, `panels: UIPanelSpec[]`, `modules: [{id, route_namespace, name, desc, enabled, settings_schema: SettingFieldSpec[]}]`, `llm_purposes: [{key, label, desc}]`, `channels[]`, `media_providers[]`, `content_sources[]` |
| `GET console/bootstrap` | **首屏数据聚合**（一次拿全初始渲染状态） | `world_state`, `player_profile`, `regions[]`, `locations[]`, `characters[]`, `relations[]`, `active_arcs[]`, `pending_todos[]`, `available_providers[]`, `available_sessions[]`（供萌新下拉点选 AstrBot 会话绑定）, `badges`（待审批草案数、近 24 小时报错数 `recent_error_count`） |
| `GET console/status` | 轻量轮询增量检查 | `tick_count`, `tick_running`, `debug_mode`, `world_time_iso`, `global_weather`, `latest_event_id`, `today_proactive_count`（按现实自然日）, `today_image_count`（按现实自然日）, `recent_error_count` |

### 2. 时间控制、玩家位置、自由设置、时光机存档与本地素材托管
| 方法与短路径 | 作用说明 | 请求参数 / 核心返回 |
|---|---|---|
| `POST console/clock` | 切换时间模式（现实同步 / 倍速 1x～48x / 暂停）与现实心跳间隔 | `{clock_mode, speed_multiplier?, tick_interval_minutes?}` → `world_state` |
| `POST console/player/move` | 移动玩家在地图上的当前位置 | `{location_id}` → `{world_state, present_characters[]}` |
| `POST console/settings/save` | **统一设置中心热保存**（动态用途模型切换、防打扰与闲置反哺分钟数、`debug_mode` 与 `log_level`、玩家身份、卡带启停开关、各卡带自定义设置） | `{world_settings?, player_profile?, enabled_modules?, module_settings?}` → 热生效无需重启 |
| `GET console/snapshots` | 获取时光机存档列表（含 `is_auto` 标记，自动快照保留最近 14 份） | `{items[{id, label, is_auto, created_at_iso, world_time_iso, tick_count}]}` |
| `POST console/snapshots/create` | 手动创建时光机存档（手动快照永久保留） | `{label}` → 新快照信息 |
| `POST console/snapshots/restore` | 一键读档回滚（先校验快照存在，不存在返回 `404`；回滚前自动生成安全备份；严格按 `02` 的 16 表归属清单只回滚剧情数据，保留运行配置、通道密钥、本地素材路径与已送达日志） | `{snapshot_id}` → `{restored_id, backup_id}` |
| `POST console/snapshots/delete` | 删除指定手动时光机存档（快照不存在返回 `404`） | `{snapshot_id}` → `{deleted_id}` |
| `POST console/assets/upload` | **本地素材上传**（由 `kernel/assets.py` 处理；支持 `png/jpg/jpeg/webp`，限制 **Base64 解码后真实字节 ≤ 5MB**，严格校验真实文件头魔数与防路径穿越；反代需允许 ≥ 10MB 请求体，目标主机已实查 `100m`） | `{filename, mime_type, data_base64}` → `{asset_name, asset_url: "asset://<asset_name>", size_bytes}` |
| `GET console/assets/get` | **本地素材读取**（传 Query `{name: "<asset_name>"}`，走 Bridge SDK 返回 `data_url`，前端内存缓存秒开、永不 401/裂图） | Query: `name` → `{filename, mime_type, data_url}` |

### 3. 开发者调试工具与结构化日志接口（需开启 `debug_mode = True` 方可调用，否则 `403`）
| 方法与短路径 | 作用说明 | 请求参数 / 核心返回 |
|---|---|---|
| `POST console/debug/channel/test` | **一键测试通信通道**（读取该角色最新 `ChannelBinding` 传给无状态通道适配器实时探测，热改 Key 立刻生效，可选发握手测试消息） | `{character_id, binding_index?, send_handshake?: bool}` → `{ok, latency_ms, detail_zh}` |
| `POST console/debug/llm/test` | **一键测速模型**（检验指定用途模型能否正常返回结构化 JSON 与响应耗时） | `{purpose: "director" \| "actor" \| "compiler" \| string}` → `{ok, provider_id, latency_ms, sample_preview, detail_zh}` |
| `GET console/debug/logs` | **结构化实时日志查询**（从内存环/滚动 JSONL 快速筛选） | Query: `level?`, `module?`, `trace_id?`, `keyword?`, `limit=100` → `{items: LogRecord[], recent_error_count, log_file_size_bytes}` |
| `GET console/debug/logs/export` | **一键导出全自动脱敏排障包**（供萌新直接发给 AI 定位 Bug，零密钥泄露） | 返回 JSON 排障包（插件/契约版本、脱敏 `world_state`、启用卡带、最近 300 条日志与全部近期 `ERROR` 堆栈） |
| `POST console/debug/logs/clear` | **清空日志视图并可选归档**：清空内存日志环；`archive=True`（默认）时将当前 `.jsonl` 日志文件重命名加时间戳归档并新开空文件；`archive=False` 时仅清内存不删历史磁盘文件 | `{archive?: bool}` → `{cleared_count, archived_file?: str}` |

---

## 三、首发 6 张卡带的命名空间接口（全部通过 `web_routes()` + `RouteSpec` 声明）

### 1. 世界内容包卡带（`mod_world_packs` · `route_namespace="world_packs"`）
- `POST console/mod/world_packs/region/save` — 新增/编辑大区（自动锁定人工改过的字段，支持 `"asset://..."` 本地底图）
- `POST console/mod/world_packs/location/save` — 新增/编辑地图节点坐标与连线；**同时支持单个节点对象或 `{locations: [{id, x, y, ...}, ...]}` 批量数组保存**（供地图「✨ 一键自动舒展排版」一次提交）
- `POST console/mod/world_packs/location/delete` — 删除节点并清理相连边
- `POST console/mod/world_packs/character/save` — 新增/编辑角色档案、切换活跃层级、修改衣橱或增删 `channel_bindings`（事务内校验同一 `channel_type` 下启用且非空的 `bound_session_umo` 唯一归属 1 个角色，停用不占名额，冲突保留原绑定并返回 `409 SESSION_BINDING_CONFLICT`）
- `POST console/mod/world_packs/relation/save` — 上帝视角手动微调关系阶段/好感/信任/标签（严格遵守 `source_id=角色, target_id="player"` 或角色互评方向）
- `GET  console/mod/world_packs/export` — 一键导出全部世界内容包 JSON 备份

### 2. 世界导演卡带（`mod_director` · `route_namespace="director"`）
- `POST console/mod/director/tick` — 立即推进一次世界演化（互斥锁保护，`409` 防重复；入参支持 `{force_proactive?, dry_run?}`，其中 `dry_run` 与强推控制由调试模式解锁）
- `POST console/mod/director/god_drop` — 造物主空投突发事件（`{location_id?, title, description, trigger_now?}`）
- `POST console/mod/director/prologue` — 手动触发或重置第 0 幕序幕（重置已完成的序幕需开启 `debug_mode` 防误点）
- `GET  console/mod/director/events` — 分页/筛选查询世界编年史与后台微型剧场（`page, page_size, region_id, character_id, category, milestone_only`，按 `event_participants` 索引加速筛选，返回含 `scene_mode` 与 `planned_moves`；仅 `debug_mode=True` 时完整展开底层 `trace`）
- `GET  console/mod/director/diaries` — 分页查看角色私密日记（`character_id, page, page_size`）

### 3. 对话与待办卡带（`mod_chat_bridge` · `route_namespace="chat_bridge"`）
- `GET  console/mod/chat_bridge/todos` — 查看玩家与角色的约定待办（支持按 `character_id`、`status` 筛选）
- `POST console/mod/chat_bridge/todo/save` — 手动新增、完成或取消待办

### 4. 内容采集编译器卡带（`mod_content_compiler` · `route_namespace="content_compiler"`）
- `POST console/mod/content_compiler/compile` — 发起采集与 AI 编译（`{draft_type, source_type, query_or_url_or_text, extra_notes?}`，抓取 URL 内置防 SSRF 与大小/超时限制）→ 返回草案 + Diff 对比
- `GET  console/mod/content_compiler/drafts` — 获取待审批草案列表
- `POST console/mod/content_compiler/commit` — 审批入库（接受微调后的 JSON，严格保护已有 `locked_fields`）
- `POST console/mod/content_compiler/discard` — 丢弃草案

### 5. 主动聊天卡带（`mod_proactive` · `route_namespace="proactive"`）
- `GET  console/mod/proactive/logs` — 只读分页查询主动联系发送、演练预览与跳过原因记录（Query: `character_id?, status?, wall_date?, page=1, page_size=20` → `{items[], total}`，清晰展示“发了什么”或“为何未发：勿扰/冷却/达上限/连续未回复”）
- `GET  console/mod/proactive/quota` — 查询当日（现实墙钟）全局主动消息与发图配额占用，以及各主角色当前冷却剩余分钟与连续未回复次数

### 6. NAI 视觉生图卡带（`mod_visual_nai` · `route_namespace="visual_nai"`）
- `GET  console/mod/visual_nai/logs` — 只读分页查询配图生成、发送与降级记录（Query: `character_id?, status?, wall_date?, page=1, page_size=20` → `{items[], total}`，含 `event_id`、生成的场景提示词摘要、结果状态、降级原因与 `trace_id`）

> **未来扩展示例**：以后如果你加一张 `mod_moments`（朋友圈）或 `mod_memory_recall`（旧事检索）卡带，它只需声明 `route_namespace="moments"`、在 `web_routes()` 里返回 `RouteSpec` 列表、在 `register_routes(bus)` 里订阅事件，并在 `manifest` 里声明 UI 面板，前端外壳就会自动挂载进顶部导航，**零改动任何已有接口与外壳代码**！
