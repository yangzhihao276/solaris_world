/**
 * 世界控制台的传输与素材接口。真实 Bridge 和离线示例共用请求入口、错误
 * 信封和缓存，调用方只处理公开 DTO，无需了解 SDK 包装和浏览器存储。
 */

import { BOT_UID_ERROR, parseBotUid } from "./bot_uid.js";

const PLUGIN = "astrbot_plugin_solaris_world";
const ASSET_NAME = /^[a-f0-9]{16}\.(png|jpg|webp)$/;
const MEDIA_TYPES = { png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp" };
const MAX_ASSET_BYTES = 5 * 1024 * 1024;
const DEBUG_REQUIRED = "请先在设置中心开启「开发者调试模式」后再执行此操作";
// 宿主有时只转发公开文案。散落在 SDK 错误中的文本仅接受完整匹配。
const PUBLIC_BRIDGE_HINTS = new Set([
  "素材名称无效",
  "请提供不带路径或前缀的有效素材名",
  "未找到该素材",
  "模型的 JSON 结果未通过字段校验",
]);
const mock = new URLSearchParams(location.search).get("mock") === "1" || !window.AstrBotPluginPage;

/** 当前页面是否使用离线引擎。真实请求失败时保留失败，不切换引擎。 */
export function isMockMode() {
  return mock;
}

/** 只从可能的 JSON 对象字符串解析包装体，普通 SDK 文本留给状态码提取。 */
function readJson(value) {
  if (typeof value !== "string" || !value.trimStart().startsWith("{")) return value;
  try { return JSON.parse(value); } catch { return value; }
}

/** 读取可恢复的真实 4xx/5xx，缺失状态返回 null。 */
function readHttpStatus(value) {
  if (typeof value === "string" && /^\d{3}$/.test(value)) value = Number(value);
  return Number.isInteger(value) && value >= 400 && value <= 599 ? value : null;
}

/** 从 SDK 常用的 HTTP 状态属性中读取非成功状态。 */
function wrapperHttpStatus(value) {
  return readHttpStatus(value?.http_status) ?? readHttpStatus(value?.status)
    ?? readHttpStatus(value?.statusCode) ?? readHttpStatus(value?.httpStatus) ?? readHttpStatus(value?.status_code);
}

/** 从 SDK 的错误形态中提取业务错误、HTTP 状态和显式错误标记。 */
async function inspectBridgeError(error) {
  const queue = [error];
  const seen = new Set();
  let backend = null;
  let reportedCode = null;
  let publicHint = null;
  let numericStatus = null;
  let textStatus = null;
  let explicitError = false;
  // HTTP 状态可能在外层，中文业务错误却在内层。独立提取并优先使用结构化状态。
  for (let i = 0; i < queue.length && i < 32; i += 1) {
    const value = readJson(queue[i]);
    if (typeof value === "string") {
      if (PUBLIC_BRIDGE_HINTS.has(value)) publicHint ??= value;
      const match = value.match(/(?:^\s*|\b(?:HTTP(?:\/\d(?:\.\d)?)?|status(?:\s*code)?)\s*[:=]?\s*)([45]\d\d)\b/i);
      textStatus ??= readHttpStatus(match?.[1]);
      const start = value.indexOf("{");
      if (start > 0) queue.push(value.slice(start));
      continue;
    }
    if (!value || typeof value !== "object" || seen.has(value)) continue;
    seen.add(value);
    const isError = value instanceof Error || Object.prototype.toString.call(value) === "[object Error]";
    explicitError ||= value.status === "error" || isError;
    const status = wrapperHttpStatus(value);
    numericStatus ??= status;
    const hasCode = typeof value.code === "string" && /^[A-Z][A-Z0-9_]*$/.test(value.code);
    if (hasCode) {
      const business = !isError && typeof value.message === "string" && /[㐀-鿿]/u.test(value.message);
      if (business && (!backend || (backend.status !== "error" && value.status === "error"))) backend = value;
      if (value.status === "error" || PUBLIC_BRIDGE_HINTS.has(value.error) || PUBLIC_BRIDGE_HINTS.has(value.message)) {
        reportedCode ??= value.code;
      }
    }
    if (value instanceof Response) {
      // 克隆保留 SDK 响应流，同时允许读取 JSON 或包含 HTTP 文本的响应。
      try { queue.push(await value.clone().text()); } catch { /* 仍可使用 HTTP 状态。 */ }
    } else {
      queue.push(value.body, value.data, value.response, value.error, value.message);
    }
  }
  const status = readHttpStatus(backend?.http_status) ?? readHttpStatus(backend?.status) ?? numericStatus ?? textStatus;
  return { backend, reportedCode, publicHint, status, explicitError };
}

/**
 * 将 SDK reject（Error、Response、字符串或嵌套对象）统一为 Error。
 * @param {unknown} error SDK 提供的原始拒绝或错误回包
 * @returns {Promise<Error & {status: "error", http_status: number|null, code: string}>}
 */
export async function normalizeBridgeError(error) {
  const { backend, reportedCode, publicHint, status } = await inspectBridgeError(error);
  const code = backend?.code ?? reportedCode ?? (status ? "HTTP_" + status : "BRIDGE_REQUEST_FAILED");
  const message = backend?.message ?? publicHint ?? ({
    401: "登录已失效，请刷新 AstrBot 后台后重试",
    403: "当前操作不可用或未获授权，请检查权限和调试模式",
    500: "服务内部异常，请查看调试日志",
  })[status] ?? (status ? "请求失败（HTTP " + status + "），请稍后重试" : "无法完成请求，请检查连接后重试");
  return Object.assign(new Error(message), { status: "error", http_status: status, code, message });
}

let bridgeReady;
/** 同一 SDK 实例共用就绪等待。失败后允许下一次请求重试，超时也可离开骨架。 */
async function getBridge() {
  const sdk = window.AstrBotPluginPage;
  const unavailable = {
    status: "error", code: "BRIDGE_NOT_READY", message: "AstrBot Bridge 尚未就绪，请从 AstrBot 后台打开控制台",
  };
  if (!sdk || typeof sdk.ready !== "function") throw unavailable;
  if (bridgeReady?.sdk !== sdk) {
    const entry = { sdk };
    bridgeReady = entry;
    let timer;
    entry.promise = Promise.race([
      Promise.resolve().then(() => sdk.ready()),
      new Promise((_, reject) => { timer = setTimeout(() => reject(unavailable), 6000); }),
    ]).catch((error) => {
      if (bridgeReady === entry) bridgeReady = undefined;
      throw error;
    }).finally(() => clearTimeout(timer));
  }
  await bridgeReady.promise;
  return sdk;
}

/** 读取插件信封或宿主已解包的 DTO，错误回包交给统一错误边界。 */
async function unwrap(response) {
  let value = response;
  if (value instanceof Response) {
    if (!value.ok) throw value;
    value = await value.clone().text();
  }
  value = readJson(value);
  const inner = readJson(value?.data);
  if (value?.status !== "error" && wrapperHttpStatus(value) === null && wrapperHttpStatus(inner) === null) {
    if (value?.status === "ok") return value.data;
    if (inner?.status === "ok") return inner.data;
    if (Object.prototype.toString.call(value) === "[object Object]") {
      const { backend, status, explicitError } = await inspectBridgeError(value);
      if (!backend && status === null && !explicitError) return value;
    }
  }
  throw value;
}

/**
 * 通过 Bridge 读取短路径，成功返回 data。
 * @param {string} endpoint console/... 短路径
 * @param {object} [params] SDK 第二参数，查询字段
 * @returns {Promise<object>}
 */
export async function apiGet(endpoint, params = undefined) {
  try {
    const sdk = mock ? mockBridge : await getBridge();
    return await unwrap(await sdk.apiGet(endpoint, params));
  } catch (error) {
    throw await normalizeBridgeError(error);
  }
}

/**
 * 通过 Bridge 提交短路径，成功返回 data。
 * @param {string} endpoint console/... 短路径
 * @param {object} [body={}] JSON 请求对象
 * @returns {Promise<object>}
 */
export async function apiPost(endpoint, body = {}) {
  try {
    const sdk = mock ? mockBridge : await getBridge();
    return await unwrap(await sdk.apiPost(endpoint, body));
  } catch (error) {
    throw await normalizeBridgeError(error);
  }
}

const assetsInMemory = new Map();
let namespacePromise;

/** 为插件、宿主和当前鉴权页派生持久命名空间，存储键不含明文令牌。 */
function assetNamespace() {
  namespacePromise ??= (async () => {
    if (mock) return PLUGIN + ":assets-v1:mock:" + location.origin;
    // AstrBot 契约只公开路径授权。使用包含视图名与本次访问令牌的路径前缀，
    // 避免共享 Origin 下不同登录用户读取旧缓存。无身份凭据时只用进程内缓存。
    const path = location.pathname.match(/^(.*\/_t\/[^/]+)(?:\/|$)/)?.[1];
    if (!path || !crypto.subtle) return null;
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(location.origin + path));
    const key = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
    return PLUGIN + ":assets-v1:" + key;
  })().catch(() => null);
  return namespacePromise;
}

/** 执行一次 IndexedDB 读写，等待事务提交，并释放数据库连接。 */
async function idbAsset(namespace, name, blob) {
  const db = await new Promise((resolve, reject) => {
    const request = indexedDB.open(namespace, 1);
    let blocked = false;
    request.onupgradeneeded = () => request.result.createObjectStore("images");
    request.onerror = () => reject(request.error);
    request.onblocked = () => { blocked = true; reject(new Error("素材缓存暂不可用")); };
    request.onsuccess = () => {
      if (blocked) request.result.close();
      else resolve(request.result);
    };
  });
  try {
    return await new Promise((resolve, reject) => {
      const operation = db.transaction("images", blob ? "readwrite" : "readonly");
      const store = operation.objectStore("images");
      const request = blob ? store.put(blob, name) : store.get(name);
      operation.oncomplete = () => resolve(request.result);
      operation.onabort = operation.onerror = () => reject(operation.error ?? request.error);
    });
  } finally {
    db.close();
  }
}

/** 核对持久缓存和 Bridge 解码结果，避免错误正文、空值或超限字节进入 DOM。 */
function validBlob(blob, name) {
  return blob instanceof Blob && blob.size > 0 && blob.size <= MAX_ASSET_BYTES
    && blob.type === MEDIA_TYPES[name.split(".")[1]];
}

