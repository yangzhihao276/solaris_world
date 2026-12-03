/**
 * 零构建控制台外壳。只认识能力清单、公开状态与标准面板生命周期，
 * 通过安全的文本节点更新顶栏、导航、全局确认框和 Toast。
 */
import * as api from "./api.js";
import * as store from "./store.js";

const elements = Object.fromEntries([
  "panel-nav", "panel-root", "world-clock", "world-tick", "signal", "signal-label", "waveform",
  "debug-badge", "region-select", "theme-switch", "advance-world", "mock-tools", "mock-mode", "mock-register",
  "toast-stack", "confirm-dialog", "confirm-title", "confirm-message", "confirm-accept",
].map((id) => [id, document.getElementById(id)]));

const locks = new Map();
const toastItems = [];
let dialogQueue = Promise.resolve();
let requestedPanel;
let activePanel;
let panelQueue = Promise.resolve();
let placeholder = null;
let previewRecords = null;
let navRecords = new Map();
let auraPalette;
let auraIndex = 0;
const auraLayers = [...document.querySelectorAll(".sky-aura")];
const nav = elements["panel-nav"];
const outlet = elements["panel-root"];
const themeLabels = { auto: "跟随主题", light: "浅色主题", dark: "深色主题" };
const mockOn = api.isMockMode();

/**
 * 仅用于 HTML 文本与带引号的属性文本。URL、模块路径和 CSS 颜色另按用途校验。
 * @param {unknown} value 待展示值
 * @returns {string}
 */
export function escapeHtml(value) {
  const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value ?? "").replace(/[&<>"']/g, (character) => entities[character]);
}

/**
 * 安全写入纯文本，不把字符串交给 HTML 解析器。
 * @param {Node} node
 * @param {unknown} value
 * @returns {Node}
 */
export function setText(node, value) {
  node.textContent = String(value ?? "");
  return node;
}

/** 创建固定标签的 DOM 节点，内容统一通过 textContent 设置。 */
function element(tag, className = "", copy = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  return setText(node, copy);
}

/**
 * 在同一个操作键上共用尚未完成的 Promise，可选锁定按钮并在结束时恢复。
 * @param {unknown} key 同操作使用同一键；可直接传按钮
 * @param {() => unknown|Promise<unknown>} action
 * @param {HTMLButtonElement|null} [button=null] 可选关联按钮
 * @returns {Promise<unknown>}
 */
export function withLock(key, action, button = null) {
  if (locks.has(key)) return locks.get(key);
  const control = button ?? (key instanceof HTMLButtonElement ? key : null);
  const wasDisabled = control?.disabled;
  if (control) {
    control.disabled = true;
    control.setAttribute("aria-busy", "true");
  }
  const task = Promise.resolve().then(action).finally(() => {
    locks.delete(key);
    if (control) {
      control.disabled = wasDisabled;
      control.removeAttribute("aria-busy");
    }
  });
  locks.set(key, task);
  return task;
}

/** 追加底部提示，最长内容可换行。返回函数供调用方提前关闭。 */
function showToast(message, { tone = "info", duration = 4200 } = {}) {
  const stack = elements["toast-stack"];
  const node = element("div", "panel-card toast");
  node.dataset.tone = ["info", "success", "warning", "error"].includes(tone) ? tone : "info";
  const closeButton = element("button", "control", "关闭");
  closeButton.type = "button";
  closeButton.setAttribute("aria-label", "关闭提示");
  const item = { close() {
    clearTimeout(timer);
    node.remove();
    const index = toastItems.indexOf(item);
    if (index >= 0) toastItems.splice(index, 1);
  } };
  const timer = Number.isFinite(duration) && duration > 0 ? setTimeout(item.close, duration) : undefined;
  closeButton.addEventListener("click", item.close);
  node.append(element("p", "", message), closeButton);
  toastItems.push(item);
  if (toastItems.length > 4) toastItems[0].close();
  stack.append(node);
  return item.close;
}

/** 通用中文提示：show 可选 {tone, duration}，快捷方法支持 {duration}。 */
export const toast = Object.freeze({
  show: showToast,
  success: (message, options) => showToast(message, { ...options, tone: "success" }),
  error: (message, options) => showToast(message, { ...options, tone: "error" }),
  info: (message, options) => showToast(message, { ...options, tone: "info" }),
  warning: (message, options) => showToast(message, { ...options, tone: "warning" }),
});

/**
 * 使用共享 dialog 串行展示确认请求，Esc 和取消都返回 false。
 * @param {string} message
 * @param {{title?: string, confirmLabel?: string}} [options]
 * @returns {Promise<boolean>}
 */
export function confirmAction(message, { title = "请确认操作", confirmLabel = "确认" } = {}) {
  const result = dialogQueue.then(() => new Promise((resolve) => {
    const dialog = elements["confirm-dialog"];
    setText(elements["confirm-title"], title);
    setText(elements["confirm-message"], message);
    setText(elements["confirm-accept"], confirmLabel);
    dialog.returnValue = "";
    dialog.showModal();
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "accept"), { once: true });
  }));
  dialogQueue = result.catch(() => false);
  return result;
}

