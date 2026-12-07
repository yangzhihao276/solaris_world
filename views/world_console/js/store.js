/**
 * 世界控制台的单向状态容器。面板读取不可变快照，通过动作一次发布关联字段，
 * 不在自己的生命周期内直接改变其他面板或外壳节点。
 */
import { apiGet, isMockMode } from "./api.js";

const media = matchMedia("(prefers-color-scheme: dark)");
const listeners = new Set();
let revision = 0;
let bootRequest;
let statusRequest;
let manifestRequest;
let hostTheme = null;

/** 读取本地偏好。隐私模式或 iframe 存储受限时依然可以使用控制台。 */
function themePreference() {
  try {
    const saved = localStorage.getItem("solaris-world:theme");
    if (["auto", "dark", "light"].includes(saved)) return saved;
  } catch { /* 退回宿主或系统主题。 */ }
  return "auto";
}

/** 对发布快照递归冻结，面板能长期持有同一快照并避免误写共享 DTO。 */
function freeze(value) {
  if (value && typeof value === "object" && !Object.isFrozen(value)) {
    Object.freeze(value);
    Object.values(value).forEach(freeze);
  }
  return value;
}

/** 根据当前正式位置、大区选择和清单派生便于面板消费的稳定状态。 */
function derive(next) {
  const regions = next.regions ?? [];
  const locations = next.locations ?? [];
  const currentLocation = locations.find(({ id }) => id === next.world_state?.player_location_id) ?? null;
  const currentRegion = regions.find(({ id }) => id === next.regionId)
    ?? regions.find(({ id }) => id === currentLocation?.region_id) ?? regions[0] ?? null;
  const panels = next.manifest?.panels ?? [];
  const activePanel = panels.find(({ id }) => id === next.activePanelId)
    ?? [...panels].sort((a, b) => a.order - b.order)[0] ?? null;
  return freeze({
    ...next, currentLocation, currentRegion, activePanel, regionId: currentRegion?.id ?? null,
    activePanelId: activePanel?.id ?? null, debugEnabled: next.world_state?.debug_mode ?? false,
    theme: next.themeMode === "auto" ? hostTheme ?? (media.matches ? "dark" : "light") : next.themeMode,
  });
}

let state = derive({
  phase: "idle", error: null, isMock: isMockMode(), manifest: null, status: null, world_state: null,
  player_profile: null, regions: [], locations: [], characters: [], relations: [], active_arcs: [], pending_todos: [],
  available_providers: [], available_sessions: [], badges: {}, llm_usage_today: null,
  regionId: null, activePanelId: null, themeMode: themePreference(),
});

/** @returns {Readonly<object>} 当前冻结的状态快照。 */
export function getState() {
  return state;
}

/**
 * 订阅每次提交。第一次读取用 getState()，卸载时调用返回的取消函数。
 * @param {(state: Readonly<object>, previous: Readonly<object>) => void} listener
 * @returns {() => void}
 */
export function subscribe(listener) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/**
 * 发布浅补丁并重建派生值。传入字典时请提供该字段的完整值，
 * 更新 world_state 时用 applyWorldState 保持运行态一致。
 * @param {object|((state: Readonly<object>) => object)} patch
 * @returns {Readonly<object>}
 */
export function setState(patch) {
  const previous = state;
  const change = typeof patch === "function" ? patch(previous) : patch;
  if (!change || Object.keys(change).every((key) => Object.is(previous[key], change[key]))) return state;
  if (["world_state", "status", "badges", "llm_usage_today"].some((key) => Object.hasOwn(change, key))) revision += 1;
  const next = derive({ ...previous, ...change });
  state = next;
  for (const listener of [...listeners]) {
    if (!listeners.has(listener)) continue;
    try { listener(next, previous); } catch { /* 单个卡带订阅失败不能阻断其他消费者。 */ }
    if (state !== next) break; // 订阅触发新提交时，新一轮已交付最新快照。
  }
  return state;
}

/**
 * 并行读取 manifest 和 bootstrap 后原子发布。支持失败重试与写入后的重新聚合。
 * @returns {Promise<Readonly<object>>}
 */
export function bootstrap() {
  if (bootRequest) return bootRequest;
  const initial = state.phase !== "ready";
  if (initial) setState({ phase: "loading", error: null });
  const start = revision;
  bootRequest = Promise.all([apiGet("console/manifest"), apiGet("console/bootstrap")])
    .then(([manifest, data]) => {
      if (!Array.isArray(manifest?.panels) || !data?.world_state) throw new Error("控制台收到无效的首屏数据");
      if (!initial && start !== revision) return state;
      return setState({ ...data, manifest, status: null, mapPresence: null, phase: "ready", error: null });
    })
    .catch((error) => {
      if (initial) setState({ phase: "error", error });
      throw error;
    }).finally(() => { bootRequest = undefined; });
  return bootRequest;
}