/** 将受限图片类型的 Base64 还原为字节，data URL 不作为页面资源使用。 */
function imageBlob(dataUrl) {
  const match = typeof dataUrl === "string" && /^data:(image\/(?:png|jpeg|webp));base64,/.exec(dataUrl);
  if (!match || dataUrl.length - match[0].length > 4 * Math.ceil(MAX_ASSET_BYTES / 3)) {
    throw new Error("素材格式或大小无效");
  }
  const raw = atob(dataUrl.slice(match[0].length));
  const bytes = new Uint8Array(raw.length);
  for (let index = 0; index < raw.length; index += 1) bytes[index] = raw.charCodeAt(index);
  return new Blob([bytes], { type: match[1] });
}

/** 优先读取 Cache API，失败或未命中时也尝试旧的 IndexedDB 项。 */
async function readAssetBlob(name) {
  const namespace = await assetNamespace();
  const key = new URL("/.solaris-asset-cache/" + name, location.origin).href;
  let cache;
  if (namespace) {
    try {
      cache = await caches.open(namespace);
      const response = await cache.match(key);
      if (response) {
        const blob = await response.blob();
        if (validBlob(blob, name)) return blob;
      }
    } catch { cache = undefined; }
    try {
      const blob = await idbAsset(namespace, name);
      if (validBlob(blob, name)) return blob;
    } catch { /* 存储受限时仍可向 Bridge 读取。 */ }
  }

  const data = await apiGet("console/assets/get", { name });
  const blob = imageBlob(data.data_url);
  if (data.filename !== name || data.mime_type !== blob.type || data.size_bytes !== blob.size || !validBlob(blob, name)) {
    throw new Error("收到的图片与素材声明不符");
  }
  if (namespace) {
    try {
      if (cache) {
        await cache.put(key, new Response(blob, { headers: { "Content-Type": blob.type } }));
        return blob;
      }
    } catch { /* 写入失败单独降级，读取成功不代表仍有写入额度。 */ }
    try { await idbAsset(namespace, name, blob); } catch { /* 保留内存渲染能力。 */ }
  }
  return blob;
}

/** 解析后端内容哈希名称或安全的绝对 HTTP(S) 地址。 */
function assetInput(url) {
  if (typeof url !== "string") return {};
  if (url.startsWith("asset://")) {
    const name = url.slice(8);
    return ASSET_NAME.test(name) ? { name } : {};
  }
  if (/^https?:\/\//i.test(url)) {
    try {
      const parsed = new URL(url);
      if (parsed.hostname && !parsed.username && !parsed.password) return { external: url };
    } catch { /* 无效地址使用占位。 */ }
  }
  return {};
}

/** 最后一个引用释放时清理 URL。未完成的读取可继续合并，完成时按引用数处理。 */
function dropAsset(name, entry) {
  entry.refs -= 1;
  if (entry.refs === 0 && entry.url) {
    URL.revokeObjectURL(entry.url);
    if (assetsInMemory.get(name) === entry) assetsInMemory.delete(name);
  }
}

/** 获取带独立释放函数的租约，故障、释放和重试不会扣减另一代的引用。 */
function acquireAsset(url) {
  const { name, external } = assetInput(url);
  if (!name) return { promise: Promise.resolve(external ?? ""), release() {} };
  let entry = assetsInMemory.get(name);
  if (!entry) {
    entry = { refs: 0, url: "" };
    const current = entry;
    current.promise = readAssetBlob(name).then((blob) => {
      if (current.refs > 0) current.url = URL.createObjectURL(blob);
      return current.url;
    }).catch(() => "").finally(() => {
      if (!current.url && assetsInMemory.get(name) === current) assetsInMemory.delete(name);
    });
    assetsInMemory.set(name, current);
  }
  entry.refs += 1;
  let released = false;
  return {
    promise: entry.promise.then((resolved) => released ? "" : resolved),
    release() {
      if (released) return;
      released = true;
      dropAsset(name, entry);
    },
  };
}

const directLeases = new Map();

/**
 * 解析一个图片引用。每次调用持有一个引用，释放时传回原始 asset:// 字符串。
 * @param {string} url 原始素材地址
 * @returns {Promise<string>} 对象 URL、外链或空占位；有换图竞争时使用 createAssetScope。
 */
export function resolveAssetUrl(url) {
  const lease = acquireAsset(url);
  if (assetInput(url).name) {
    const leases = directLeases.get(url) ?? [];
    leases.push(lease);
    directLeases.set(url, leases);
  }
  return lease.promise;
}

/**
 * 释放一个 resolveAssetUrl 获取的引用（同地址按获取顺序）。
 * @param {string} url 原始 asset:// 地址
 */
export function releaseAssetUrl(url) {
  const leases = directLeases.get(url);
  leases?.shift()?.release();
  if (leases?.length === 0) directLeases.delete(url);
}

/**
 * 创建一组具名图片槽位。每次 set 自动释放旧图；过期请求只返回空字符串，
 * 可在赋值 DOM 前再调用 isCurrent(key, result) 排除迟到的清空动作。
 * @returns {{set(key: string, url: string): Promise<string>, isCurrent(key: string, result: Promise<string>): boolean,
 * release(key: string): void, clear(): void, dispose(): void}}
 */
export function createAssetScope() {
  const slots = new Map();
  let disposed = false;
  const release = (key) => {
    slots.get(key)?.release();
    slots.delete(key);
  };
  const clear = () => { for (const key of slots.keys()) release(key); };
  return {
    set(key, url) {
      if (disposed) return Promise.resolve("");
      const previous = slots.get(key);
      if (previous && previous.input === url) return previous.result;
      const lease = acquireAsset(url);
      release(key);
      const result = lease.promise.then((value) => slots.get(key)?.result === result ? value : "");
      slots.set(key, { input: url, result, release: lease.release });
      return result;
    },
    isCurrent(key, result) { return slots.get(key)?.result === result; },
    release,
    clear,
    dispose() { disposed = true; clear(); },
  };
}


/* 离线数据只存在本标签页。投影字段跟随 ConsoleService 与六个卡带的 HTTP DTO。 */
const CLOCK = {
  clock_mode: "realtime", speed_multiplier: 1, tick_interval_minutes: 90,
  low_power_enabled: true, low_power_idle_hours: 48, low_power_multiplier: 3,
};
const LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"];
const STAGES = ["stranger", "acquaintance", "trusted", "close", "bonded"];
const TODO_STATES = ["pending", "completed", "cancelled"];
const DELIVERY_STATES = ["sent", "skipped", "dry_run", "failed"];
const DRAFT_STATES = ["pending", "committed", "discarded"];
const DRAFT_TYPES = ["region", "character", "story_arc"];

/** 以模拟墙钟的东八区时间生成接口使用的 ISO 字符串。 */
function wallIso(ms = Date.now()) {
  return new Date(ms + 8 * 3600000).toISOString().replace("Z", "+08:00");
}

/** 构造注册表中的设置控件投影，所有字段都提供稳定的默认值。 */
function setting(key, label, description, field_type, initial, min_val = null, max_val = null) {
  return { key, label, description, field_type, default: initial, options: [], min_val, max_val };
}

const panels = [
  { id: "map", title: "世界地图", icon: "◇", order: 10, module_js: "js/map_view.js", badge_key: "" },
  { id: "chronicle", title: "世界编年史", icon: "◷", order: 20, module_js: "js/panels/chronicle.js", badge_key: "" },
  { id: "characters", title: "角色档案", icon: "♧", order: 30, module_js: "js/panels/characters.js", badge_key: "pending_todos" },
  { id: "compiler", title: "内容编译器", icon: "▤", order: 40, module_js: "js/panels/compiler.js", badge_key: "pending_drafts" },
  { id: "settings", title: "设置中心", icon: "⚙", order: 50, module_js: "js/panels/settings.js", badge_key: "recent_errors" },
];
const modules = [
  ["world_packs", "世界内容包", "管理大区、地点和角色"],
  ["director", "世界导演", "调度世界事件和暗线"],
  ["chat_bridge", "对话桥接", "将角色状态与会话连接"],
  ["content_compiler", "内容编译器", "将资料编译为待审草案"],
  ["proactive", "主动联系", "控制主动消息的发送"],
  ["visual_nai", "视觉生图", "按需生成场景配图"],
].map(([route_namespace, name, desc]) => ({
  id: "mod_" + route_namespace, route_namespace, name, desc, enabled: true,
  settings_schema: route_namespace === "director"
    ? [setting("max_scene_turns", "剧场轮数", "控制模拟微型剧场的轮次", "int", 4, 4, 6)] : [],
}));
const llm_purposes = [
  { key: "director", label: "世界导演", desc: "构建下一幕世界事件" },
  { key: "actor", label: "微型剧场", desc: "生成角色的对话与动作" },
  { key: "compiler", label: "内容编译", desc: "生成可审批的草案" },
];
const channels = [{ channel_type: "vocechat_dm", label: "VoceChat 私聊", desc: "角色专属会话", enabled: true, supports_image: true }];
const media_providers = [{ provider_id: "nai_image", label: "NAI 生图", desc: "生成场景图像", enabled: true, media_types: ["image"] }];
const content_sources = [
  { source_type: "tavily_search", label: "联网搜索", desc: "按关键词采集资料", enabled: true, input_kind: "query" },
  { source_type: "wiki_url", label: "Wiki 链接", desc: "从网页提取资料", enabled: true, input_kind: "url" },
  { source_type: "video_text", label: "视频文稿", desc: "直接粘贴视频文稿", enabled: true, input_kind: "text" },
];
const providers = [
  { id: "mock-balanced", label: "离线示例 · 均衡", driver_type: "mock" },
  { id: "mock-fast", label: "离线示例 · 快速", driver_type: "mock" },
];
const sessions = [
  { session_umo: "mock:PrivateMessage:harbor", channel_type: "vocechat_dm", label: "离线会话 · 港口" },
  { session_umo: "mock:PrivateMessage:relay", channel_type: "vocechat_dm", label: "离线会话 · 中继站" },
];

/** 构建地点 DTO，无实测地图时坐标只代表拓扑草图。 */
function makeLocation(id, region_id, name, x, y, fields = {}) {
  return {
    id, region_id, name, x, y, subtitle: "", node_type: "landmark", atmosphere: "",
    neighbors: [], danger_level: 0, current_weather: null, tacet_anomaly: false, locked_fields: [], ext: {}, ...fields,
  };
}

/** 构建大区 DTO。地点始终从同一份顶层列表重新投影。 */
function makeRegion(id, name, fields = {}) {
  return {
    id, name, theme_accent: "#d4af37", theme_secondary: "#2fb8a6", background_image_url: "",
    description: "", locations: [], source_urls: [], locked_fields: [], ext: {}, ...fields,
  };
}

/** 构建角色视觉 DTO，光环属性由档案数据给出。 */
function makeVisual(fields = {}) {
  return {
    danbooru_name_hint: "", danbooru_tag: "", avatar_url: "", signature_traits: "", halo_mode: "none",
    default_outfit: "", current_outfit: "", wardrobe: {}, ext: {}, ...fields,
  };
}

