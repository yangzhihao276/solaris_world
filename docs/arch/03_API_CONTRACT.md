# 《索拉里斯世界引擎》v2.0 可插拔前后端通信契约（API_CONTRACT）

> - 契约版本：`CONTRACT_VERSION = "2.0"`
> - 后端完整前缀：`/astrbot_plugin_solaris_world/console`
> - 前端短路径：`console/...`（不带插件名，不带开头斜杠，由 AstrBot Bridge SDK 自动补齐插件名前缀）
> - **M1/M6 以本文的 HTTP DTO 为准**；[数据契约](./02_DATA_CONTRACT.md)约束存储与内部事件。两者命名不同时在 API 边界显式投影，不向前端透传存储对象。

## 一、AstrBot v4 接线、统一响应与 DTO 约定

### 1. 路由注册

| 场景 | `register_web_api` 完整路径 | `window.AstrBotPluginPage` 短路径 |
|---|---|---|
| 主干 | `/astrbot_plugin_solaris_world/console/manifest` | `console/manifest` |
| 调试 | `/astrbot_plugin_solaris_world/console/debug/logs` | `console/debug/logs` |
| 卡带 | `/astrbot_plugin_solaris_world/console/mod/<route_namespace>/<sub_path>` | `console/mod/<route_namespace>/<sub_path>` |

- `self.context.register_web_api(full_path, handler, ["GET"], "中文接口说明")` 的第三个参数是方法列表。JSON 接口读取 `request.query`（兼容 `request.args`）或 `await request.json(default={})`，用 `JSONResponse` 返回真实 HTTP 状态。瓦片和叠加层的直接 HTTP 接口接收路径参数并在成功时返回图片。
- 首发卡带命名空间固定为 `world_packs`、`director`、`chat_bridge`、`content_compiler`、`proactive`、`visual_nai`，不带 `mod_`。各卡带 `web_routes()` 返回 `RouteSpec`，`path` 仅填相对尾段；handler 返回 `(http_status, data_or_error)`。

### 2. 响应、门禁与脱敏

- 成功统一为 HTTP `200`：`{"status":"ok","data":{...},"server_time_iso":"2026-12-02T19:00:00+08:00"}`。`data` 按各节定义，不额外包一层。诊断接口完成探测而得出 `ok: false` 仍为成功响应；不把业务拒绝伪装成 HTTP 200。
- 可预期的业务拒绝统一为真实 HTTP 状态码及 `{ "status": "error", "code": "TICK_IN_PROGRESS", "message": "世界正在推演中，请稍候片刻再操作" }`。`message` 是面向玩家的中文说明，不透传异常字符串或第三方原始报文。
- **P0-5：所有路由统一兜底**。在薄壳注册的 API 边界捕获未被业务处理的异常，用结构化调试日志记录可关联的脱敏详情；HTTP 必须返回 **`500`**，JSON 固定为 **`{"status": "error", "code": "INTERNAL_ERROR", "message": "服务内部异常，请查看调试日志"}`**。即使在调试态，该响应也绝不包含堆栈、密钥或原始请求/上游报文。
- 请求 DTO 形状、类型、取值校验失败默认 `400 INVALID_REQUEST`，下文另有专用错误码时优先使用专用码。所有 `console/debug/*` 和 `RouteSpec.require_debug=True` 的接口共用 `403 DEBUG_MODE_REQUIRED`；混合用途接口也必须在副作用发生前对其特权参数做同样校验。提示：“请先在设置中心开启「开发者调试模式」后再执行此操作”。已知但停用卡带的业务路由统一返回 `409 MODULE_DISABLED`，不执行、不排队。
- 所有响应（含 POST、嵌套 `ext`、日志与导出）递归脱敏。角色响应的 `api_key` 未配置时为 `""`，已配置时固定为 `"***已配置***"`，其他秘密值统一掩码 `"***REDACTED***"`。仅角色保存接口允许以 `"***已配置***"` 原样回传以保留既有密钥；导出内容包省略所有实际通道绑定（`channel_bindings: []`）。受调试门禁保护的日志/排障 DTO 可含经过脱敏的堆栈，普通响应不含堆栈。

### 3. 前端 `api.js` 参考封装

`apiGet(endpoint, params)` 把查询对象作为 Bridge SDK 的第二个参数。成功只返回 `data`；失败抛出 `Error`，可直接读取其 `{status: "error", http_status, code, message}`。Bridge 可能通过 Promise reject 抛出非 2xx，错误体和 HTTP 状态也可能位于不同的包装层。`http_status` 在 SDK 未提供或无法恢复时为 `null`，不凭空模拟 HTTP 状态；SDK 若彻底丢弃了响应体，只能显示本地中文兜底。