/** 面板共享工具；mount 上下文额外附有独占图片作用域及取消信号。 */
export const utils = Object.freeze({ escapeHtml, setText, withLock, confirmAction });

/**
 * 限制 module_js 为视图自身 js 目录内的纯相对 .js 路径。
 * URL 从 import.meta.url 解析，保留插件视图的路径令牌。
 * @param {unknown} value UIPanelSpec.module_js
 * @returns {URL|null}
 */
export function resolvePanelModule(value) {
  if (typeof value !== "string") return null;
  const path = value.replace(/^\.\//, "").replace(/^js\//, "");
  if (!/^(?:[a-z0-9_-]+\/)*[a-z0-9_-]+\.js$/i.test(path)) return null;
  return new URL(path, import.meta.url);
}

/** 逐组更新导航结构，普通轮询只更新选中和角标，保留当前键盘焦点。 */
function renderNav(state, previous) {
  if (!previous || previous.manifest !== state.manifest) {
    navRecords = new Map();
    const buttons = [...(state.manifest?.panels ?? [])].sort((a, b) => a.order - b.order).map((spec) => {
      const button = element("button", "control nav-button");
      button.type = "button";
      button.dataset.panelId = spec.id;
      // 大区和卡带可给出内置图标名或单字形。未知名称使用信标轮廓。
      const namedIcons = { compass: "◇", book: "◷", users: "♧", file: "▤", settings: "⚙", code: "▤" };
      const glyph = typeof spec.icon === "string" && Array.from(spec.icon).length === 1 ? spec.icon : "◇";
      const icon = element("span", "nav-icon", Object.hasOwn(namedIcons, spec.icon) ? namedIcons[spec.icon] : glyph);
      icon.setAttribute("aria-hidden", "true");
      const badge = element("span", "badge nav-badge");
      badge.hidden = true;
      button.append(icon, element("span", "nav-label", spec.title), badge);
      button.addEventListener("click", () => store.setActivePanel(spec.id));
      navRecords.set(spec.id, { button, badge, spec });
      return button;
    });
    const focused = document.activeElement?.dataset?.panelId;
    nav.replaceChildren(...buttons);
    if (focused && navRecords.has(focused)) navRecords.get(focused).button.focus();
  }

  for (const [id, { button, badge, spec }] of navRecords) {
    if (id === state.activePanelId) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
    const count = Object.hasOwn(state.badges, spec.badge_key) ? state.badges[spec.badge_key] : 0;
    const error = spec.badge_key === "recent_errors";
    badge.hidden = !Number.isInteger(count) || count <= 0;
    badge.classList.toggle("is-error", error && !state.debugEnabled);
    badge.title = error && !badge.hidden ? "发现 " + count + " 条运行报错，开启调试模式可查看与导出" : "";
    if (badge.title) badge.setAttribute("aria-label", badge.title);
    else badge.removeAttribute("aria-label");
    setText(badge, error && !state.debugEnabled ? "" : count);
  }
}

/** 用合法颜色值绘制两层光晕，通过 opacity 做 420ms 交叉淡入。 */
function renderAura(region) {
  const root = document.documentElement;
  const color = (value, fallback) => typeof value === "string" && CSS.supports("color", value)
    && !/[();]/.test(value.replace(/^(?:rgba?|hsla?)\([\d.,%+\s-]+\)$/i, "")) && !/^(?:var|inherit|initial|revert|unset|currentcolor)/i.test(value)
    ? value : fallback;
  const accent = color(region?.theme_accent, "#d4af37");
  const secondary = color(region?.theme_secondary, "#2fb8a6");
  if (auraPalette?.[0] === accent && auraPalette?.[1] === secondary) return;
  const first = !auraPalette;
  auraPalette = [accent, secondary];
  const old = auraLayers[auraIndex];
  const next = first ? old : auraLayers[1 - auraIndex];
  // 先固定旧层的两个值，随后更新根令牌。新旧层因此各自保持静态颜色。
  next.style.setProperty("--aura-accent", accent);
  next.style.setProperty("--aura-secondary", secondary);
  root.style.setProperty("--region-accent", accent);
  root.style.setProperty("--region-secondary", secondary);
  if (!first) {
    old.classList.remove("is-visible");
    auraIndex = 1 - auraIndex;
  }
  next.classList.add("is-visible");
}

/** 声波轮廓只在主题或信号状态变化时重画，持续动画只合成变换和透明度。 */
function drawWaveform(anomaly) {
  const canvas = elements.waveform;
  const context = canvas.getContext("2d");
  if (!context) return;
  context.clearRect(0, 0, canvas.width, canvas.height);
  context.strokeStyle = getComputedStyle(elements.signal).color;
  context.lineWidth = 1.15;
  context.beginPath();
  const amplitudes = anomaly ? [0, 1, -6, 9, -10, 7, -4, 2, 0] : [0, 1, -3, 5, -6, 5, -3, 1, 0];
  amplitudes.forEach((value, index) => {
    const x = 1 + index * (canvas.width - 2) / (amplitudes.length - 1);
    const y = canvas.height / 2 + value;
    if (index === 0) context.moveTo(x, y);
    else context.lineTo(x, y);
  });
  context.stroke();
}

/** 显示 API 字符串中的世界时区，避免读成浏览器现实本地时间。 */
function worldClock(iso) {
  if (typeof iso !== "string") return "—";
  const stamp = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(iso);
  return stamp ? stamp[1] + " " + stamp[2] : iso;
}

/** 根据状态和正在执行的操作更新推进按钮。 */
function renderAdvance(state) {
  const button = elements["advance-world"];
  const available = state.manifest?.modules?.some((entry) => entry.route_namespace === "director" && entry.enabled);
  const busy = locks.has(button) || state.status?.tick_running;
  button.disabled = state.phase !== "ready" || !available || Boolean(busy);
  button.title = busy ? "世界正在推演" : available ? "" : "世界导演卡带尚未启用";
  if (state.debugEnabled && state.world_state?.dry_run_mode) button.title = "当前为全局演练模式，仅返回预览";
}

/** 同步外壳投影。大区切换只影响查看和氛围，移动操作由地图面板发起。 */
function renderHeader(state, previous) {
  document.documentElement.dataset.theme = state.theme;
  const clock = elements["world-clock"];
  setText(clock, worldClock(state.world_state?.world_time_iso));
  clock.dateTime = state.world_state?.world_time_iso ?? "";
  setText(elements["world-tick"], state.world_state ? String(state.world_state.tick_count).padStart(3, "0") : "—");
  elements["debug-badge"].hidden = !state.debugEnabled;
  setText(elements["theme-switch"], themeLabels[state.themeMode]);
  elements["theme-switch"].title = "当前为" + themeLabels[state.themeMode] + "，点击切换外观";
  const select = elements["region-select"];
  if (previous?.regions !== state.regions) {
    const options = state.regions.length ? state.regions : [{ id: "", name: "暂无可用大区" }];
    select.replaceChildren(...options.map(({ id, name }) => new Option(name, id)));
  }
  select.disabled = !state.regions.length;
  select.value = state.regionId ?? "";
  renderAura(state.currentRegion);
  const anomaly = state.locations.some((node) => node.region_id === state.regionId && node.tacet_anomaly);
  const signalText = state.phase !== "ready" ? "等待同步" : anomaly ? "无音区异常" : "共鸣平稳";
  setText(elements["signal-label"], signalText);
  elements.signal.setAttribute("aria-label", signalText);
  if (elements.signal.dataset.anomaly !== String(anomaly) || state.theme !== previous?.theme) {
    elements.signal.dataset.anomaly = String(anomaly);
    drawWaveform(anomaly);
  }
  renderAdvance(state);
}

/** 显示当前大区概况和离线示例，替代尚未落盘的面板入口。 */
function renderPlaceholder(state) {
  if (!placeholder) return;
  const { region, copy, list, summary } = placeholder;
  setText(region, state.currentRegion?.name ?? "世界控制台");
  setText(copy, state.currentRegion?.description ?? "");
  copy.hidden = !copy.textContent;
  if (!mockOn) return;
  const overview = [
    state.active_arcs[0]?.title && "暗线 · " + state.active_arcs[0].title,
    state.pending_todos[0]?.content && "约定 · " + state.pending_todos[0].content,
    previewRecords?.text && "主动联系 · " + previewRecords.text,
    previewRecords?.image && "生图记录 · " + previewRecords.image,
  ].filter(Boolean);
  list.replaceChildren(...overview.map((entry) => element("li", "", entry)));
  summary.hidden = !overview.length;
}

/** 构造加载失败、缺面板或空清单时的可继续使用的占位视图。 */
function showPlaceholder(state, title, description, { retry = null, loading = false } = {}) {
  const card = element("section", "panel-card shell-placeholder");
  if (loading) {
    card.classList.add("shell-skeleton");
    card.setAttribute("role", "status");
  }
  const region = element("p", "muted");
  const copy = element("p", "muted");
  const intro = element("div", "placeholder-copy");
  intro.append(region, element("h1", "", title), element("p", "", description), copy);
  if (loading) intro.append(element("div", "skeleton-line"), element("div", "skeleton-line"));
  if (retry) {
    const button = element("button", "control", "重新连接");
    button.type = "button";
    button.addEventListener("click", retry);
    intro.append(button);
  }
  const summary = element("section", "panel-card preview-summary");
  const list = element("ul");
  summary.hidden = true;
  summary.append(element("h2", "", "离线世界概况"), list);
  card.append(intro, summary);
  outlet.replaceChildren(card);
  outlet.setAttribute("aria-busy", String(loading));
  placeholder = { region, copy, list, summary };
  renderPlaceholder(state);
}

/** 中止本次操作并撤销槽位引用，再调用模块释放订阅、轮询和事件绑定。 */
async function teardown(instance) {
  if (!instance) return;
  instance.abort.abort();
  instance.assets.dispose();
  try { await instance.module.unmount(); } catch { toast.warning("面板清理未完成，已关闭该面板"); }
  instance.root.remove();
}

/** 按序卸载和挂载。过期的 import 不执行 mount，过期的 mount 会完成卸载。 */
async function applyPanel(request) {
  if (request !== requestedPanel) return;
  const old = activePanel;
  activePanel = undefined;
  await teardown(old);
  if (request !== requestedPanel) return;
  const { spec } = request;
  const state = store.getState();
  if (!spec) {
    showPlaceholder(state, "控制台已连接", "当前能力清单中没有已登记的面板。");
    return;
  }
  showPlaceholder(state, spec.title, "正在加载面板", { loading: true });
  const url = resolvePanelModule(spec.module_js);
  if (!url) {
    showPlaceholder(state, spec.title, "面板路径无效，请检查能力清单。");
    return;
  }
  let module;
  try {
    module = await import(url.href);
  } catch {
    if (request === requestedPanel) showPlaceholder(store.getState(), spec.title, "该面板尚未安装或暂时无法加载。");
    return;
  }
  if (request !== requestedPanel) return;
  if (typeof module.mount !== "function" || typeof module.unmount !== "function") {
    showPlaceholder(store.getState(), spec.title, "面板入口未提供挂载和卸载方法。");
    return;
  }

  placeholder = null;
  const root = element("div", "panel-instance");
  const assets = api.createAssetScope();
  const abort = new AbortController();
  const instance = { module, root, assets, abort };
  activePanel = instance;
  outlet.replaceChildren(root);
  try {
    await module.mount(root, {
      api, store, toast, utils: Object.freeze({ ...utils, assets, signal: abort.signal }),
    });
    if (request === requestedPanel) outlet.setAttribute("aria-busy", "false");
  } catch {
    if (request === requestedPanel) {
      activePanel = undefined;
      await teardown(instance);
      if (request === requestedPanel) showPlaceholder(store.getState(), spec.title, "面板启动失败，可切换到其他已登记的面板。");
    }
  }
}

/** 清单或选择改变时订立新的挂载任务，普通状态刷新不会重挂面板。 */
function queuePanel(spec) {
  const signature = JSON.stringify([spec?.id, spec?.module_js]);
  if (requestedPanel?.signature === signature) return;
  const request = { signature, spec };
  requestedPanel = request;
  activePanel?.abort.abort();
  activePanel?.assets.dispose();
  panelQueue = panelQueue.then(() => applyPanel(request)).catch(() => {
    if (request === requestedPanel) showPlaceholder(store.getState(), spec?.title ?? "世界控制台", "暂时无法显示面板。");
  });
}

/** 订阅单个状态源，壳和面板可以独立决定需要重绘的节点。 */
function render(state, previous) {
  renderHeader(state, previous);
  renderNav(state, previous);
  if (state.phase === "ready") {
    queuePanel(state.activePanel);
    renderPlaceholder(state);
  } else if (state.phase === "error") {
    showPlaceholder(state, "连接未完成", state.error?.message ?? "请检查连接后重试", { retry: start });
  } else if (previous?.phase === "error") {
    showPlaceholder(state, "正在同步世界信号", "正在读取世界数据", { loading: true });
  }
}

/** 读取同源宿主的显式主题。跨域 iframe 仍可使用浏览器的色彩偏好。 */
function watchHostTheme() {
  const root = document.documentElement;
  let hostRoot;
  let injectedTheme = root.dataset.theme ?? null;
  try { if (parent !== window) hostRoot = parent.document.documentElement; } catch { /* 跨域时不访问宿主 DOM。 */ }
  const sync = () => {
    const theme = hostRoot?.dataset.theme ?? (hostRoot?.classList.contains("dark") ? "dark"
      : hostRoot?.classList.contains("light") ? "light" : injectedTheme);
    store.setHostTheme(theme);
  };
  sync();
  const observer = new MutationObserver(() => {
    const outsideTheme = root.dataset.theme;
    if (outsideTheme !== store.getState().theme) injectedTheme = outsideTheme;
    sync();
  });
  observer.observe(root, { attributes: true, attributeFilter: ["data-theme"] });
  if (hostRoot) observer.observe(hostRoot, { attributes: true, attributeFilter: ["data-theme", "class"] });
  return observer;
}

/** 只在 Mock 下补充概况数据。示例记录通过卡带 GET 路由读取。 */
async function readPreviewRecords() {
  const [text, image] = await Promise.all([
    api.apiGet("console/mod/proactive/logs"),
    api.apiGet("console/mod/visual_nai/logs", { page_size: 1 }),
  ]);
  previewRecords = { text: text.items.find(({ kind }) => kind === "text")?.summary, image: image.items[0]?.reason };
  renderPlaceholder(store.getState());
}

/** 后台轮询失败保留最近一次状态，主动操作通过 Toast 显式提示。 */
function poll() {
  if (!document.hidden && store.getState().phase === "ready") store.refreshStatus().catch(() => {});
}

/** 连接后同步状态，离线数据查询失败不影响导航和主题。 */
async function start() {
  try {
    await store.bootstrap();
    poll();
    if (mockOn) readPreviewRecords().catch(() => {});
  } catch { /* 状态容器已发布首屏错误，界面提供重试入口。 */ }
}

const themeObserver = watchHostTheme();
store.subscribe(render);
render(store.getState());
elements["region-select"].addEventListener("change", (event) => store.switchRegion(event.target.value));
elements["theme-switch"].addEventListener("click", () => {
  const themes = Object.keys(themeLabels);
  store.setThemeMode(themes[(themes.indexOf(store.getState().themeMode) + 1) % themes.length]);
});
elements["mock-tools"].hidden = !mockOn;
if (mockOn) {
  elements["mock-mode"].value = api.getMockMode();
  elements["mock-mode"].addEventListener("change", (event) => {
    api.setMockMode(event.target.value);
    store.setDebugState(api.getMockMode() === "debug");
    store.refreshStatus().catch((error) => toast.error(error.message));
  });
  const button = elements["mock-register"];
  button.addEventListener("click", () => withLock(button, async () => {
    const spec = api.registerMockPanel();
    await store.refreshManifest();
    store.setActivePanel(spec.id);
    toast.success("已追加离线预览面板");
  }).catch((error) => toast.error(error.message)));
}
const advance = elements["advance-world"];
advance.addEventListener("click", () => withLock(advance, async () => {
  const result = await api.apiPost("console/mod/director/tick", {});
  if (result.preview_only) {
    toast.info("演练预览已生成，世界未推进");
    return;
  }
  // 已提交的 Tick 立即显示。状态刷新失败时避免把已完成推演呈现为失败。
  const state = store.getState();
  if (state.world_state) store.applyWorldState({
    ...state.world_state, tick_count: result.tick_count,
    world_time_iso: result.event?.world_time_iso ?? state.world_state.world_time_iso,
  });
  toast.success("世界已推进至 Tick " + result.tick_count);
  poll();
}).catch((error) => toast.error(error.message)).finally(() => renderAdvance(store.getState())));

const pollTimer = setInterval(poll, 15000);
document.addEventListener("visibilitychange", poll);
window.addEventListener("pagehide", (event) => {
  if (event.persisted) return;
  clearInterval(pollTimer);
  themeObserver.disconnect();
  document.removeEventListener("visibilitychange", poll);
  requestedPanel = undefined;
  activePanel?.abort.abort();
  activePanel?.assets.dispose();
  const instance = activePanel;
  activePanel = undefined;
  void teardown(instance);
});

void start();