/** 构建模拟角色档案。首发对于外部素材和人设一律填写原创语义占位。 */
function makeCharacter(id, name, fields = {}) {
  return {
    id, name, title: "", active_tier: "resident", origin_type: "native", origin_world: "",
    arrival_context: "", world_knowledge: [], personality: "安静而专注。", stage_guidelines: {},
    cross_world_hooks: "", schedule_hints: {}, visual: makeVisual(), current_location_id: "harbor",
    mood: "平静", mood_score: 76, energy: 83, resonance_stability: 94,
    current_activity: "监听港口频段", inner_monologue: "", short_term_goal: "", aftermath_hook: "",
    channel_bindings: [], locked_fields: [], ext: {}, ...fields,
  };
}

/** 通道样例仅含固定掩码，Mock 写入时不会储存真实密钥。 */
function makeBinding(fields = {}) {
  return {
    channel_type: "vocechat_dm", enabled: true, is_primary: false, bot_uid: null,
    api_key: "", target_id: "", bound_session_umo: "", persona_mode: "takeover", ext: {}, ...fields,
  };
}

/** 构造有向关系读 DTO，写入端的 affinity 与 impression 在边界映射。 */
function makeRelation(source_id, target_id) {
  return {
    source_id, target_id, stage: "stranger", affection: 0, trust: 0, tags: [],
    latest_impression: "", updated_at: wallIso(), ext: {},
  };
}

const regions = [
  makeRegion("jinzhou", "瑝珑 · 今州", { description: "山城沿水而立，灯火与共鸣信号一起穿过薄雾。" }),
  makeRegion("black_shores", "黑海岸", {
    theme_accent: "#4d9eff", theme_secondary: "#5ce1d6", description: "冷蓝星海下，中继塔记录着潮汐和异常声纹。",
  }),
];
const locations = [
  makeLocation("harbor", "jinzhou", "归潮港", 28, 54, {
    subtitle: "港口信标", node_type: "beacon", atmosphere: "薄雾笼着码头，近处有巡船的回声。",
    neighbors: ["lookout", "relay"],
  }),
  makeLocation("lookout", "jinzhou", "临山观测所", 62, 33, { atmosphere: "石阶靠着山脊。", neighbors: ["harbor"] }),
  makeLocation("relay", "black_shores", "海岸中继塔", 44, 37, {
    node_type: "beacon", atmosphere: "深蓝海水映出数据光束。", neighbors: ["harbor", "rift"],
  }),
  makeLocation("rift", "black_shores", "静潮裂隙", 74, 62, {
    node_type: "tacet_field", atmosphere: "监测仪报告频率偏移。", danger_level: 2, tacet_anomaly: true, neighbors: ["relay"],
  }),
];
const characters = [
  makeCharacter("visitor", "异界来客", {
    title: "加密频段访客", active_tier: "main", origin_type: "visitor", origin_world: "异界",
    arrival_context: "沿陌生频段抵达归潮港。", world_knowledge: ["中枢信标", "港口巡船"],
    resonance_stability: 67, visual: makeVisual({ halo_mode: "subtle_reactive", danbooru_name_hint: "visitor" }),
    channel_bindings: [makeBinding({ is_primary: true, bot_uid: 1, target_id: "1",
      bound_session_umo: sessions[0].session_umo, api_key: "***已配置***" })],
    short_term_goal: "辨认信标来源", aftermath_hook: "留意下一次频率回响",
  }),
  ...[
    ["steward", "城务长", "山城守护者", "lookout"],
    ["advisor", "策务顾问", "城中记录官", "lookout"],
    ["guard", "城防巡卫", "港口巡逻队", "harbor"],
    ["ranger", "巡行信使", "远行向导", "harbor"],
    ["investigator", "频谱调查员", "海岸巡查员", "relay"],
  ].map(([id, name, title, current_location_id]) => makeCharacter(id, name, { title, current_location_id })),
];
const player = {
  id: "player", name: "旅人", identity_title: "终端观察员", bio: "记录世界信号的巡行者。",
  home_location_id: "harbor", appearance_hint: "", notes: "", ext: {},
};

/** 构造暗线 DTO，当前节点和伏笔供地图、编年史及设置面板复用。 */
function makeArc(id, title, fields = {}) {
  return {
    id, title, premise: "", status: "active", progress: 0, involved_characters: [],
    current_beat: "", next_foreshadowing: "", locked_fields: [], ext: {}, ...fields,
  };
}

const arcs = [makeArc("arrival", "陌生频段的来信", {
  premise: "一次计划外的信号拨通了港口的终端。", progress: 24, involved_characters: ["visitor", "guard"],
  current_beat: "截获港口的加密波段", next_foreshadowing: "七分钟后再次监听",
})];
const todos = [{
  id: "promise-1", character_id: "visitor", content: "在归潮港核对加密频段的记录",
  due_hint: "下次巡船归港前", due_time_iso: null, status: "pending",
  source_summary: "通过终端约定", created_at: wallIso(), ext: {},
}];
const world = {
  ...CLOCK, schema_version: "2.0", world_time_iso: "2026-12-02T19:04:00+08:00",
  tick_count: 7, prologue_completed: true, global_weather: "薄雾", player_location_id: "harbor",
  debug_mode: false, log_level: "INFO", dry_run_mode: false, quiet_hours_start: "23:00", quiet_hours_end: "07:00",
  max_proactive_per_day: 6, max_images_per_day: 2, proactive_cooldown_minutes: 90,
  max_unanswered_proactive: 2, chat_idle_summary_minutes: 10, model_routes: {},
  enabled_modules: Object.fromEntries(modules.map(({ id }) => [id, true])), module_settings: {}, ext: {},
};
const usage = {
  call_count: 4, prompt_tokens: 2140, completion_tokens: 860, total_tokens: 3000,
  by_purpose: {
    director: { call_count: 1, prompt_tokens: 420, completion_tokens: 180, total_tokens: 600 },
    actor: { call_count: 3, prompt_tokens: 1720, completion_tokens: 680, total_tokens: 2400 },
  },
};
const relations = [{ ...makeRelation("visitor", "player"), affection: 12, trust: 18, tags: ["已交换频段"] }];
const diaries = [{
  id: "diary-1", character_id: "visitor", world_date: "2026-12-02", title: "归潮",
  content: "雾把船的边缘藏起来了。靠近时，才发现灯一直亮着。",
  hidden_emotion: "隐约期待", created_at: wallIso(), ext: {},
}];
const drafts = [{
  id: "draft-1", draft_type: "region", source_type: "video_text", status: "pending",
  target_id: "jinzhou", payload: { ...regions[0], description: "薄雾沿着水面穿过山城。" },
  source_summary: "港口观察摘录", warnings: [], created_at_iso: wallIso(), updated_at_iso: wallIso(),
}];
const delivery = [{
  id: 1, character_id: "visitor", event_id: "event-7", kind: "text", status: "sent", reason: "主动联系已送达",
  summary: "港口信号恢复稳定。", sent_at_iso: wallIso(), wall_date: wallIso().slice(0, 10),
  is_dry_run: false, answered: false, trace_id: "trace-7",
}, {
  id: 2, character_id: "visitor", event_id: "event-7", kind: "image", status: "skipped", reason: "示例暂不发送图片",
  summary: "中继塔观测记录", sent_at_iso: wallIso(), wall_date: wallIso().slice(0, 10),
  is_dry_run: false, answered: false, trace_id: "trace-7",
}];
const mockAssets = new Map();
let logs = [];
let lastActivity = Date.now() - 49 * 3600000;
let tickRunning = false;
let mockMode = "clean";
let serial = 10;

/** 生成可比较的示例标识，和真实 ID 一样作为不透明字符串使用。 */
function nextId(prefix) {
  serial += 1;
  return prefix + "-" + serial;
}

/** 模拟事件及四轮原创对话，调试链路独立存在且按调试门禁投影。 */
function makeEvent(id, tick_id, location, fields = {}) {
  const local = characters.filter((character) => character.current_location_id === location?.id
    && character.active_tier !== "dormant").slice(0, 2);
  const dialogue = ["港口的雾散了一点。", "接收器上还有一条回波。", "先记录下来。", "那我再校准一次。"];
  return {
    id, tick_id, world_time_iso: world.world_time_iso, region_id: location?.region_id ?? "",
    location_id: location?.id ?? "", scene_mode: "in_person", category: "daily",
    title: "归潮港的回波", summary: "巡查员记录了一组短暂出现的信号。",
    participants: local.map(({ id }) => id), dialogues: local.length ? dialogue.map((text, index) => {
      const speaker = local[index % local.length];
      return { speaker_id: speaker.id, speaker_name: speaker.name, action: index === 0 ? "看向收讯仪" : "", dialogue: text };
    }) : [], planned_moves: [], state_changes: {}, is_milestone: false, is_public: true,
    trace: { trace_id: "trace-" + id, phase: "mock" }, ext: {}, ...fields,
  };
}
const events = [makeEvent("event-7", 7, locations[0], { is_milestone: true })];
const queue = [];

/** 返回随调试模式切换的事件投影，纯净态不会泄露已保存的 Trace。 */
function eventView(event) {
  const { trace, ...data } = event;
  return world.debug_mode ? event : data;
}

/** 生成当前故事快照；配置、资料、日志和会话保留在读档之外。 */
function makeSnapshot(id, label, is_auto) {
  return {
    summary: { id, label, is_auto, created_at_iso: wallIso(), world_time_iso: world.world_time_iso, tick_count: world.tick_count },
    story: structuredClone({
      world: take(world, ["world_time_iso", "tick_count", "prologue_completed", "global_weather", "player_location_id"]),
      arcs, todos, relations, events, diaries, queue,
      characterState: characters.map((entry) => take(entry, ["id", "current_location_id", "mood", "mood_score", "energy",
        "resonance_stability", "current_activity", "inner_monologue", "short_term_goal", "aftermath_hook"])),
    }),
  };
}
const snapshots = [
  makeSnapshot("snapshot-manual", "港口观测前", false),
  makeSnapshot("snapshot-auto", "世界日自动存档", true),
];

/** 返回指定字段的独立字典，用于精确 DTO 投影。 */
function take(source, keys) {
  return Object.fromEntries(keys.map((key) => [key, source[key]]));
}

/** 真实接线使用统一成功信封；Mock 也走同样的解包路径。 */
function success(data) {
  return { status: "ok", data: structuredClone(data), server_time_iso: wallIso() };
}

/** 以包装后的 HTTP 业务错误模拟 Bridge 的非 2xx reject。 */
function fail(status, code, message) {
  throw { response: { status, data: { status: "error", code, message } } };
}