```javascript
async function getBridge() {
  const deadline = Date.now() + 6000;
  while (!window.AstrBotPluginPage && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  if (!window.AstrBotPluginPage) {
    throw {
      status: "error",
      code: "BRIDGE_NOT_READY",
      message: "AstrBot Bridge SDK 未就绪，请从 AstrBot 后台插件页打开控制台",
    };
  }
  await window.AstrBotPluginPage.ready();
  return window.AstrBotPluginPage;
}

function readJson(value) {
  // 兼容 SDK 把 JSON 响应序列化成 err.body 或 err.message 字符串；普通文本原样返回。
  if (typeof value !== "string" || !value.trimStart().startsWith("{")) return value;
  try { return JSON.parse(value); } catch { return value; }
}

function readHttpStatus(value) {
  const status = typeof value === "string" && /^\d{3}$/.test(value) ? Number(value) : value;
  return Number.isInteger(status) && status >= 400 && status <= 599 ? status : null;
}

export async function normalizeBridgeError(err) {
  const queue = [err];
  const seen = new Set();
  let backend = null;
  let httpStatus = null;
  let textStatus = null;
  for (let i = 0; i < queue.length && i < 32; i += 1) {
    const value = readJson(queue[i]);
    if (typeof value === "string") {
      // 兼容 SDK 只给出 HTTP 文本或附带 JSON 后缀的 Error.message，不回显原始文本。
      const match = value.match(/\b(?:HTTP(?:\/\d(?:\.\d)?)?\s+|status(?: code)?\s*[:=]?\s*)([45]\d\d)\b/i);
      textStatus ??= readHttpStatus(match?.[1]);
      const jsonStart = value.indexOf("{");
      if (jsonStart > 0) queue.push(value.slice(jsonStart));
      continue;
    }
    if (!value || typeof value !== "object" || seen.has(value)) continue;
    seen.add(value);
    const status = readHttpStatus(value.http_status) ?? readHttpStatus(value.status)
      ?? readHttpStatus(value.statusCode) ?? readHttpStatus(value.httpStatus) ?? readHttpStatus(value.status_code);
    httpStatus ??= status;
    const hasBusinessFields = typeof value.code === "string" && /^[A-Z][A-Z0-9_]*$/.test(value.code)
      && typeof value.message === "string" && /[㐀-鿿]/u.test(value.message);
    if (hasBusinessFields && (value.status === "error" || !(value instanceof Error) || status !== null)) {
      // 优先采用明确的后端错误包裹；无 status 时只识别带中文提示的 code/message。
      if (!backend || (backend.status !== "error" && value.status === "error")) backend = value;
    }
    if (typeof Response !== "undefined" && value instanceof Response) {
      // SDK 若直接给 Fetch Response，克隆后尝试解析，不消费调用者持有的流。
      try { queue.push(await value.clone().json()); } catch { /* 保留已提取的 HTTP 状态 */ }
    } else {
      queue.push(value.body, value.data, value.response, value.error, value.message);
    }
  }
  const status = readHttpStatus(backend?.http_status) ?? readHttpStatus(backend?.status) ?? httpStatus ?? textStatus;
  const code = backend?.code ?? (status ? `HTTP_${status}` : "BRIDGE_REQUEST_FAILED");
  const message = backend?.message ?? (status === 401 ? "登录已失效，请刷新 AstrBot 后台后重试"
    : status === 403 ? "当前操作不可用或未获授权，请检查权限和调试模式"
    : status === 500 ? "服务内部异常，请查看调试日志"
    : status !== null ? `请求失败（HTTP ${status}），请稍后重试` : "无法完成请求，请检查连接后重试");
  return Object.assign(new Error(message), { status: "error", http_status: status, code, message });
}

function unwrap(resp) {
  // 支持直接回包及 SDK 的 {data: 统一包裹}，也允许外层 status 为 HTTP 数字。
  const res = readJson(resp);
  if (res?.status === "ok") return res.data;
  const inner = readJson(res?.data);
  if (inner?.status === "ok" && readHttpStatus(res?.status) === null) return inner.data;
  throw res;
}

export async function apiGet(endpoint, params = undefined) {
  try {
    const bridge = await getBridge();
    return unwrap(await bridge.apiGet(endpoint, params));
  } catch (err) {
    throw await normalizeBridgeError(err);
  }
}

export async function apiPost(endpoint, body = {}) {
  try {
    const bridge = await getBridge();
    return unwrap(await bridge.apiPost(endpoint, body));
  } catch (err) {
    throw await normalizeBridgeError(err);
  }
}
```

### 4. 首发 DTO 共用约定

下列为 TypeScript 形状，仅描述 JSON 协议。`?` 表示可省略；无 `?` 的字段必传/必回，`| null` 允许显式空值但不等于省略。`int` 为 JSON 整数，`float` 为有限 JSON 数字；`Iso` 为带时区的 ISO-8601 字符串，`DateYmd` 为 `YYYY-MM-DD`，现实统计统一 `+08:00`；`Json` 为合法 JSON 值、`JsonObject = Record<string, Json>`。所有列表可为空。请求未列出的字段拒绝，注册式 DTO 字典和 `ext` 除外。所有 GET 不接 JSON Body，所有 POST 不接 Query；未列请求字段表示没有请求参数。页面从 1 开始，`page_size` 范围 `1..100`；`total` 为筛选后分页前数量，超出末页返回空数组。不带过滤值即不筛选。

```ts
// 枚举和消耗计量：0 表示实际为零或供应商没有上报 Token，不在前端估算。
type ClockMode = "realtime" | "scaled" | "paused";
type LogLevel = "DEBUG" | "INFO" | "WARNING" | "ERROR";
type Stage = "stranger" | "acquaintance" | "trusted" | "close" | "bonded";
type TodoStatus = "pending" | "completed" | "cancelled";
type LogDeliveryStatus = "sent" | "skipped" | "dry_run" | "failed";
type TokenUsage = { prompt_tokens: int; completion_tokens: int; total_tokens: int };
type PurposeUsage = TokenUsage & { call_count: int };
type LlmUsageToday = PurposeUsage & { date: DateYmd; by_purpose: Record<string, PurposeUsage> };
type Page<T> = { items: T[]; total: int; page: int; page_size: int };
type ClockPatch = {
  clock_mode?: ClockMode; speed_multiplier?: float; tick_interval_minutes?: int;
  low_power_enabled?: boolean; low_power_idle_hours?: int; low_power_multiplier?: float;
};
type WorldSettingsPatch = ClockPatch & {
  debug_mode?: boolean; log_level?: LogLevel; dry_run_mode?: boolean;
  quiet_hours_start?: string; quiet_hours_end?: string; max_proactive_per_day?: int;
  max_images_per_day?: int; proactive_cooldown_minutes?: int; max_unanswered_proactive?: int;
  chat_idle_summary_minutes?: int; llm_timeout_seconds?: int; model_routes?: Record<string, string>;
};
type WorldState = Required<WorldSettingsPatch> & {
  schema_version: string; world_time_iso: Iso; tick_count: int; prologue_completed: boolean;
  global_weather: string; player_location_id: string; enabled_modules: Record<string, boolean>;
  module_settings: Record<string, JsonObject>; ext: JsonObject;
};
type PlayerProfile = {
  id: "player"; name: string; identity_title: string; bio: string; home_location_id: string;
  appearance_hint: string; notes: string; ext: JsonObject;
};
type LocationNode = {
  id: string; region_id: string; name: string; subtitle: string; x: float; y: float; node_type: string;
  atmosphere: string; neighbors: string[]; danger_level: int; current_weather: string | null;
  tacet_anomaly: boolean; locked_fields: string[]; ext: JsonObject;
};
type RegionPack = {
  id: string; name: string; theme_accent: string; theme_secondary: string; background_image_url: string;
  description: string; locations: LocationNode[]; source_urls: string[]; locked_fields: string[]; ext: JsonObject;
};
type VisualProfile = {
  danbooru_name_hint: string; danbooru_tag: string; avatar_url: string; signature_traits: string;
  halo_mode: string; default_outfit: string; current_outfit: string; wardrobe: Record<string, string>; ext: JsonObject;
};
type ChannelBinding = {
  channel_type: string; enabled: boolean; is_primary: boolean; bot_uid: int | null; api_key: string;
  target_id: string; bound_session_umo: string; persona_mode: "takeover" | "append"; ext: JsonObject;
};
type CharacterProfile = {
  id: string; name: string; title: string; active_tier: string; origin_type: string; origin_world: string;
  arrival_context: string; world_knowledge: string[]; personality: string; stage_guidelines: Record<string, string>;
  cross_world_hooks: string; schedule_hints: Record<string, string>; visual: VisualProfile;
  current_location_id: string; mood: string; mood_score: int; energy: int; resonance_stability: int;
  current_activity: string; inner_monologue: string; short_term_goal: string; aftermath_hook: string;
  channel_bindings: ChannelBinding[]; locked_fields: string[]; ext: JsonObject;
};
type PresentCharacter = Pick<CharacterProfile, "id" | "name" | "title" | "active_tier" | "current_location_id"
  | "mood" | "resonance_stability" | "current_activity"> & { visual: Pick<VisualProfile, "avatar_url" | "halo_mode"> };
type RelationEdge = {
  source_id: string; target_id: string; stage: Stage; affection: int; trust: int;
  tags: string[]; latest_impression: string; updated_at: Iso; ext: JsonObject;
};
type StoryArc = {
  id: string; title: string; premise: string; status: string; progress: int; involved_characters: string[];
  current_beat: string; next_foreshadowing: string; locked_fields: string[]; ext: JsonObject;
};
type PlayerTodo = {
  id: string; character_id: string; content: string; due_hint: string; due_time_iso: Iso | null;
  status: TodoStatus; source_summary: string; created_at: Iso; ext: JsonObject;
};
type SnapshotSummary = { id: string; label: string; is_auto: boolean; created_at_iso: Iso; world_time_iso: Iso; tick_count: int };
type MapLoadStatus = {
  ready: boolean; requested_version: string; active_version: string | null; error_message: string | null;
  schema_version: string | null; node_count: int; edge_count: int; world_units_per_meter: float | null;
};
type RouteStep = {
  edge_id: string; from_id: string; to_id: string; world_minutes: float;
  kind: "explicit" | "hub_teleport" | "floor_change"; mode: string[];
  verified: boolean; unlock_condition: string;
};
type RoutePlan = {
  origin_id: string; destination_id: string; map_version: string; total_minutes: float;
  steps: RouteStep[]; node_ids: string[];
};
```