/**
 * 只同步声明式导航及设置能力。Mock 追加或卡带启停后可单独调用。
 * @returns {Promise<object>} Manifest DTO
 */
export function refreshManifest() {
  if (manifestRequest) return manifestRequest;
  manifestRequest = apiGet("console/manifest").then((manifest) => {
    if (!Array.isArray(manifest?.panels)) throw new Error("控制台收到无效的能力清单");
    setState({ manifest });
    return manifest;
  }).finally(() => { manifestRequest = undefined; });
  return manifestRequest;
}

/**
 * 刷新轻量状态。丢弃早于最新本地数据提交的响应，以免旧轮询回写调试开关。
 * @returns {Promise<object>} Status DTO
 */
export function refreshStatus() {
  if (statusRequest?.revision === revision) return statusRequest.promise;
  const entry = { revision };
  statusRequest = entry;
  entry.promise = apiGet("console/status").then((status) => {
    if (statusRequest === entry && entry.revision === revision) {
      const fields = {
        status, llm_usage_today: status.llm_usage_today,
        ...(status.map_status ? { map_status: status.map_status, supported_versions: status.supported_versions } : {}),
        badges: { ...state.badges, recent_errors: status.recent_error_count },
      };
      if (state.world_state) {
        const { tick_count, world_time_iso, debug_mode, global_weather } = status;
        fields.world_state = {
          ...state.world_state, tick_count, world_time_iso, debug_mode, global_weather,
          dry_run_mode: debug_mode && state.world_state.dry_run_mode,
        };
      }
      setState(fields);
    }
    return status;
  }).finally(() => {
    if (statusRequest === entry) statusRequest = undefined;
  });
  return entry.promise;
}

/**
 * 应用写接口返回的 WorldState，同时同步轻量状态中的交叠字段。
 * @param {object} world_state 完整 WorldState
 * @param {object} [patch={}] 同一写响应需一起发布的其他字段
 * @returns {Readonly<object>}
 */
export function applyWorldState(world_state, patch = {}) {
  const status = state.status ? {
    ...state.status, tick_count: world_state.tick_count, world_time_iso: world_state.world_time_iso,
    global_weather: world_state.global_weather, debug_mode: world_state.debug_mode,
  } : null;
  return setState({ ...patch, world_state, status });
}

/**
 * 切换正在查看的大区。玩家位置移动是独立的 API 操作。
 * @param {string} id RegionPack.id
 * @returns {boolean} 是否存在该大区
 */
export function switchRegion(id) {
  if (!state.regions.some((region) => region.id === id)) return false;
  setState({ regionId: id });
  return true;
}

/**
 * 选择清单中已登记的面板。
 * @param {string} id UIPanelSpec.id
 * @returns {boolean} 是否存在该面板
 */
export function setActivePanel(id) {
  if (!state.manifest?.panels.some((panel) => panel.id === id)) return false;
  setState({ activePanelId: id });
  return true;
}

/**
 * 切换本地外观偏好；auto 跟随 AstrBot，独立预览时跟随系统。
 * @param {"auto"|"dark"|"light"} themeMode
 * @returns {boolean} 是否为有效模式
 */
export function setThemeMode(themeMode) {
  if (!["auto", "dark", "light"].includes(themeMode)) return false;
  try { localStorage.setItem("solaris-world:theme", themeMode); } catch { /* 本次仍可切换。 */ }
  setState({ themeMode });
  return true;
}

/**
 * 提交宿主的显式主题或清空来恢复系统跟随。
 * @param {"dark"|"light"|null} theme
 */
export function setHostTheme(theme) {
  const value = ["dark", "light"].includes(theme) ? theme : null;
  if (value === hostTheme) return;
  hostTheme = value;
  if (state.themeMode === "auto") setState({ theme: hostTheme ?? (media.matches ? "dark" : "light") });
}

/**
 * 同步已成功保存的调试开关，立即清除本地演练标志。
 * 已知完整写回数据时可统一调用 applyWorldState。此方法不发送另一次请求。
 * @param {boolean} enabled
 * @returns {Readonly<object>}
 */
export function setDebugState(enabled) {
  if (!state.world_state || typeof enabled !== "boolean") return state;
  return applyWorldState({
    ...state.world_state, debug_mode: enabled, dry_run_mode: enabled && state.world_state.dry_run_mode,
  });
}

media.addEventListener("change", () => {
  if (state.themeMode === "auto" && !hostTheme) setState({ theme: media.matches ? "dark" : "light" });
});