/** 常用校验失败统一中文提示，路由在需要时可提供特定的错误码。 */
function invalid(code = "INVALID_REQUEST", message = "请求字段、类型或取值无效") {
  fail(400, code, message);
}

/** 统一拒绝未知字段、数组、null 和基本类型。 */
function shape(value, keys, code) {
  if (!value || typeof value !== "object" || Array.isArray(value) || Object.keys(value).some((key) => !keys.includes(key))) {
    invalid(code);
  }
  return value;
}

/** 校验必填非空文本并保留原始值。 */
function required(value, code) {
  if (typeof value !== "string" || !value.trim()) invalid(code);
  return value;
}

/** 读取可选查询字符串，可同时校验取值枚举。 */
function optText(query, key, values) {
  if (!(key in query)) return undefined;
  if (typeof query[key] !== "string" || (values && !values.includes(query[key]))) invalid();
  return query[key];
}

/** 验证可选整数，读取 URL 的十进制整数形式与 JSON 数字。 */
function queryInteger(value, defaultValue, min, max = Number.MAX_SAFE_INTEGER) {
  if (value === undefined) return defaultValue;
  const number = typeof value === "string" && /^\d+$/.test(value) ? Number(value) : value;
  if (!Number.isSafeInteger(number) || number < min || number > max) invalid();
  return number;
}

/** 适配标准分页，以及只公开 items 与 total 的投递日志。 */
function page(items, query, full = true) {
  const number = queryInteger(query.page, 1, 1);
  const size = queryInteger(query.page_size, 20, 1, 100);
  const result = { items: items.slice((number - 1) * size, number * size), total: items.length };
  if (full) Object.assign(result, { page: number, page_size: size });
  return result;
}

/** 从列表按标识读取实体并报告一致的业务错误。 */
function lookup(items, id, code, message) {
  const item = items.find((entry) => entry.id === id);
  if (!item) fail(404, code, message);
  return item;
}

/** 以最终产物替换列表中的对应成员，新增时保持确定的显示顺序。 */
function upsert(items, value) {
  const index = items.findIndex((entry) => entry.id === value.id);
  if (index < 0) items.push(value);
  else items[index] = value;
}

/** 大区和扁平地点来自同一模拟视图，避免编辑后出现两份数据。 */
function regionView(region) {
  return { ...region, locations: locations.filter((item) => item.region_id === region.id) };
}

/** 返回绑定占用，只让当前已启用的绑定占用宿主会话。 */
function sessionViews() {
  return sessions.map((session) => ({
    ...session, bound_character_id: characters.find(({ channel_bindings }) => channel_bindings.some((binding) =>
      binding.enabled && binding.channel_type === session.channel_type && binding.bound_session_umo === session.session_umo))?.id ?? null,
  }));
}

/** 组装运行态使用的清单，面板只登记在清单中。 */
function manifestView() {
  return {
    contract_version: "2.0", panels: [...panels].sort((a, b) => a.order - b.order), llm_purposes, channels,
    modules: modules.map((mod) => ({ ...mod, enabled: world.enabled_modules[mod.id] })), media_providers, content_sources,
  };
}

/** 按过去 24 小时计算错误角标，不受日志过滤或调试开关影响。 */
function errorLogs() {
  const since = Date.now() - 24 * 3600000;
  return logs.filter((log) => log.level === "ERROR" && Date.parse(log.ts_iso) >= since);
}

/** 依运行配置计算巡航；不把巡航混同暂停。 */
function cruise() {
  const low_power_mode = world.low_power_enabled && Date.now() - lastActivity >= world.low_power_idle_hours * 3600000;
  return {
    low_power_mode, effective_tick_interval_minutes: low_power_mode
      ? Math.min(1440, Math.ceil(world.tick_interval_minutes * world.low_power_multiplier)) : world.tick_interval_minutes,
  };
}

/** 返回现实自然日内确实送达的配额使用量，示例的日期与墙钟同源。 */
function used(kind) {
  return delivery.filter((entry) => entry.kind === kind && entry.status === "sent" && !entry.is_dry_run
    && entry.wall_date === wallIso().slice(0, 10)).length;
}

/** 输出 ConsoleService 的状态 DTO。 */
function statusView() {
  return {
    ...take(world, ["tick_count", "debug_mode", "world_time_iso", "global_weather"]),
    tick_running: tickRunning, latest_event_id: events[0]?.id ?? null, today_proactive_count: used("text"),
    today_image_count: used("image"), recent_error_count: errorLogs().length,
    ...cruise(), llm_usage_today: { date: wallIso().slice(0, 10), ...usage },
  };
}

/** 输出 ConsoleService 的首屏 DTO。 */
function bootstrapView() {
  const pending_todos = todos.filter(({ status }) => status === "pending");
  return {
    world_state: world, player_profile: player, regions: regions.map(regionView), locations, characters, relations,
    active_arcs: arcs.filter(({ status }) => status === "active"), pending_todos, available_providers: providers,
    available_sessions: sessionViews(), badges: {
      pending_drafts: drafts.filter(({ status }) => status === "pending").length,
      pending_todos: pending_todos.length, recent_errors: errorLogs().length,
    }, llm_usage_today: { date: wallIso().slice(0, 10), ...usage },
  };
}

/**
 * 切换离线预览情景，不重置玩家的世界编辑或面板注册。
 * @param {"clean"|"debug"|"error"} mode 离线状态
 * @returns {boolean} 是否在 Mock 中应用成功
 */
export function setMockMode(mode) {
  if (!mock || !["clean", "debug", "error"].includes(mode)) return false;
  mockMode = mode;
  world.debug_mode = mode === "debug";
  if (!world.debug_mode) world.dry_run_mode = false;
  logs = logs.filter(({ event }) => event !== "mock.sample");
  if (mode !== "clean") logs.unshift({
    ts_iso: wallIso(), level: "ERROR", module: "director", trace_id: "trace-7", event: "mock.sample",
    message: "模拟信号采集超时，请重试", detail: { phase: "collect" }, traceback: "",
  });
  return true;
}

/** @returns {"clean"|"debug"|"error"} 最近选择的预览情景 */
export function getMockMode() {
  return mockMode;
}

/**
 * 向 Mock 能力清单登记任意同源 ES Module。调用 store.refreshManifest() 即可同步导航。
 * @param {{id?: string, title?: string, icon?: string, order?: number, module_js?: string, badge_key?: string}} [panel]
 * @returns {object|null} 登记后的面板 DTO，真实连接中为 null
 */
export function registerMockPanel(panel = {}) {
  if (!mock) return null;
  const defaults = {
    id: nextId("preview"), title: "信标检查", icon: "◈", order: 90, module_js: "js/api.js", badge_key: "",
  };
  shape(panel, Object.keys(defaults));
  const spec = { ...defaults, ...panel };
  if (panels.some(({ id }) => id === spec.id) || !Number.isInteger(spec.order)
    || ["id", "title", "icon", "module_js", "badge_key"].some((key) => typeof spec[key] !== "string")
    || !spec.id.trim() || !spec.title.trim()) invalid();
  panels.push(spec);
  return structuredClone(spec);
}


/** 校验融合后的时钟配置，再一次更新世界状态。 */
function clockNext(patch) {
  const code = "INVALID_CLOCK_CONFIG";
  const bad = () => invalid(code, "时钟或低功耗巡航参数无效");
  const next = { ...take(world, Object.keys(CLOCK)), ...patch };
  const ranged = (value, min, max) => Number.isFinite(value) && value >= min && value <= max;
  if (!["realtime", "scaled", "paused"].includes(next.clock_mode) || typeof next.low_power_enabled !== "boolean") bad();
  if (patch.clock_mode === "realtime" && !("speed_multiplier" in patch)) next.speed_multiplier = 1;
  if (!ranged(next.speed_multiplier, 1, 48) || (next.clock_mode === "realtime" && next.speed_multiplier !== 1)
    || !Number.isInteger(next.tick_interval_minutes) || !ranged(next.tick_interval_minutes, 5, 1440)
    || !Number.isInteger(next.low_power_idle_hours) || next.low_power_idle_hours < 1
    || !ranged(next.low_power_multiplier, 1, 48)) bad();
  return next;
}

/** 根据 M1 的通用门禁拒绝特权操作。 */
function requireDebug(enabled = world.debug_mode) {
  if (!enabled) fail(403, "DEBUG_MODE_REQUIRED", DEBUG_REQUIRED);
}

/** 读取世界设置的公开四键，GET 另含可编辑的角色档案。 */
function settingsView() {
  return { world_state: world, player_profile: player, ...take(world, ["enabled_modules", "module_settings"]) };
}

/** 按 Registry 的 SettingFieldSpec 校验 JSON 类型、可空默认值、范围及枚举选项。 */
function settingValueValid(value, field) {
  if (value === null) return field.default === null;
  switch (field.field_type) {
    case "bool":
      return typeof value === "boolean";
    case "int":
    case "float": {
      const validNumber = field.field_type === "int"
        ? Number.isInteger(value) : typeof value === "number" && Number.isFinite(value);
      // 上下界各自可缺省；声明了边界才做包含端点的比较。
      return validNumber
        && (field.min_val === null || field.min_val === undefined || value >= field.min_val)
        && (field.max_val === null || field.max_val === undefined || value <= field.max_val);
    }
    case "select":
      return typeof value === "string" && field.options.some((option) => option.value === value);
    case "time":
      return typeof value === "string" && /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(value);
    case "string":
    case "text":
      return typeof value === "string";
    default:
      return false;
  }
}