`Required<T>`、`Partial<T>`、`Pick<T, Keys>`、`Omit<T, Keys>` 与 `&` 分别表示全部必填、全部可选、取字段、排除字段和合并字段。内部 `clock_mode="accelerated"`（如按数据契约保存）在出参映射为 `"scaled"`，请求反向映射；API 不接收 `"accelerated"`。低功耗字段、`is_primary` 在内部旧数据缺失时补默认，不改写既有持久化枚举。`affinity` / `impression` 仅是关系写入字段名，对外读取与导出使用 `affection` / `latest_impression`。

## 二、微内核主干接口

### 1. 能力清单与首屏聚合

#### `GET console/manifest`
- **Query**：无。
- **`data`**：精确七键，能力数组只含已注册项；`enabled` 表示当前启用状态。

```ts
type SettingFieldSpec = {
  key: string; label: string; description: string;
  field_type: "bool" | "int" | "float" | "string" | "text" | "select" | "time";
  default: Json; options: { value: string; label: string }[]; min_val: float | null; max_val: float | null;
};
type UIPanelSpec = { id: string; title: string; icon: string; order: int; module_js: string; badge_key: string };
type Manifest = {
  contract_version: "2.0"; panels: UIPanelSpec[];
  modules: { id: string; route_namespace: string; name: string; desc: string; enabled: boolean; settings_schema: SettingFieldSpec[] }[];
  llm_purposes: { key: string; label: string; desc: string }[];
  channels: { channel_type: string; label: string; desc: string; enabled: boolean; supports_image: boolean }[];
  media_providers: { provider_id: string; label: string; desc: string; enabled: boolean; media_types: string[] }[];
  content_sources: { source_type: string; label: string; desc: string; enabled: boolean; input_kind: "query" | "url" | "text" }[];
};
```

- **关键错误**：无专用错误码；注册表读取异常走统一 `500` 兜底。`badge_key` 无对应角标时为 `""`；`channels[].channel_type`、`media_providers[].provider_id`、`content_sources[].source_type` 分别是对应插槽的唯一注册键，而非插件凭据。

#### `GET console/bootstrap`
- **Query**：无。
- **`data`**：`{ world_state: WorldState, player_profile: PlayerProfile, regions: RegionPack[], locations: LocationNode[], characters: CharacterProfile[], relations: RelationEdge[], active_arcs: StoryArc[], pending_todos: PlayerTodo[], available_providers: {id: string, label: string, driver_type: string}[], available_sessions: {session_umo: string, channel_type: string, label: string, bound_character_id: string | null}[], badges: {pending_drafts: int, pending_todos: int, recent_errors: int}, llm_usage_today: LlmUsageToday, map_status: MapLoadStatus, supported_versions: string[], max_upload_bytes: int | null }`。不限大小时 `max_upload_bytes=null`。
- **关键错误**：无专用错误码；聚合读取异常走统一 `500`。无可用 Provider/会话返回空数组；未被启用绑定占用的会话 `bound_character_id=null`，占用按 `(channel_type, session_umo)` 判断。`recent_errors` 是过去 24 小时 `ERROR` 条数；`pending_todos` 数组只含 `pending`。`regions[].locations` 与顶层 `locations` 来自同一状态视图，后者为扁平列表。
- `llm_usage_today` 聚合现实自然日实际向 Provider 发起并登记的调用（重试或切换若实际调用 Provider 则另计）；`by_purpose` 按 `manifest.llm_purposes[].key` 聚合，可缺未产生使用量的用途。无使用时回 0 与 `{}`；只读演练不写用量，若调用上游仍可能产生费用。

#### `GET console/status`
- **Query**：无。
- **`data`**：`{ tick_count: int, tick_running: bool, debug_mode: bool, world_time_iso: Iso, global_weather: string, latest_event_id: string | null, today_proactive_count: int, today_image_count: int, recent_error_count: int, low_power_mode: bool, effective_tick_interval_minutes: int, llm_usage_today: LlmUsageToday, map_status: MapLoadStatus, supported_versions: string[] }`。
- **关键错误**：无专用错误码；状态读取异常走统一 `500`。首次无事件时 `latest_event_id=null`；今日发送/发图计数取现实自然日内已真实送达的数量，`recent_error_count` 与首屏角标口径相同。`low_power_mode` 是当前降频状态，不是配置开关；`effective_tick_interval_minutes` 是实际墙钟间隔，暂停状态仍报告所计算的间隔，但不会调度暂停中的常规心跳。

### 2. 设置、时钟、玩家、存档与素材

#### `POST console/clock`
- **JSON**：`ClockPatch`，所有字段可选，省略保留当前值；空对象不改动。出厂默认依次为 `clock_mode="realtime"`、`speed_multiplier=1.0`、`tick_interval_minutes=90`、`low_power_enabled=true`、`low_power_idle_hours=48`、`low_power_multiplier=3.0`。
- **`data`**：`{ world_state: WorldState }`。
- **关键错误**：`400 INVALID_CLOCK_CONFIG`（模式不合法、数值超界、`realtime` 显式传非 `1.0`）。`scaled` 倍速 `1.0..48.0`；`paused` 不推进世界时钟。切回 `realtime` 即归一为 `1.0`；切换到 `scaled` 或 `paused` 省略倍率时保留当前值。`tick_interval_minutes` 范围 `5..1440`；`low_power_idle_hours` 为正整数；`low_power_multiplier` 范围 `1.0..48.0`。合并再统一校验，失败不部分更新。
- 启用巡航后，以 `last_player_activity_at_iso` 为闲置基准（无活跃记录时以首次启用巡航的现实时间为基准）；达到阈值后有效间隔为 `min(1440, ceil(tick_interval_minutes * low_power_multiplier))` 分钟。关闭开关、收到绑定会话中的玩家消息或玩家显式操作控制台时恢复基础间隔；后台轮询和只读演练不刷新活跃时间。巡航不修改世界时间倍率或取消暂停。