/** 模拟设置原子保存，按声明校验模型、卡带和表单动态键。 */
function saveSettings(body) {
  const code = "INVALID_SETTINGS";
  const bad = () => invalid(code, "设置字段、类型或取值无效");
  const limits = {
    max_proactive_per_day: [0, 30], max_images_per_day: [0, 15], proactive_cooldown_minutes: [5, 1440],
    max_unanswered_proactive: [1, 5], chat_idle_summary_minutes: [1, 120],
  };
  shape(body, ["world_settings", "player_profile", "enabled_modules", "module_settings"], code);
  const patch = shape(body.world_settings === undefined ? {} : body.world_settings, [
    ...Object.keys(CLOCK), ...Object.keys(limits), "debug_mode", "log_level", "dry_run_mode",
    "quiet_hours_start", "quiet_hours_end", "model_routes",
  ], code);
  const updatedPlayer = shape(body.player_profile === undefined ? {} : body.player_profile,
    Object.keys(player).filter((key) => key !== "id"), code);
  const known = modules.map(({ id }) => id);
  const enabled = shape(body.enabled_modules === undefined ? {} : body.enabled_modules, known, code);
  const modulePatch = shape(body.module_settings === undefined ? {} : body.module_settings, known, code);
  const checkedClock = clockNext(Object.fromEntries(Object.entries(patch).filter(([key]) => Object.hasOwn(CLOCK, key))));
  const checked = { ...world, ...patch, ...checkedClock };
  if (Object.entries(limits).some(([key, [min, max]]) =>
    !Number.isInteger(checked[key]) || checked[key] < min || checked[key] > max)) bad();
  if (typeof checked.debug_mode !== "boolean" || typeof checked.dry_run_mode !== "boolean"
    || !LEVELS.includes(checked.log_level) || !Object.values(enabled).every((value) => typeof value === "boolean")) bad();
  if (["quiet_hours_start", "quiet_hours_end"].some((key) =>
    typeof checked[key] !== "string" || !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(checked[key]))) bad();
  if (patch.dry_run_mode === true) requireDebug(checked.debug_mode);
  if (!checked.debug_mode) checked.dry_run_mode = false;

  if ("model_routes" in patch) {
    const routes = shape(patch.model_routes, llm_purposes.map(({ key }) => key), code);
    if (!Object.values(routes).every((value) => value === "" || providers.some(({ id }) => id === value))) bad();
    checked.model_routes = { ...world.model_routes, ...routes };
  }
  for (const [key, value] of Object.entries(updatedPlayer)) {
    if (key === "ext" ? !value || typeof value !== "object" || Array.isArray(value) : typeof value !== "string") bad();
  }
  if ("home_location_id" in updatedPlayer) lookup(locations, updatedPlayer.home_location_id, "LOCATION_NOT_FOUND", "未找到家园地点");
  const settings = { ...world.module_settings };
  for (const [id, values] of Object.entries(modulePatch)) {
    const fields = modules.find((mod) => mod.id === id).settings_schema;
    shape(values, fields.map(({ key }) => key), code);
    for (const field of fields) {
      if (Object.hasOwn(values, field.key) && !settingValueValid(values[field.key], field)) bad();
    }
    settings[id] = { ...settings[id], ...values };
  }
  checked.enabled_modules = { ...world.enabled_modules, ...enabled };
  checked.module_settings = settings;
  Object.assign(world, checked);
  Object.assign(player, updatedPlayer);
  if ([patch, updatedPlayer, enabled, modulePatch].some((value) => Object.keys(value).length)) lastActivity = Date.now();
  return settingsView();
}

/** 为移动接口组装与后端一致的精简在场角色 DTO。 */
function presentCharacters(location) {
  const fields = ["id", "name", "title", "active_tier", "current_location_id", "mood", "resonance_stability", "current_activity"];
  return characters.filter((entry) => entry.current_location_id === location && entry.active_tier !== "dormant")
    .map((entry) => ({ ...take(entry, fields), visual: take(entry.visual, ["avatar_url", "halo_mode"]) }));
}

/** 用声明的真实图片文件头检查模拟上传，且名称与后端一样来自完整内容哈希。 */
async function mockUpload(body) {
  const code = "INVALID_ASSET";
  shape(body, ["filename", "mime_type", "data_base64"], code);
  const filename = required(body.filename, code);
  const base64 = required(body.data_base64, code);
  const extension = filename.split(".").pop().toLowerCase();
  if (!/^[\p{L}\p{N}_-][\p{L}\p{N}_.-]{0,254}$/u.test(filename) || filename.includes("..")
    || /^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])$/i.test(filename.split(".")[0])) {
    invalid(code, "上传文件名不合法");
  }
  if (!filename.includes(".") || !Object.hasOwn(MEDIA_TYPES, extension) || body.mime_type !== MEDIA_TYPES[extension]) {
    invalid(code, "图片扩展名与声明类型必须匹配，仅支持 PNG、JPEG 和 WebP");
  }
  if (base64.length > 4 * Math.ceil(MAX_ASSET_BYTES / 3)) invalid(code, "图片大小不能超过 5 MB");
  if (base64.length % 4 || !/^[a-z0-9+/]+={0,2}$/i.test(base64)) invalid(code, "图片的 Base64 编码无效");
  const data_url = "data:" + body.mime_type + ";base64," + base64;
  let blob;
  try { blob = imageBlob(data_url); } catch { invalid(code, "图片的 Base64 编码无效"); }
  if (blob.size > MAX_ASSET_BYTES) invalid(code, "图片大小不能超过 5 MB");
  const buffer = await blob.arrayBuffer();
  const header = new Uint8Array(buffer, 0, Math.min(12, blob.size));
  const starts = (bytes) => bytes.every((byte, index) => byte === header[index]);
  const kind = starts([137, 80, 78, 71, 13, 10, 26, 10]) ? "image/png"
    : starts([255, 216, 255]) ? "image/jpeg"
      : starts([82, 73, 70, 70]) && String.fromCharCode(...header.slice(8, 12)) === "WEBP" ? "image/webp" : "";
  if (kind !== body.mime_type) invalid(code, "图片文件头与声明类型不符");
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  const content_hash = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
  const asset_name = content_hash.slice(0, 16) + "." + (extension === "jpeg" ? "jpg" : extension);
  if (mockAssets.has(asset_name) && mockAssets.get(asset_name).content_hash !== content_hash) {
    fail(409, "ASSET_HASH_COLLISION", "素材短名称发生冲突，原素材已保留");
  }
  const size_bytes = blob.size;
  mockAssets.set(asset_name, { filename: asset_name, mime_type: kind, content_hash, size_bytes, data_url });
  lastActivity = Date.now();
  return { asset_name, asset_url: "asset://" + asset_name, content_hash, size_bytes };
}

/** 过滤和分页调试日志，同时保留未过滤的近 24 小时错误计数。 */
function queryLogs(query) {
  shape(query, ["level", "module", "trace_id", "keyword", "limit"]);
  const level = optText(query, "level", LEVELS);
  const module = optText(query, "module");
  const trace = optText(query, "trace_id");
  const keyword = optText(query, "keyword")?.toLowerCase();
  const limit = queryInteger(query.limit, 100, 1, 500);
  const items = logs.filter((log) => (!level || log.level === level) && (!module || log.module === module)
    && (!trace || log.trace_id === trace) && (!keyword || (log.message + log.event + JSON.stringify(log.detail)).toLowerCase().includes(keyword)));
  return { items: items.slice(0, limit), recent_error_count: errorLogs().length,
    log_file_size_bytes: new TextEncoder().encode(logs.map((log) => JSON.stringify(log) + "\n").join("")).length };
}

/** 聚合调试导出严格七键，样本字段与日志、世界设置复用。 */
function exportLogs() {
  const recent_logs = logs.slice(0, 300);
  const groups = new Map();
  for (const log of recent_logs) {
    if (!log.trace_id) continue;
    if (!groups.has(log.trace_id)) groups.set(log.trace_id, []);
    groups.get(log.trace_id).unshift(log);
  }
  return {
    exported_at_iso: wallIso(), plugin_version: "2.0.0",
    world_state_summary: { ...take(world, ["world_time_iso", "clock_mode", "speed_multiplier", "tick_count",
      "global_weather", "player_location_id", "debug_mode", "dry_run_mode", "log_level", "low_power_enabled"]), ...cruise() },
    manifest_summary: { contract_version: "2.0", enabled_modules: modules.filter(({ id }) => world.enabled_modules[id]).map(({ id }) => id) },
    recent_logs, recent_traces: Array.from(groups, ([trace_id, records]) => ({
      trace_id, first_ts_iso: records[0].ts_iso, last_ts_iso: records.at(-1).ts_iso, records,
    })), error_summary: { recent_error_count: errorLogs().length, recent_errors: errorLogs() },
  };
}

/** 故事恢复保留运行设置、资料、角色配置及调试日志，先记录保护性快照。 */
function restoreSnapshot(id) {
  const target = snapshots.find(({ summary }) => summary.id === id);
  if (!target) fail(404, "SNAPSHOT_NOT_FOUND", "未找到指定快照");
  guardTick();
  const backup = makeSnapshot(nextId("snapshot"), "恢复前安全备份", false);
  snapshots.unshift(backup);
  const story = structuredClone(target.story);
  Object.assign(world, story.world);
  for (const entry of story.characterState) {
    const character = characters.find(({ id: characterId }) => characterId === entry.id);
    if (character) Object.assign(character, entry);
  }
  for (const [items, saved] of [[arcs, story.arcs], [todos, story.todos], [relations, story.relations],
    [events, story.events], [diaries, story.diaries], [queue, story.queue]]) {
    items.splice(0, items.length, ...saved);
  }
  lastActivity = Date.now();
  const warnings = [];
  if (!locations.some(({ id: locationId }) => locationId === player.home_location_id)) {
    player.home_location_id = locations.find(({ node_type }) => node_type === "beacon")?.id ?? locations[0]?.id ?? "";
    warnings.push("家园地点已失效，已恢复至可用地点");
  }
  return { restored_id: id, backup_id: backup.summary.id, ...(warnings.length ? { warnings } : {}) };
}

/** 推演和读档共用运行互斥。 */
function guardTick() {
  if (tickRunning) fail(409, "TICK_IN_PROGRESS", "世界正在推演中，请稍候片刻再操作");
}