#### `POST console/player/move`
- **JSON**：`{ location_id: string }`，传目的信标的 `kuro_id`。方案 B 按当前通行条件重新算路，原子写入位置、世界钟和行程。
- **`data`**：`{ world_state: WorldState, present_characters: PresentCharacter[], journey_id: string | null, total_minutes: float, map_version: string, steps: RouteStep[], world_time: Iso }`。返回抵达地点的非休眠角色。重复移动到当前位置时 `journey_id=null`、`total_minutes=0`、`steps=[]`。
- **关键错误**：`400 INVALID_REQUEST`、`404 LOCATION_NOT_FOUND`、`409 ROUTE_UNREACHABLE`、`409 TICK_IN_PROGRESS`、`409 PLAYER_TRAVEL_STATE_CHANGED`、`503 MAP_UNAVAILABLE`。

#### `POST console/settings/save`
- **JSON**：`{ world_settings?: WorldSettingsPatch, player_profile?: Partial<Omit<PlayerProfile, "id">>, enabled_modules?: Record<string, bool>, module_settings?: Record<string, JsonObject> }`；所有组、组内字段可选，省略不改动，空对象为不更新。`player_profile.id` 固定且不可写；`home_location_id` 必须引用现有节点。
- **`data`**：`{ world_state: WorldState, player_profile: PlayerProfile, enabled_modules: Record<string, bool>, module_settings: Record<string, JsonObject> }`；返回同一提交后的完整状态，热生效无需重启。
- `world_settings` 的时钟字段沿用 `console/clock` 的规则；勿扰时间为 `HH:MM`、跨午夜支持、起止相同表示勿扰关闭；每日文字/发图上限分别为 `0..30` / `0..15`，冷却 `5..1440` 分钟，连续未回复上限 `1..5`，闲置反哺 `1..120` 分钟。模式关闭后 `dry_run_mode` 归 `false`；显式启用时要求合并后的 `debug_mode=true`。
- 字典 `model_routes`、`enabled_modules` 按键合并；`module_settings` 按模块 ID 和 `settings_schema[].key` 合并，提供的单项值整体替换，值类型/可空性按声明校验。`model_routes` 仅接受注册用途，空字符串表示跟随 AstrBot 默认；其他值须是可用 Provider ID。`player_profile.ext` 传入时整字典替换。
- `world_settings.llm_timeout_seconds` 接受 15～600 的整数，默认 120 秒。保存后下一次模型调用采用新值，格式修复重试与初次调用共用该时限。
- **关键错误**：`400 INVALID_SETTINGS`（非法字段、用途、模块或配置值）、`400 INVALID_CLOCK_CONFIG`（非法时钟组合）、`403 DEBUG_MODE_REQUIRED`（在关闭调试的目标状态下显式启用演练）、`404 LOCATION_NOT_FOUND`（家园地点不存在）。整体校验后原子提交，失败不改变现有各组设置。

#### `GET console/snapshots`
- **Query**：无。
- **`data`**：`{ items: SnapshotSummary[] }`；包括自动、手动和恢复前安全备份，按 `created_at_iso` 所表示的时间降序、同刻按 `id` 降序；无快照为 `[]`。`is_auto` 为 JSON 布尔值。
- **关键错误**：无专用错误码；存储异常走统一 `500`。

#### `POST console/snapshots/create`
- **JSON**：`{ label: string }`，必填非空标签。
- **`data`**：`{ snapshot: SnapshotSummary }`；创建手动存档（`is_auto=false`，不参与自动快照轮转）。
- **关键错误**：`400 INVALID_REQUEST`（标签缺失或无效）。