// 主干路由用方法与短路径组成精确表，同一资源可同时提供 GET 与 POST。
const coreRoutes = {
  "GET manifest": (query) => { shape(query, []); return manifestView(); },
  "GET bootstrap": (query) => { shape(query, []); return bootstrapView(); },
  "GET status": (query) => { shape(query, []); return statusView(); },
  "GET clock": (query) => { shape(query, []); return { world_state: world }; },
  "GET settings": (query) => { shape(query, []); return { ...settingsView(), characters }; },
  "POST clock": (body) => {
    const patch = shape(body, Object.keys(CLOCK), "INVALID_CLOCK_CONFIG");
    Object.assign(world, clockNext(patch));
    if (Object.keys(patch).length) lastActivity = Date.now();
    return { world_state: world };
  },
  "POST player/move": (body) => {
    shape(body, ["location_id"]);
    const location = lookup(locations, required(body.location_id), "LOCATION_NOT_FOUND", "未找到指定地点");
    world.player_location_id = location.id;
    lastActivity = Date.now();
    return { world_state: world, present_characters: presentCharacters(location.id) };
  },
  "POST settings/save": saveSettings,
  "GET snapshots": (query) => {
    shape(query, []);
    return { items: snapshots.map(({ summary }) => summary).sort((a, b) =>
      Date.parse(b.created_at_iso) - Date.parse(a.created_at_iso) || b.id.localeCompare(a.id)) };
  },
  "POST snapshots/create": (body) => {
    shape(body, ["label"]);
    const label = required(body.label);
    const snapshot = makeSnapshot(nextId("snapshot"), label, false);
    snapshots.unshift(snapshot);
    lastActivity = Date.now();
    return { snapshot: snapshot.summary };
  },
  "POST snapshots/restore": (body) => {
    shape(body, ["snapshot_id"]);
    return restoreSnapshot(required(body.snapshot_id));
  },
  "POST snapshots/delete": (body) => {
    shape(body, ["snapshot_id"]);
    const id = required(body.snapshot_id);
    const index = snapshots.findIndex(({ summary }) => summary.id === id);
    if (index < 0) fail(404, "SNAPSHOT_NOT_FOUND", "未找到指定快照");
    if (snapshots[index].summary.is_auto) invalid("AUTO_SNAPSHOT_PROTECTED", "自动快照不能手动删除");
    snapshots.splice(index, 1);
    lastActivity = Date.now();
    return { deleted_id: id };
  },
  "POST assets/upload": mockUpload,
  "GET assets/get": (query) => {
    const code = "INVALID_ASSET_NAME";
    shape(query, ["name"], code);
    if (typeof query.name !== "string" || !ASSET_NAME.test(query.name)) {
      invalid(code, "请提供不带路径或前缀的有效素材名");
    }
    if (!mockAssets.has(query.name)) fail(404, "ASSET_NOT_FOUND", "未找到该素材");
    return mockAssets.get(query.name);
  },
  "POST debug/channel/test": (body) => {
    shape(body, ["character_id", "binding_index", "send_handshake"]);
    if (("binding_index" in body && !Number.isInteger(body.binding_index))
      || ("send_handshake" in body && typeof body.send_handshake !== "boolean")) invalid();
    const { channel_bindings } = lookup(characters, required(body.character_id), "CHARACTER_NOT_FOUND", "未找到指定角色");
    const enabled = channel_bindings.filter(({ enabled: active }) => active);
    const binding = "binding_index" in body ? channel_bindings[body.binding_index]
      : enabled.find(({ is_primary }) => is_primary) ?? enabled[0];
    if (!binding?.enabled) invalid("INVALID_BINDING_INDEX", "未找到指定的启用通道绑定");
    return { ok: false, latency_ms: 0, detail_zh: "离线预览未连接真实通道" };
  },
  "POST debug/llm/test": (body) => {
    shape(body, ["purpose"]);
    const purpose = required(body.purpose);
    if (!llm_purposes.some(({ key }) => key === purpose)) invalid("INVALID_LLM_PURPOSE", "该模型用途尚未注册");
    return { ok: true, provider_id: world.model_routes[purpose] || providers[0].id, latency_ms: 0,
      sample_preview: "结构化 JSON 示例", detail_zh: "离线模型样例通过",
      usage: { prompt_tokens: 15, completion_tokens: 7, total_tokens: 22 } };
  },
  "GET debug/logs": queryLogs,
  "GET debug/logs/export": (query) => { shape(query, []); return exportLogs(); },
  "POST debug/logs/clear": (body) => {
    shape(body, ["archive"]);
    if ("archive" in body && typeof body.archive !== "boolean") invalid();
    const cleared_count = logs.length;
    logs = [];
    return { cleared_count, archived_file: body.archive !== false && cleared_count ? "solaris-mock-archive.jsonl" : null };
  },
};


/** 校验普通字段的 JSON 类型，数组项和字典值也遵循相应 DTO。 */
function validateLike(patch, model, code) {
  for (const [key, value] of Object.entries(patch)) {
    const sample = model[key];
    if (sample === null) {
      if (value !== null && typeof value !== "string") invalid(code);
    } else if (Array.isArray(sample)) {
      if (!Array.isArray(value) || value.some((entry) => typeof entry !== "string")) invalid(code);
    } else if (typeof sample === "object") {
      if (!value || typeof value !== "object" || Array.isArray(value)
        || (key !== "ext" && Object.values(value).some((entry) => typeof entry !== "string"))) invalid(code);
    } else if (typeof value !== typeof sample || (typeof value === "number" && !Number.isFinite(value))) {
      invalid(code);
    }
  }
}

/** 大区和角色素材接受空值、绝对 HTTP(S) 或当前 Mock 已上传的素材。 */
function validateAssetReference(url, code) {
  if (url === "") return;
  const { name, external } = assetInput(url);
  if (!name && !external) invalid(code, "请输入有效的素材地址");
  if (name && !mockAssets.has(name)) fail(404, "ASSET_NOT_FOUND", "未找到该素材");
}

/** 构造合并后的人工作品，并将本次写入字段加入人工锁。 */
function edited(old, patch) {
  return { ...old, ...patch, locked_fields: [...new Set([...old.locked_fields, ...Object.keys(patch).filter((key) => key !== "id")])] };
}

/** 大区读写遵循组装后的完整 RegionPack；氛围色由业务数据提供。 */
function saveRegion(body) {
  const code = "INVALID_REGION";
  const id = required(body.id, code);
  const old = regions.find((entry) => entry.id === id);
  const defaultRegion = makeRegion(id, "");
  const keys = Object.keys(defaultRegion).filter((key) => !["locations", "locked_fields"].includes(key));
  shape(body, keys, code);
  validateLike(body, defaultRegion, code);
  const region = edited(old ?? defaultRegion, body);
  required(region.name, code);
  validateAssetReference(region.background_image_url, code);
  upsert(regions, region);
  return { region: regionView(region) };
}

/** 批量地点先构造全部候选，再校验邻接和顺序，失败时不改变原数据。 */
function saveLocations(body) {
  const code = "INVALID_LOCATION";
  const batch = "locations" in body;
  if (batch) shape(body, ["locations"], code);
  const patches = batch ? body.locations : [body];
  if (!Array.isArray(patches) || !patches.length) invalid(code);
  const model = makeLocation("", "", "", 0, 0);
  const seen = new Set();
  const candidates = patches.map((patch, index) => {
    const where = "locations[" + index + "] " + (typeof patch?.id === "string" ? patch.id + " " : "");
    shape(patch, Object.keys(model).filter((key) => key !== "locked_fields"), code);
    validateLike(patch, model, code);
    if (!patch.id?.trim() || seen.has(patch.id)) invalid(code, where + "id 缺失或重复");
    seen.add(patch.id);
    for (const key of ["x", "y"]) {
      if (!Number.isFinite(patch[key]) || patch[key] < 0 || patch[key] > 100) invalid(code, where + key + " 必须位于 0 到 100");
    }
    const node = edited(locations.find(({ id }) => id === patch.id) ?? model, patch);
    if (!node.name.trim() || !node.atmosphere.trim() || !node.region_id.trim()) invalid(code, where + "地点名称、氛围或大区无效");
    if (!regions.some(({ id }) => id === node.region_id)) fail(404, "REGION_NOT_FOUND", where + "region_id 引用的大区不存在");
    if (!Number.isInteger(node.danger_level) || node.danger_level < 0 || node.danger_level > 5
      || node.neighbors.includes(node.id) || new Set(node.neighbors).size !== node.neighbors.length) {
      invalid(code, where + "danger_level 或 neighbors 无效");
    }
    return node;
  });
  candidates.forEach((node, index) => {
    if (node.neighbors.some((id) => !seen.has(id) && !locations.some((entry) => entry.id === id))) {
      fail(404, "LOCATION_NOT_FOUND", "locations[" + index + "] " + node.id + " 的 neighbors 引用了不存在的地点");
    }
  });
  candidates.forEach((node) => upsert(locations, node));
  return { locations: candidates };
}

/** 移除未被正式档案使用的地点，并清理双向地图邻接引用。 */
function deleteLocation(body) {
  shape(body, ["location_id"]);
  const id = required(body.location_id);
  const node = lookup(locations, id, "LOCATION_NOT_FOUND", "未找到指定地点");
  if ([world.player_location_id, player.home_location_id, ...characters.map((entry) => entry.current_location_id)].includes(id)) {
    fail(409, "LOCATION_IN_USE", "该地点仍被玩家、家园或角色使用");
  }
  let removed = node.neighbors.length;
  locations.splice(locations.indexOf(node), 1);
  locations.forEach((location) => {
    const rest = location.neighbors.filter((neighbor) => neighbor !== id);
    removed += location.neighbors.length - rest.length;
    location.neighbors = rest;
  });
  return { deleted_id: id, removed_relations_count: removed };
}

/** 在模拟保存边界校验角色绑定，掩码只按声明的旧绑定身份匹配。 */
function characterBindings(entries, previous, characterId) {
  const code = "INVALID_CHANNEL_BINDING";
  if (!Array.isArray(entries)) invalid(code);
  const usedKeys = new Set();
  const bound = (binding) => JSON.stringify([binding.channel_type, binding.bound_session_umo]);
  const result = entries.map((entry) => {
    const model = makeBinding();
    shape(entry, Object.keys(model), code);
    const { bot_uid, ...rest } = entry;
    validateLike(rest, model, code);
    let uid;
    if (bot_uid != null) {
      if (!Number.isSafeInteger(bot_uid) && typeof bot_uid !== "string") invalid(code, BOT_UID_ERROR);
      try {
        uid = parseBotUid(String(bot_uid));
      } catch {
        invalid(code, BOT_UID_ERROR);
      }
      if (uid === null) invalid(code, BOT_UID_ERROR);
    }
    const binding = makeBinding({ ...rest, bot_uid: uid ?? null });
    if (!["takeover", "append"].includes(binding.persona_mode)) invalid(code);
    if (binding.api_key === "***已配置***") {
      const match = previous.filter((item) => item.channel_type === binding.channel_type
        && (binding.bound_session_umo ? item.bound_session_umo === binding.bound_session_umo
          : !item.bound_session_umo && item.bot_uid === binding.bot_uid && item.target_id === binding.target_id));
      if (match.length !== 1 || !match[0].api_key) invalid(code);
    }
    binding.api_key = binding.api_key ? "***已配置***" : "";
    const key = bound(binding);
    if (binding.bound_session_umo && (usedKeys.has(key) || (binding.enabled && characters.some((other) =>
      other.id !== characterId && other.channel_bindings.some((item) => item.enabled && bound(item) === key))))) {
      fail(409, "SESSION_BINDING_CONFLICT", "该会话已与角色绑定，请检查通道设置");
    }
    if (binding.bound_session_umo) usedKeys.add(key);
    return binding;
  });
  if (result.filter(({ enabled, is_primary }) => enabled && is_primary).length > 1) invalid(code);
  return result;
}

/** 合并角色及视觉，并一次提交通过字段校验的档案。 */
function saveCharacter(body) {
  const code = "INVALID_CHARACTER";
  const id = required(body.id, code);
  const model = makeCharacter(id, "", { personality: "" });
  const old = characters.find((entry) => entry.id === id);
  shape(body, Object.keys(model).filter((key) => key !== "locked_fields"), code);
  const { visual, channel_bindings, ...fields } = body;
  validateLike(fields, model, code);
  const character = edited(old ?? model, body);
  if (visual !== undefined) {
    shape(visual, Object.keys(model.visual), code);
    validateLike(visual, model.visual, code);
    character.visual = { ...(old ?? model).visual, ...visual };
  }
  if (!old) [character.name, character.personality, character.visual.danbooru_name_hint].forEach((value) => required(value, code));
  if (["mood_score", "energy", "resonance_stability"].some((key) =>
    !Number.isInteger(character[key]) || character[key] < 0 || character[key] > 100)) invalid(code);
  validateAssetReference(character.visual.avatar_url, code);
  lookup(locations, character.current_location_id, "LOCATION_NOT_FOUND", "未找到角色所在地点");
  if (channel_bindings !== undefined) character.channel_bindings = characterBindings(channel_bindings, old?.channel_bindings ?? [], id);
  upsert(characters, character);
  return { character };
}

/** 按写入契约映射 affection 和印象，在有向边上执行绝对赋值。 */
function saveRelation(body) {
  const code = "INVALID_RELATION";
  shape(body, ["source_id", "target_id", "stage", "affinity", "trust", "tags", "impression"], code);
  const { source_id, target_id, affinity, impression, ...fields } = body;
  required(source_id, code); required(target_id, code);
  if (source_id === "player" || source_id === target_id || Object.keys(body).length <= 2) invalid(code);
  const model = makeRelation(source_id, target_id);
  if (affinity !== undefined) fields.affection = affinity;
  if (impression !== undefined) fields.latest_impression = impression;
  validateLike(fields, model, code);
  if (("stage" in fields && !STAGES.includes(fields.stage)) || ["affection", "trust"].some((key) =>
    key in fields && (!Number.isInteger(fields[key]) || fields[key] < 0 || fields[key] > 100))) invalid(code);
  for (const id of [source_id, target_id].filter((value) => value !== "player")) {
    lookup(characters, id, "CHARACTER_NOT_FOUND", "未找到指定角色");
  }
  const index = relations.findIndex((entry) => entry.source_id === source_id && entry.target_id === target_id);
  const relation = { ...(relations[index] ?? model), ...fields, updated_at: wallIso() };
  if (index < 0) relations.push(relation);
  else relations[index] = relation;
  return { relation };
}

/** 启动一次轻量模拟推演，演练只读取，不推进时间、Tick、队列或事件。 */
async function runTick(dryRun, entry, prologue = false) {
  guardTick();
  tickRunning = true;
  try {
    await new Promise((resolve) => setTimeout(resolve, 120));
    const tick = world.tick_count + 1;
    const queued = entry ?? queue[0];
    const location = locations.find(({ id }) => id === (queued?.location_id ?? world.player_location_id));
    const nextTime = world.clock_mode === "paused" ? world.world_time_iso
      : wallIso(Date.parse(world.world_time_iso) + 60000 * world.tick_interval_minutes * world.speed_multiplier);
    const event = makeEvent(nextId(dryRun ? "preview" : "event"), tick, location, {
      world_time_iso: nextTime, ...(queued ? { title: queued.title, summary: queued.description } : {}),
      ...(prologue ? { category: "prologue", title: "序幕 · 陌生频段", is_milestone: true } : {}),
    });
    if (!dryRun) {
      world.world_time_iso = nextTime;
      world.tick_count = tick;
      if (prologue) world.prologue_completed = true;
      if (!entry && queue.length) queue.shift();
      events.unshift(event);
      lastActivity = Date.now();
    }
    return { tick_count: world.tick_count, dry_run: dryRun, preview_only: dryRun, event: eventView(event), trace_id: event.trace.trace_id };
  } finally { tickRunning = false; }
}

/** 保存或更改约定。先验证请求组合与角色，再替换独立列表项。 */
function saveTodo(body) {
  const code = "INVALID_TODO";
  const fields = ["character_id", "content", "due_hint", "due_time_iso", "status"];
  if (!["create", "update", "complete", "cancel"].includes(body.action)) invalid(code);
  const creating = body.action === "create";
  const editing = body.action === "update";
  shape(body, ["action", ...(creating ? fields : ["id", ...(editing ? fields : [])])], code);
  const model = {
    id: "", character_id: "", content: "", due_hint: "", due_time_iso: null,
    status: "pending", source_summary: "", created_at: wallIso(), ext: {},
  };
  const old = creating ? model : lookup(todos, required(body.id, code), "TODO_NOT_FOUND", "未找到该待办");
  const { action, ...patch } = body;
  if (editing && Object.keys(patch).length <= 1) invalid(code);
  validateLike(patch, model, code);
  const todo = { ...old, ...patch };
  if (!TODO_STATES.includes(todo.status) || (creating && todo.status !== "pending")) invalid(code);
  required(todo.content, code);
  if (creating || "character_id" in patch) {
    lookup(characters, required(todo.character_id, code), "CHARACTER_NOT_FOUND", "未找到指定角色");
  }
  if (todo.due_time_iso !== null && (!/(?:Z|[+-]\d{2}:\d{2})$/i.test(todo.due_time_iso)
    || !Number.isFinite(Date.parse(todo.due_time_iso)))) invalid(code);
  if (creating) todo.id = nextId("todo");
  if (action === "complete") todo.status = "completed";
  if (action === "cancel") todo.status = "cancelled";
  upsert(todos, todo);
  return { todo };
}

/** 角色草案使用剔除通道绑定和活跃层级的独立投影。 */
function draftCharacter({ channel_bindings, active_tier, ...candidate }) {
  return candidate;
}