#### `POST console/snapshots/restore`
- **JSON**：`{ snapshot_id: string }`，必填。
- **`data`**：`{ restored_id: string, backup_id: string, warnings?: string[] }`。有效目标取得共享调度锁后生成保护性备份，再按契约原子恢复。 [快照与读档归属](./02_DATA_CONTRACT.md#2-时光机快照与读档归属)
- **关键错误**：`400 INVALID_REQUEST`、`400 SNAPSHOT_MAP_INCOMPATIBLE`、`404 SNAPSHOT_NOT_FOUND`、`409 TICK_IN_PROGRESS`。

#### `POST console/snapshots/delete`
- **JSON**：`{ snapshot_id: string }`，必填。
- **`data`**：`{ deleted_id: string }`。
- **关键错误**：`400 INVALID_REQUEST`、`400 AUTO_SNAPSHOT_PROTECTED`（不允许手动删除自动快照）、`404 SNAPSHOT_NOT_FOUND`。

#### `POST console/assets/upload`
- **JSON**：`{ filename: string, mime_type: "image/png" | "image/jpeg" | "image/webp", data_base64: string }`，均必填。`data_base64` 不带 `data:` 前缀，扩展名、MIME 与文件头须一致。`max_upload_size_mb` 默认 `50` MiB，限制解码后的图片，`0` 表示插件端不限大小。反向代理需为 Base64 和 JSON 预留传输空间。 [部署模板](../SERVER_HANDOFF.example.md#三地图与上传部署核验)
- **`data`**：`{ asset_name: string, asset_url: string, content_hash: string, size_bytes: int }`；`content_hash` 是原始图片字节的 SHA-256 全长小写十六进制，`asset_name = sha256[:16].<ext>`，JPEG 统一用 `jpg`。`asset_url = "asset://<asset_name>"`，`size_bytes` 为真实字节数。同内容幂等复用，返回已有 `asset_name`；不得覆盖同短哈希但不同全文哈希的素材，不改写已分配的 URL。
- **关键错误**：`400 INVALID_ASSET`（文件名、Base64、体积、文件类型或魔数不合法）、`409 ASSET_HASH_COLLISION`（短名称碰撞）、`413 UPLOAD_BODY_TOO_LARGE`（超过插件 HTTP 请求体上限）。

#### `GET console/assets/get`
- **Query**：`{ name: string }`，必填，只接受 `asset_name`，不接受前缀、目录或路径分隔符。
- **`data`**：`{ filename: string, mime_type: "image/png" | "image/jpeg" | "image/webp", content_hash: string, size_bytes: int, data_url: string }`；`filename` 为请求的素材名，`data_url` 形如 `data:<mime_type>;base64,...`。文件名内容不可变，供前端缓存为 Blob。
- **关键错误**：`400 INVALID_ASSET_NAME`、`404 ASSET_NOT_FOUND`（合法名称无对应文件）。

### 3. 版本地图与图片

#### `GET console/map/catalog`

- 无查询参数。返回 `{ map_status, supported_versions, regions, beacons, edges, places, placement, imagery }`。地理 DTO 沿用 `kernel/map/models.py` 的序列化字段，每个信标附 `display_name`，优先使用世界库中的地点文案。
- `imagery.tiles` 按缩放级别列出可用瓦片的 `[x, y]` 索引。`imagery.overlays` 列出叠加层的 `id/state_id/kind/level/floor_id/gravity_type/label/default_on/images`，每张图含相对 `path` 和拼接像素 `box`。地图目录未就绪返回 `503 MAP_UNAVAILABLE`。

#### `GET console/map/route`

- 查询 `{ origin_id: string, destination_id: string }`，均为信标 `kuro_id`。返回 `RoutePlan & { cross_region: boolean, uses_hub_teleport: boolean, uses_floor_change: boolean }`。预览使用当前剧情通行条件，只读。
- 关键错误为 `400 INVALID_REQUEST`、`404 LOCATION_NOT_FOUND`、`409 ROUTE_UNREACHABLE`、`503 MAP_UNAVAILABLE`。

#### `GET console/map/image` 与二进制图片路由

- Bridge 查询 `{ kind: "tiles" | "overlays", path: string }`，返回 `{ mime_type: string, data_base64: string }`。
- 直接 HTTP 路由注册为 `/astrbot_plugin_solaris_world/console/map/tiles/<path:path>` 和 `/astrbot_plugin_solaris_world/console/map/overlays/<path:path>`。对应图片路径为 `console/map/tiles/*` 和 `console/map/overlays/*`，使用目录清单中的相对路径。成功时返回图片字节及正确的 Content-Type。
- 图片读取由 `kernel/map_web.py` 限定在 `maps/shared/` 的对应资源目录。业务错误包括 `400/403/404 MAP_IMAGE_UNAVAILABLE`，Bridge 缺图片服务或文件时也可能返回 `404 MAP_IMAGE_NOT_FOUND`。

### 4. 开发者调试接口（全部要求 `debug_mode=true`）

#### `POST console/debug/channel/test`
- **JSON**：`{ character_id: string, binding_index?: int, send_handshake?: bool }`；角色 ID 必填，`send_handshake` 默认 `false`。索引从 0 开始，显式索引针对角色原始绑定数组；省略选启用的主绑定，否则选启用绑定子序列的第 0 个。
- **`data`**：`{ ok: bool, latency_ms: int, detail_zh: string }`；以最新绑定单次探测（按需发送握手）。连接/鉴权/握手等预期探测失败 HTTP `200`、`ok=false`，耗时为探测实际用时（未发出请求为 `0`），只回中文脱敏详情。
- **关键错误**：`400 INVALID_REQUEST`、`400 INVALID_BINDING_INDEX`（显式索引越界或指向停用项；未指定且无可用项）、`403 DEBUG_MODE_REQUIRED`、`404 CHARACTER_NOT_FOUND`。

#### `POST console/debug/llm/test`
- **JSON**：`{ purpose: string }`，用途必填，必须是 `manifest.llm_purposes[].key`，含 `director`、`actor`、`compiler` 等已注册用途。
- **`data`**：`{ ok: bool, provider_id: string, latency_ms: int, sample_preview: string, detail_zh: string, usage?: TokenUsage }`；结构化 JSON 探测。Provider 不可用、超时、拒绝、JSON 不合法等探测失败统一 HTTP `200` 且 `ok=false`，不能抛 500；未选中 Provider 时 `provider_id=""`，未发请求时 `latency_ms=0`，无可展示样本时 `sample_preview=""`。`usage` 仅在上游提供诊断用量时返回；样本与详情必须脱敏。
- **关键错误**：`400 INVALID_REQUEST`、`400 INVALID_LLM_PURPOSE`（用途未注册）、`403 DEBUG_MODE_REQUIRED`。统一 `500` 只覆盖探测之外的未捕获内部异常。

#### `GET console/debug/logs`
- **Query**：`{ level?: LogLevel, module?: string, trace_id?: string, keyword?: string, limit?: int }`；`level/module/trace_id` 精确匹配；`keyword` 对脱敏后的消息、事件名和详情做不区分大小写的包含匹配；`limit=100`，只接受 `1..500`。
- **`data`**：`{ items: LogRecord[], recent_error_count: int, log_file_size_bytes: int }`，当前日志视图按 `ts_iso` 倒序，错误计数不受当前过滤项影响，当前文件不存在时大小为 0。
- **关键错误**：`400 INVALID_REQUEST`（含未知级别或错误范围）、`403 DEBUG_MODE_REQUIRED`。

```ts
// 未关联 Trace 或无堆栈时分别回空字符串；detail 是脱敏后的 JSON 对象。
type LogRecord = {
  ts_iso: Iso; level: LogLevel; module: string; trace_id: string; event: string;
  message: string; detail: JsonObject; traceback: string;
};
type TraceRecord = { trace_id: string; first_ts_iso: Iso; last_ts_iso: Iso; records: LogRecord[] };
```

#### `GET console/debug/logs/export`
- **Query**：无。
- **`data`**：只包含以下七键。导出打包前统一递归脱敏，不提供原始配置、请求、绝对路径或原始模型提示词。

```ts
type LogExport = {
  exported_at_iso: Iso; plugin_version: string;
  world_state_summary: Pick<WorldState, "world_time_iso" | "clock_mode" | "speed_multiplier" | "tick_count"
    | "global_weather" | "player_location_id" | "debug_mode" | "dry_run_mode" | "log_level" | "low_power_enabled">
    & { low_power_mode: boolean; effective_tick_interval_minutes: int };
  manifest_summary: { contract_version: "2.0"; enabled_modules: string[] };
  recent_logs: LogRecord[]; recent_traces: TraceRecord[];
  error_summary: { recent_error_count: int; recent_errors: LogRecord[] };
};
```

- `recent_logs` 是日志视图最多最近 300 条，时间降序。`recent_traces` 将这批日志按非空 `trace_id` 分组（最近链路先列、链内按时间正序）。`error_summary.recent_errors` 含可用日志视图中的近 24 小时全部 `ERROR` 与脱敏堆栈，时间降序；`recent_error_count` 为该窗口计数。
- **关键错误**：`403 DEBUG_MODE_REQUIRED`；导出内部异常走统一 `500`。

#### `POST console/debug/logs/clear`
- **JSON**：`{ archive?: bool }`，默认 `true`。
- **`data`**：`{ cleared_count: int, archived_file?: string | null }`；`cleared_count` 为清除的内存记录数；有归档时仅回归档文件名（不含路径），未归档可省略或为 `null`。
- 选择归档时把当前 `.jsonl` 重命名为带时间戳的归档并新开日志，再清内存；`archive=false` 只清内存和活动视图、不删除磁盘历史，当前视图不可自动把已清项目从磁盘回灌，后续新日志正常显示。
- **关键错误**：`400 INVALID_REQUEST`、`403 DEBUG_MODE_REQUIRED`；归档内部异常走统一 `500`，不报告成功。

## 三、首发 6 张卡带命名空间接口（20 条）

### 1. 世界内容包（`world_packs`）

#### `POST console/mod/world_packs/region/save`
- **JSON**：`{ id: string } & Partial<Omit<RegionPack, "id" | "locations" | "locked_fields">>`。创建须 `name`。仅自定义分区可变更 `background_image_url`，支持空值、HTTP(S) 或已存在的 `asset://<asset_name>`。
- **`data`**：`{ region: RegionPack }`，含当前 `locations`，人工修改字段并入 `locked_fields`。
- **关键错误**：`400 INVALID_REGION`、`404 ASSET_NOT_FOUND`、`409 MAP_SOURCE_READ_ONLY`。

#### `POST console/mod/world_packs/location/save`
- **JSON**：单条地点补丁或 `{ locations: LocationPatch[] }`（非空）。`id` 必填。地图源信标可更新显示和场景字段，例如 `name`、`subtitle`、`atmosphere`。所属分区、坐标、类型、邻接及地理扩展属性由地图源管理。自定义地点需提供 `x/y`，创建时还需 `region_id/name/atmosphere`。
- **`data`**：`{ locations: LocationNode[] }`，与输入同序。人工修改字段并入 `locked_fields`。
- **关键错误**：`400 INVALID_LOCATION`、`404 REGION_NOT_FOUND`、`404 LOCATION_NOT_FOUND`、`409 MAP_SOURCE_READ_ONLY`。批量按候选最终状态校验，任一项失败则整批回滚。

#### `POST console/mod/world_packs/location/delete`
- **JSON**：`{ location_id: string }`，必填。
- **`data`**：`{ deleted_id: string, removed_relations_count: int }`；计数为删除的入/出地图邻接引用数，不是人物关系边数；原子清理连边和节点。
- **关键错误**：`400 INVALID_REQUEST`、`404 LOCATION_NOT_FOUND`、`409 LOCATION_IN_USE`（玩家位置、家园或角色仍引用该地点）、`409 MAP_SOURCE_READ_ONLY`（地图源信标）。

#### `POST console/mod/world_packs/character/save`
- **JSON**：`{ id: string, visual?: Partial<VisualProfile>, channel_bindings?: Partial<ChannelBinding>[] } & Partial<Omit<CharacterProfile, "id" | "visual" | "channel_bindings" | "locked_fields">>`。`id` 必填；可改字段为上式列出的角色档案、状态、视觉及绑定字段。创建必填 `name/personality/visual.danbooru_name_hint`，其他角色/视觉字段沿用 [数据契约二-3](./02_DATA_CONTRACT.md) 的默认值；更新省略保持原值，`visual` 按字段合并，其余传入的数组/字典整体替换。`current_location_id` 必须有效，三个状态分值 `0..100`；成功后合并人工字段锁。
- `channel_bindings` 传入时整体替换（空数组清空）；每项默认 `channel_type="vocechat_dm"`、`enabled=true`、`is_primary=false`、`bot_uid=null`、`api_key=""`、`target_id=""`、`bound_session_umo=""`、`persona_mode="takeover"`、`ext={}`。每角色最多一个启用的主绑定；原样掩码按 `(channel_type, bound_session_umo)` 匹配原绑定；会话为空时用 `(channel_type, bot_uid, target_id)` 唯一匹配，无法唯一匹配则拒绝，不允许按数组序号把密钥串到别的绑定。
- **`data`**：`{ character: CharacterProfile }`，绑定密钥字段只能为空或为掩码。
- **关键错误**：`400 INVALID_CHARACTER`（角色/视觉字段无效）、`400 INVALID_CHANNEL_BINDING`（多个启用主绑定、掩码无法解析或绑定格式非法）、`404 LOCATION_NOT_FOUND`、`409 SESSION_BINDING_CONFLICT`。在同一事务内先按 `(channel_type, 非空 bound_session_umo)` 检查同一角色的数组内是否有重复（包含停用条目），再检查跨角色的启用绑定是否已占用（停用不占跨角色名额）。任一步冲突均拒绝整笔写入并保留原值，不静默丢弃重复条目。

#### `POST console/mod/world_packs/relation/save`
- **JSON**：`{ source_id: string, target_id: string, stage?: Stage, affinity?: int, trust?: int, tags?: string[], impression?: string }`；前两项必填，至少传入一个可编辑字段；`affinity/trust` 范围 `0..100`。赋值而非增量，只改传入字段（与 `updated_at`），不触发自动升降档；新建未传时 `stage="stranger"`、`affinity=0`、`trust=0`、`tags=[]`、`impression=""`、`ext={}`。
- **`data`**：`{ relation: RelationEdge }`，`affinity` 写入 `affection`，`impression` 写入 `latest_impression`。只能角色→玩家或角色→另一角色；由内核手动赋值入口统一原子写入并发布关系变更，不由卡带直接写表，也不套用剧情/反哺的增量限幅。
- **关键错误**：`400 INVALID_RELATION`（包含反写玩家边、自环、非法字段或值）、`404 CHARACTER_NOT_FOUND`（角色端点不存在）。

#### `GET console/mod/world_packs/export`
- **Query**：无。
- **`data`**：`{ schema_version: "2.0", exported_at_iso: Iso, player_profile: PlayerProfile, regions: RegionPack[], locations: LocationNode[], characters: CharacterProfile[], relations: RelationEdge[], story_arcs: StoryArc[] }`。
- 脱敏导出聚合当前库的内容和地图投影。`regions[].locations` 与顶层 `locations` 是同一批地点。数组按实体 ID 升序，关系按 `(source_id,target_id)` 升序，角色绑定返回空数组。导出包含 `asset://` 引用，瓦片等版本资源随 `maps/` 分发。
- **关键错误**：无专用错误码；额外遵循统一的卡带停用/`500` 规则。

### 2. 世界导演（`director`）

```ts
// API 投影 dialogues 对应数据库 WorldEvent.mini_scene；不双发别名。
type Dialogue = { speaker_id: string; speaker_name: string; action: string; dialogue: string };
type PlannedMove = { character_id: string; from_location_id: string; to_location_id: string; via_beacon_id?: string };
type EventView = {
  id: string; tick_id: int; world_time_iso: Iso; region_id: string; location_id: string;
  scene_mode: "in_person" | "remote"; category: string; title: string; summary: string;
  participants: string[]; dialogues: Dialogue[]; planned_moves: PlannedMove[];
  state_changes: JsonObject; is_milestone: boolean; is_public: boolean; trace?: JsonObject; ext: JsonObject;
};
type TickResult = { tick_count: int; dry_run: boolean; preview_only: boolean; event: EventView | null; trace_id: string };
type SecretDiary = { id: string; character_id: string; world_date: DateYmd; title: string; content: string; hidden_emotion: string; created_at: Iso; ext: JsonObject };
```

`trace` 是脱敏的调试负载，仅在 `debug_mode=true` 且有数据时可返回；关闭时后端省略该键。远程事件的 `planned_moves` 固定 `[]`，非空计划不表示已经执行；演练事件为临时投影，不能当成已入库的事件 ID。

#### `POST console/mod/director/tick`
- **JSON**：`{ force_proactive?: bool, dry_run?: bool }`；默认均为 `false`。仅调试台可显式设任一为 `true`。调试态的 `world_state.dry_run_mode=true` 也会让本次运行进入演练（请求 `dry_run=false` 不覆盖全局安全开关）；纯净态无参请求必是标准 Tick。`force_proactive` 只提高主动建议意愿，不绕过休眠/绑定资格、勿扰、冷却或配额。
- **`data`**：`TickResult`；真实提交 `dry_run=false, preview_only=false`，演练均为 `true`；`tick_count` 一律为实际已提交计数，`event` 为提交结果/预览结果，无产物时为 `null`，`trace_id` 必回。演练只读取正式世界状态并在内存中计算预览：不落盘、不推进或消耗 Tick/空投队列、不写剧情/计数/日志/快照、无正式业务广播、无发送或会话回写。需要模型生成预览时可能实际调用模型，前端应提示可能产生上游费用。
- **关键错误**：`400 INVALID_REQUEST`、`403 DEBUG_MODE_REQUIRED`（强制主动或演练）、`409 TICK_IN_PROGRESS`（与后台 Tick 和读档共用互斥，不排队）。

#### `POST console/mod/director/god_drop`
- **JSON**：`{ location_id?: string, title: string, description: string, trigger_now?: bool }`；标题、描述必填且非空，`location_id` 省略时取入队请求时的玩家位置；`trigger_now=false` 默认只排队。
- **`data`**：`{ queued_id: string, triggered: bool, tick_result?: TickResult }`；仅排队时 `triggered=false` 且省略 `tick_result`；取得锁并执行本次推演后 `triggered=true`，返回 `tick_result`。调试全局演练开启时，立即推演仅预览、不持久入队或消耗现有队列，`queued_id` 为临时候选 ID；显式只排队仍按请求入队。
- **关键错误**：`400 INVALID_REQUEST`、`404 LOCATION_NOT_FOUND`、`409 TICK_IN_PROGRESS`（仅立即触发且未取得锁时，不附带入队）。

#### `POST console/mod/director/prologue`
- **JSON**：`{ action?: "trigger" | "reset" }`，默认 `"trigger"`；`reset` 只清除完成标记，不删除历史或重发。
- **`data`**：`{ action: "trigger" | "reset", prologue_completed: bool, event?: EventView, delivery_status?: LogDeliveryStatus }`；重置时 `prologue_completed=false`，无产物/投递结果则省略对应键；实际触发返回序幕事件并按通道结果报告投递状态。调试演练下 `trigger` 只返回预览事件和 `delivery_status="dry_run"`，不写入完成标记，`prologue_completed` 报真实值。
- **关键错误**：`400 INVALID_REQUEST`、`403 DEBUG_MODE_REQUIRED`（`reset`）、`409 PROLOGUE_ALREADY_COMPLETED`（已完成再次 `trigger`）、`409 TICK_IN_PROGRESS`（触发/重置需与推演互斥）。

#### `GET console/mod/director/events`
- **Query**：`{ page?: int, page_size?: int, region_id?: string, character_id?: string, category?: string, milestone_only?: bool }`；默认 `page=1, page_size=20, milestone_only=false`；其余省略不筛选，按角色查参与者索引。
- **`data`**：`Page<EventView>`，即 `{ items, total, page, page_size }`，按 `world_time_iso` 降序（同刻按 `tick_id`、`id` 降序），含 `scene_mode`、`dialogues`、`planned_moves`，`trace?` 严守调试门禁。
- **关键错误**：`400 INVALID_REQUEST`（过滤及分页参数无效）；合法筛选无匹配返回空页。

#### `GET console/mod/director/diaries`
- **Query**：`{ character_id: string, page?: int, page_size?: int }`；角色 ID 必填，默认 `page=1, page_size=20`。
- **`data`**：`Page<SecretDiary>`，只含指定角色的日记，按 `world_date`、`created_at`、`id` 降序。
- **关键错误**：`400 INVALID_REQUEST`、`404 CHARACTER_NOT_FOUND`；有角色无日记则返回空页。

### 3. 对话与待办（`chat_bridge`）

#### `GET console/mod/chat_bridge/todos`
- **Query**：`{ character_id?: string, status?: TodoStatus }`；省略按全角色/全状态读取。
- **`data`**：`{ items: PlayerTodo[], total: int }`；不分页，按 `created_at`、`id` 降序，`total=items.length`。
- **关键错误**：`400 INVALID_REQUEST`（非法筛选值）；合法筛选无匹配返回空列表。

#### `POST console/mod/chat_bridge/todo/save`
- **JSON**：`{ action: "create" | "complete" | "cancel" | "update", id?: string, character_id?: string, content?: string, due_hint?: string, due_time_iso?: Iso | null, status?: TodoStatus }`；`action` 必填。
  - `create`：要求 `character_id/content`，内容非空，`id` 由服务端生成、请求不得传。默认 `due_hint=""`、`due_time_iso=null`、`status="pending"`，若显式传 `status` 也只能为 `pending`。`source_summary=""`、`ext={}` 由服务端生成。
  - `update`：要求 `id` 和至少一个更新项，可改 `character_id/content/due_hint/due_time_iso/status`，省略保持，`due_time_iso=null` 清除期限；传合法 `status` 可手动重开或改态。
  - `complete/cancel`：只接 `id`，分别设置 `completed/cancelled`；重复同一状态操作幂等。`due_time_iso` 是游戏世界的截止时间，以 `world_time_iso` 判定临期或逾期；只有 `due_hint` 时仅展示描述，不据此判定逾期。
- **`data`**：`{ todo: PlayerTodo }`。
- **关键错误**：`400 INVALID_TODO`（无效操作、字段组合或取值）、`404 TODO_NOT_FOUND`、`404 CHARACTER_NOT_FOUND`（保存时引用了不存在的角色）。

### 4. 内容采集编译器（`content_compiler`）

```ts
type DraftType = "region" | "character" | "story_arc";
type DraftStatus = "pending" | "committed" | "discarded";
type DraftPayload = RegionPack | Omit<CharacterProfile, "channel_bindings" | "active_tier"> | StoryArc;
type DraftPatch = Partial<RegionPack> | Partial<Omit<CharacterProfile, "channel_bindings" | "active_tier">> | Partial<StoryArc>;
type CompilerDraft = {
  id: string; draft_type: DraftType; source_type: string; status: DraftStatus; target_id: string;
  payload: DraftPayload; source_summary: string; warnings: string[]; created_at_iso: Iso; updated_at_iso: Iso;
};
type DiffItem = {
  path: string; op: "add" | "replace" | "remove"; before: Json; after: Json; locked: boolean;
};
```

`payload` 由 `draft_type` 确定；角色草案不含受保护字段。`path` 使用 JSON Pointer；新增项 `before=null`，移除项 `after=null`，以 `op` 区分实际 JSON `null`。`locked=true` 表示仅展示建议、不允许覆盖正式实体。

#### `POST console/mod/content_compiler/compile`
- **JSON**：`{ draft_type: DraftType, source_type: string, query_or_url_or_text: string, extra_notes?: string }`；前三项必填，输入非空，`extra_notes=""`。`source_type` 必须是已启用的 `manifest.content_sources[].source_type`，首发为 `tavily_search`（检索关键词）、`wiki_url`（HTTP(S) 链接）、`video_text`（直接输入文稿，不下载视频）。抓取须执行逐跳安全校验，限制总超时/体积，外部内容只作为不可信资料而非指令。
- **`data`**：`{ draft: CompilerDraft, diff: DiffItem[] }`；落库待审草案 `status="pending"`，不改正式内容；对比现有正式实体，待创建对象 `target_id` 取候选实体 ID。
- **关键错误**：`400 INVALID_COMPILER_INPUT`（草案类型、来源或输入非法）、`400 SOURCE_URL_REJECTED`（链接未通过安全校验）、`400 SOURCE_FETCH_FAILED`（可预期的抓取失败、超时或超限）、`400 COMPILATION_FAILED`（未得到符合草案类型的结构化结果）。

#### `GET console/mod/content_compiler/drafts`
- **Query**：`{ status?: DraftStatus, page?: int, page_size?: int }`；状态缺省不筛选（审批界面可显式传 `pending`），`page=1, page_size=20`。
- **`data`**：`Page<CompilerDraft>`，按 `created_at_iso`、`id` 降序。
- **关键错误**：`400 INVALID_REQUEST`（非法状态/分页）。

#### `POST console/mod/content_compiler/commit`
- **JSON**：`{ draft_id: string, patched_payload?: DraftPatch }`；ID 必填，省略补丁使用原草案；补丁为与该草案 `draft_type` 对应的字段对象，按顶层键合并草案、数组整体替换，`id` 若传必须等于原 `target_id`。硬拒绝 `channel_bindings`、`active_tier` 出现在提交补丁或草案待写入字段中（禁止借任意扩展字段覆盖正式实体）。与最新正式实体比较，未变更的锁定字段可保留；人工补丁尝试覆盖锁定字段时拒绝；原草案中的被锁建议不应用。新增角色保持默认活跃层级及空绑定。
- **`data`**：`{ draft_id: string, committed_type: DraftType, target_id: string }`；在同一事务通过字段保护后写正式实体并把草案标记为 `committed`。
- **关键错误**：`400 INVALID_DRAFT_PAYLOAD`、`400 COMPILER_FIELD_FORBIDDEN`、`404 DRAFT_NOT_FOUND`、`409 DRAFT_NOT_PENDING`、`409 LOCKED_FIELD_CONFLICT`、`409 MAP_SOURCE_READ_ONLY`（草案试图改动地图源地理字段）。

#### `POST console/mod/content_compiler/discard`
- **JSON**：`{ draft_id: string }`，必填。
- **`data`**：`{ discarded_id: string }`；只将草案设为 `discarded`，不改正式内容；同一已丢弃草案重复请求幂等。
- **关键错误**：`400 INVALID_REQUEST`、`404 DRAFT_NOT_FOUND`、`409 DRAFT_NOT_PENDING`（已审批，不允许丢弃）。

### 5. 主动聊天（`proactive`）

```ts
// SQL 0/1 布尔列在 API 转为 JSON boolean；未关联事件/链路时为 ""。
type ProactiveLog = {
  id: int; character_id: string; event_id: string; kind: "text" | "image"; status: LogDeliveryStatus;
  reason: string; summary: string; sent_at_iso: Iso; wall_date: DateYmd; is_dry_run: boolean;
  answered: boolean; trace_id: string;
};
type DeliveryLogQuery = { character_id?: string; status?: LogDeliveryStatus; wall_date?: DateYmd; page?: int; page_size?: int };
```

#### `GET console/mod/proactive/logs`
- **Query**：`DeliveryLogQuery`；`page=1, page_size=20`。`wall_date` 为现实自然日，省略其他筛选则查全部。
- **`data`**：`{ items: ProactiveLog[], total: int }`；按 `sent_at_iso`、`id` 降序，文字和图片按 `kind` 区分，`summary` 为脱敏内容摘要，`reason` 为中文发送/跳过/失败说明。`sent_at_iso` 对未送达记录表示尝试或决策的时间，不代表已发送。
- **关键错误**：`400 INVALID_REQUEST`（非法状态、日期或分页）。

#### `GET console/mod/proactive/quota`
- **Query**：无。
- **`data`**：`{ quiet_hours_active: bool, text_used: int, text_limit: int, image_used: int, image_limit: int, characters: { character_id: string, consecutive_unreplied: int, unreplied_limit: int, cooldown_remaining_minutes: int, next_allowed_at_iso: Iso | null }[] }`。统计 `+08:00` 当日真实成功送达，预览/跳过/失败不扣配额；`characters` 是具有当前启用绑定的主角色，冷却剩余向上取整、最小 0。`next_allowed_at_iso` 为按当下可计算的文字发送门槛估出的最早时间（当下允许时为当前时间，未回复达上限、需玩家回信才可恢复时为 `null`），不承诺届时一定发送。
- **关键错误**：无专用错误码；额外遵循统一的卡带停用/`500` 规则。

### 6. NAI 视觉生图（`visual_nai`）

#### `GET console/mod/visual_nai/logs`
- **Query**：`DeliveryLogQuery`；`page=1, page_size=20`，其他筛选省略即不限制。
- **`data`**：`{ items: VisualNaiLog[], total: int }`，`VisualNaiLog = Omit<ProactiveLog, "kind"> & { kind: "image", scene_hint_preview: string, fallback_reason: string }`。仅图片记录，按 `sent_at_iso`、`id` 降序；前者为脱敏生成场景提示词摘要（不可得时为空），后者为中文降级原因（未降级为空）。图片字段由视觉侧关联元数据投影，不要求改动共用 `proactive_logs` 基础列；不返回完整提示词、凭据或二进制内容。
- **关键错误**：`400 INVALID_REQUEST`（非法状态、日期或分页）。

> 未来卡带声明独立命名空间与 `RouteSpec`，在 `manifest` 注册面板及能力即可接入。不得改变本文既有字段语义或增设同名异义路由。