/** 比较草案和正式实体的顶层 JSON 字段，保留 JSON Pointer 与人工锁标记。 */
function draftDiff(payload, baseline) {
  return Object.entries(payload).filter(([key, after]) => JSON.stringify(after) !== JSON.stringify(baseline[key]))
    .map(([key, after]) => ({
      path: "/" + key.replace(/~/g, "~0").replace(/\//g, "~1"), op: Object.hasOwn(baseline, key) ? "replace" : "add",
      before: baseline[key] ?? null, after, locked: baseline.locked_fields?.includes(key) ?? false,
    }));
}

/** 解析草案类型对应的正式列表，用于生成预览和提交。 */
function draftEntities(type) {
  return { region: regions, character: characters, story_arc: arcs }[type];
}

/** 为三类来源生成同构草案，输入只作为被展示的离线示例。 */
function compileDraft(body) {
  const code = "INVALID_COMPILER_INPUT";
  shape(body, ["draft_type", "source_type", "query_or_url_or_text", "extra_notes"], code);
  if (!DRAFT_TYPES.includes(body.draft_type) || !content_sources.some(({ source_type }) => source_type === body.source_type)
    || ("extra_notes" in body && typeof body.extra_notes !== "string")) invalid(code);
  const input = required(body.query_or_url_or_text, code);
  if (body.source_type === "wiki_url" && !assetInput(input).external) invalid("SOURCE_URL_REJECTED", "请输入有效的 HTTP 或 HTTPS 链接");
  const target = draftEntities(body.draft_type)[0];
  const baseline = body.draft_type === "character" ? draftCharacter(target) : target;
  const field = { region: "description", character: "personality", story_arc: "premise" }[body.draft_type];
  const payload = { ...baseline, [field]: (body.extra_notes?.trim() || input).slice(0, 1200) };
  const draft = {
    id: nextId("draft"), draft_type: body.draft_type, source_type: body.source_type, status: "pending", target_id: target.id,
    payload, source_summary: input.slice(0, 240), warnings: [], created_at_iso: wallIso(), updated_at_iso: wallIso(),
  };
  drafts.unshift(draft);
  return { draft, diff: draftDiff(payload, baseline) };
}

/** 审批前检查不可写字段和人工锁。正式数据与草案状态一起替换。 */
function commitDraft(body) {
  const code = "INVALID_DRAFT_PAYLOAD";
  shape(body, ["draft_id", "patched_payload"], code);
  const draft = lookup(drafts, required(body.draft_id), "DRAFT_NOT_FOUND", "未找到指定草案");
  if (draft.status !== "pending") fail(409, "DRAFT_NOT_PENDING", "该草案已处理");
  const patch = body.patched_payload === undefined ? {} : body.patched_payload;
  if (patch && typeof patch === "object" && ["channel_bindings", "active_tier"].some((key) => Object.hasOwn(patch, key))) {
    invalid("COMPILER_FIELD_FORBIDDEN", "草案不能修改通道绑定或活跃层级");
  }
  shape(patch, Object.keys(draft.payload), code);
  const { locations: nested, ...ordinary } = patch;
  validateLike(ordinary, draft.payload, code);
  if (nested !== undefined && !Array.isArray(nested)) invalid(code);
  if ("id" in patch && patch.id !== draft.target_id) invalid(code);
  const items = draftEntities(draft.draft_type);
  const original = items.find(({ id }) => id === draft.target_id);
  const locked = original?.locked_fields ?? [];
  if (locked.some((key) => Object.hasOwn(patch, key) && JSON.stringify(original[key]) !== JSON.stringify(patch[key]))) {
    fail(409, "LOCKED_FIELD_CONFLICT", "草案修改了人工锁定字段");
  }
  const candidate = { ...draft.payload, ...patch };
  for (const key of locked) candidate[key] = original[key];
  candidate.locked_fields = locked;
  if (draft.draft_type === "character") {
    candidate.channel_bindings = original?.channel_bindings ?? [];
    candidate.active_tier = original?.active_tier ?? "resident";
  }
  if (draft.draft_type === "region") {
    validateAssetReference(candidate.background_image_url, code);
    candidate.locations = original?.locations ?? [];
  }
  upsert(items, candidate);
  draft.status = "committed";
  draft.updated_at_iso = wallIso();
  return { draft_id: draft.id, committed_type: draft.draft_type, target_id: draft.target_id };
}

/** 查询共用投递日志，视觉记录额外投影场景提示和降级原因。 */
function deliveryLogs(query, imagesOnly = false) {
  shape(query, ["character_id", "status", "wall_date", "page", "page_size"]);
  const character = optText(query, "character_id");
  const status = optText(query, "status", DELIVERY_STATES);
  const date = optText(query, "wall_date");
  if (date !== undefined && (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(Date.parse(date))
    || new Date(date).toISOString().slice(0, 10) !== date)) invalid();
  const matched = delivery.filter((entry) => (!character || entry.character_id === character)
    && (!status || entry.status === status) && (!date || entry.wall_date === date) && (!imagesOnly || entry.kind === "image"))
    .sort((a, b) => Date.parse(b.sent_at_iso) - Date.parse(a.sent_at_iso) || b.id - a.id);
  if (imagesOnly) return page(matched.map((entry) => ({
    ...entry, scene_hint_preview: "中继塔外的潮雾", fallback_reason: entry.status === "sent" ? "" : "离线示例仅展示文字",
  })), query, false);
  return page(matched, query, false);
}

/** 生成可供面板直接消费的勿扰和额度 DTO。 */
function quotaView() {
  const now = wallIso();
  const hhmm = now.slice(11, 16);
  const { quiet_hours_start: start, quiet_hours_end: end } = world;
  const quiet_hours_active = start < end ? hhmm >= start && hhmm < end : start > end && (hhmm >= start || hhmm < end);
  return {
    quiet_hours_active, text_used: used("text"), text_limit: world.max_proactive_per_day,
    image_used: used("image"), image_limit: world.max_images_per_day,
    characters: characters.filter(({ active_tier, channel_bindings }) =>
      active_tier === "main" && channel_bindings.some(({ enabled }) => enabled)).map(({ id: character_id }) => {
      const rows = delivery.filter((entry) => entry.character_id === character_id && entry.kind === "text"
        && entry.status === "sent" && !entry.is_dry_run).sort((a, b) => Date.parse(b.sent_at_iso) - Date.parse(a.sent_at_iso));
      const firstAnswer = rows.findIndex(({ answered }) => answered);
      const consecutive_unreplied = firstAnswer === -1 ? rows.length : firstAnswer;
      const cooldown_remaining_minutes = rows.length ? Math.max(0, world.proactive_cooldown_minutes
        - Math.floor((Date.now() - Date.parse(rows[0].sent_at_iso)) / 60000)) : 0;
      const next = new Date(Date.now() + cooldown_remaining_minutes * 60000);
      if (quiet_hours_active) {
        const [hour, minute] = end.split(":").map(Number);
        const quietEnd = new Date(now.slice(0, 10) + "T" + end + ":00+08:00");
        if (hhmm >= end) quietEnd.setTime(quietEnd.getTime() + 86400000);
        if (quietEnd > next && hour >= 0 && minute >= 0) next.setTime(quietEnd.getTime());
      }
      return { character_id, consecutive_unreplied, unreplied_limit: world.max_unanswered_proactive,
        cooldown_remaining_minutes, next_allowed_at_iso: consecutive_unreplied >= world.max_unanswered_proactive ? null : wallIso(next.getTime()) };
    }),
  };
}


/** 输出内容包的约定顺序，角色绑定只导出空数组。 */
function exportWorld(query) {
  shape(query, []);
  const byId = (list) => [...list].sort((a, b) => a.id.localeCompare(b.id));
  return {
    schema_version: "2.0", exported_at_iso: wallIso(), player_profile: player,
    regions: byId(regions).map((region) => ({ ...regionView(region), locations: byId(regionView(region).locations) })),
    locations: byId(locations), characters: byId(characters).map((entry) => ({ ...entry, channel_bindings: [] })),
    relations: [...relations].sort((a, b) => a.source_id.localeCompare(b.source_id) || a.target_id.localeCompare(b.target_id)),
    story_arcs: byId(arcs),
  };
}

// 卡带查询和写操作全部注册在数据层。外壳只消费 manifest，无需引用业务路径或数据形状。
const moduleRoutes = {
  "POST world_packs/region/save": saveRegion,
  "POST world_packs/location/save": saveLocations,
  "POST world_packs/location/delete": deleteLocation,
  "POST world_packs/character/save": saveCharacter,
  "POST world_packs/relation/save": saveRelation,
  "GET world_packs/export": exportWorld,
  "POST director/tick": (body) => {
    shape(body, ["force_proactive", "dry_run"]);
    if (Object.values(body).some((value) => typeof value !== "boolean")) invalid();
    return runTick(body.dry_run === true || world.dry_run_mode);
  },
  "POST director/god_drop": async (body) => {
    shape(body, ["location_id", "title", "description", "trigger_now"]);
    const title = required(body.title);
    const description = required(body.description);
    if ("trigger_now" in body && typeof body.trigger_now !== "boolean") invalid();
    const location_id = "location_id" in body ? required(body.location_id) : world.player_location_id;
    lookup(locations, location_id, "LOCATION_NOT_FOUND", "未找到指定地点");
    if (body.trigger_now) guardTick();
    const entry = { id: nextId("drop"), location_id, title, description };
    if (!body.trigger_now) {
      queue.push(entry);
      lastActivity = Date.now();
      return { queued_id: entry.id, triggered: false };
    }
    return { queued_id: entry.id, triggered: true, tick_result: await runTick(world.dry_run_mode, entry) };
  },
  "POST director/prologue": async (body) => {
    shape(body, ["action"]);
    const action = "action" in body ? body.action : "trigger";
    if (!["trigger", "reset"].includes(action)) invalid();
    guardTick();
    if (action === "reset") {
      world.prologue_completed = false;
      lastActivity = Date.now();
      return { action, prologue_completed: false };
    }
    if (world.prologue_completed) fail(409, "PROLOGUE_ALREADY_COMPLETED", "序幕已经完成");
    const tick = await runTick(world.dry_run_mode, undefined, true);
    return { action, prologue_completed: world.prologue_completed, event: tick.event,
      delivery_status: tick.dry_run ? "dry_run" : "skipped" };
  },
  "GET director/events": (query) => {
    shape(query, ["page", "page_size", "region_id", "character_id", "category", "milestone_only"]);
    const region = optText(query, "region_id");
    const character = optText(query, "character_id");
    const category = optText(query, "category");
    const milestone = "milestone_only" in query ? query.milestone_only : false;
    if (![true, false, "true", "false"].includes(milestone)) invalid();
    const items = events.filter((event) => (!region || event.region_id === region)
      && (!character || event.participants.includes(character)) && (!category || event.category === category)
      && (!(milestone === true || milestone === "true") || event.is_milestone));
    return page(items.map(eventView), query);
  },
  "GET director/diaries": (query) => {
    shape(query, ["character_id", "page", "page_size"]);
    const character = lookup(characters, required(query.character_id), "CHARACTER_NOT_FOUND", "未找到指定角色");
    return page(diaries.filter((diary) => diary.character_id === character.id), query);
  },
  "GET chat_bridge/todos": (query) => {
    shape(query, ["character_id", "status"]);
    const character = optText(query, "character_id");
    const status = optText(query, "status", TODO_STATES);
    const items = todos.filter((todo) => (!character || todo.character_id === character) && (!status || todo.status === status))
      .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) || b.id.localeCompare(a.id));
    return { items, total: items.length };
  },
  "POST chat_bridge/todo/save": saveTodo,
  "POST content_compiler/compile": compileDraft,
  "GET content_compiler/drafts": (query) => {
    shape(query, ["status", "page", "page_size"]);
    const status = optText(query, "status", DRAFT_STATES);
    // 先按实际创建时间和 ID 降序排完筛选结果，再切页，确保同刻草案的顺序稳定。
    const items = drafts.filter((draft) => !status || draft.status === status)
      .sort((a, b) => Date.parse(b.created_at_iso) - Date.parse(a.created_at_iso) || b.id.localeCompare(a.id));
    return page(items, query);
  },
  "POST content_compiler/commit": commitDraft,
  "POST content_compiler/discard": (body) => {
    shape(body, ["draft_id"]);
    const draft = lookup(drafts, required(body.draft_id), "DRAFT_NOT_FOUND", "未找到指定草案");
    if (draft.status === "committed") fail(409, "DRAFT_NOT_PENDING", "已审批草案不能丢弃");
    draft.status = "discarded";
    draft.updated_at_iso = wallIso();
    return { discarded_id: draft.id };
  },
  "GET proactive/logs": (query) => deliveryLogs(query),
  "GET proactive/quota": (query) => { shape(query, []); return quotaView(); },
  "GET visual_nai/logs": (query) => deliveryLogs(query, true),
};

/** 统一模拟真实 Bridge 的错误边界，保留主干/卡带访问门禁和非 2xx 拒绝。 */
async function mockRequest(method, endpoint, input) {
  try {
    const path = typeof endpoint === "string" && endpoint.startsWith("console/") ? endpoint.slice(8) : "";
    const cartridge = path && path.startsWith("mod/");
    const route = cartridge ? path.slice(4) : path;
    const table = cartridge ? moduleRoutes : coreRoutes;
    const key = method + " " + route;
    if (!Object.hasOwn(table, key)) fail(404, "ROUTE_NOT_FOUND", "未找到指定接口");
    if (cartridge) {
      const namespace = route.split("/")[0];
      const mod = modules.find((entry) => entry.route_namespace === namespace);
      if (!world.enabled_modules[mod.id]) fail(409, "MODULE_DISABLED", "该卡带已停用，请先在设置中心启用");
    }
    if (path.startsWith("debug/") || (key === "POST director/tick" && (input?.dry_run === true || input?.force_proactive === true))
      || (key === "POST director/prologue" && input?.action === "reset")) requireDebug();
    if (!input || typeof input !== "object" || Array.isArray(input)) invalid();
    if (method === "GET" && (route === "bootstrap" || route === "manifest")) {
      // 给静态预览留下可观察的首屏骨架，同时保持真实 Bridge 的异步语义。
      await new Promise((resolve) => setTimeout(resolve, 160));
    }
    return success(await table[key](input));
  } catch (error) {
    if (error?.response?.data?.status === "error") throw error;
    fail(500, "INTERNAL_ERROR", "服务内部异常，请查看调试日志");
  }
}

const mockBridge = {
  apiGet(endpoint, params = {}) { return mockRequest("GET", endpoint, params); },
  apiPost(endpoint, body) { return mockRequest("POST", endpoint, body); },
};

let stopPreview;
/**
 * 离线追加的演示面板，走和任意外部卡带相同的 mount/unmount 契约。
 * @param {HTMLElement} container 本次挂载独有的容器
 * @param {object} context 壳提供的状态、API 和通用组件
 */
export function mount(container, { store }) {
  const panel = document.createElement("section");
  panel.className = "panel-card preview-summary";
  panel.dataset.previewMounted = "true";
  const title = document.createElement("h2");
  title.textContent = "信标检查";
  const value = document.createElement("p");
  panel.append(title, value);
  container.append(panel);

  const update = (state) => {
    value.textContent = (state.currentRegion?.name ?? "等待大区") + " · Tick " + (state.world_state?.tick_count ?? "—");
  };
  update(store.getState());
  stopPreview = store.subscribe(update);
}

/** 释放演示面板订阅。壳负责移除本次挂载的容器。 */
export function unmount() {
  stopPreview?.();
  stopPreview = undefined;
}
