/**
 * M6.2 地图。拓扑坐标来自地点 DTO，素材仅用于氛围层。
 * 本模块的 DOM、样式、事件与素材引用全部随面板生命周期释放。
 */
const PACKS = "console/mod/world_packs/";
const DIRECTOR = "console/mod/director/";
const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const IMAGE_TYPES = new Map([["png", "image/png"], ["jpg", "image/jpeg"], ["jpeg", "image/jpeg"], ["webp", "image/webp"]]);
const WEATHER = new Map([["clear", "晴"], ["cloudy", "多云"], ["rain", "雨"], ["retroact_rain", "溯洄雨"], ["tacet_storm", "无音风暴"]]);
const NODE_TYPES = new Map([["hub", "主城枢纽"], ["landmark", "地标"], ["wild", "野外"], ["beacon", "跨区信标"], ["safehouse", "据点"], ["tacet_field", "无音区"]]);
const undoByStore = new WeakMap();
const topologyLock = Symbol("map topology");
const regionLock = Symbol("map background");
const moveLock = Symbol("map player move");
const dropLock = Symbol("map god drop");
let active;

const styles = String.raw`
.panel-map { position: relative; display: grid; gap: var(--space-2); }
.panel-map .map-card { background: var(--surface-solid); backdrop-filter: none; }
.panel-map .map-header { display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-3); justify-content: space-between; align-items: center; padding: var(--space-2) var(--space-3); }
.panel-map .map-heading { font-size: clamp(24px, 3vw, 36px); font-weight: 500; line-height: 1.25; }
.panel-map .map-tools, .panel-map .map-actions, .panel-map .map-legend { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1); }
.panel-map .map-tools .control, .panel-map .map-actions .control { padding-inline: var(--space-1); }
.panel-map .map-tools .primary-button, .panel-map .map-actions .primary-button { padding-inline: var(--space-2); }
.panel-map .map-workspace { display: grid; gap: var(--space-1); }
.panel-map .map-workspace.has-drawer { grid-template-columns: minmax(0, 7fr) minmax(250px, 3fr); }
.panel-map .map-stage { position: relative; isolation: isolate; overflow: hidden; height: clamp(390px, 60dvh, 700px); background: linear-gradient(156deg, var(--bg), var(--sky-middle) 55%, color-mix(in srgb, var(--sky-horizon) 88%, var(--region-secondary))); backdrop-filter: none; touch-action: none; cursor: grab; }
.panel-map .map-stage.is-grabbing { cursor: grabbing; }
.panel-map .map-stage.is-drop-target { outline: 2px dashed var(--focus); outline-offset: -4px; }
.panel-map .map-scenery, .panel-map .map-terrain, .panel-map .map-mist { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.panel-map .map-scenery { object-fit: cover; opacity: 0; transition: opacity var(--duration-region) var(--ease-out-expo); }
.panel-map .map-scenery.is-visible { opacity: .54; }
.panel-map .map-mist { background: radial-gradient(ellipse at 48% 45%, transparent 18%, var(--bg) 135%), linear-gradient(0deg, color-mix(in srgb, var(--sky-horizon) 55%, transparent), transparent 70%); }
.panel-map .map-terrain { color: var(--topology); background: repeating-linear-gradient(0deg, transparent 0 47px, var(--topology) 47px 48px), repeating-linear-gradient(90deg, transparent 0 47px, var(--topology) 47px 48px); opacity: .65; }
.panel-map .map-world { position: absolute; inset: 56px clamp(24px, 6%, 72px); transform-origin: 0 0; will-change: transform; }
.panel-map .map-links, .panel-map .map-beams, .panel-map .map-avatars { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; overflow: visible; }
.panel-map .map-link { stroke: var(--line); stroke-width: 1.6; stroke-linecap: round; vector-effect: non-scaling-stroke; }
.panel-map .map-link.remote { stroke: var(--signal); stroke-dasharray: 3 5; }
.panel-map .map-beam { position: absolute; inset: 0; animation: solaris-map-beam 2.8s linear infinite; }
.panel-map .map-beam::after { content: ""; position: absolute; left: var(--from-x); top: var(--from-y); width: 5px; height: 5px; border-radius: 50%; background: var(--signal); transform: translate(-50%, -50%); }
.panel-map .map-node { position: absolute; z-index: 1; width: 40px; height: 40px; }
.panel-map .map-node:focus-within, .panel-map .map-node:hover, .panel-map .map-node.is-selected { z-index: 3; }
.panel-map .map-pin { position: absolute; inset: -50% auto auto -50%; display: grid; place-items: center; width: 40px; height: 40px; padding: 0; background: transparent; color: var(--text); border: 0; border-radius: 50%; }
.panel-map .map-pin::before { content: ""; position: absolute; inset: 7px; border-radius: 50%; border: 1px solid var(--line); background: var(--surface-solid); }
.panel-map .map-pin.is-beacon::before { inset: 8px; border-radius: 5px; transform: rotate(45deg); }
.panel-map .map-pin.is-player::before, .panel-map .is-selected .map-pin::before { border-color: var(--accent); background: var(--selected-bg); }
.panel-map .map-pin.is-player { color: var(--selected-text); font-size: 19px; }
.panel-map .map-pin-glyph { position: relative; line-height: 1; }
.panel-map .is-editing .map-pin { cursor: move; }
.panel-map .map-pulse { position: absolute; inset: 5px; border: 1px solid var(--danger-solid); border-radius: 50%; opacity: .8; animation: solaris-map-pulse 2.4s var(--ease-out-expo) infinite; }
.panel-map .map-node-label { position: absolute; left: 50%; top: 34px; width: max-content; max-width: min(132px, 30vw); padding: 2px var(--space-1); transform: translateX(-50%); border: 1px solid var(--line-subtle); border-radius: var(--radius-sm); background: var(--surface-solid); font-size: 12px; line-height: 1.3; text-align: center; white-space: normal; overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.panel-map .map-node[data-edge-x="left"] .map-node-label { left: 4px; transform: none; }
.panel-map .map-node[data-edge-x="right"] .map-node-label { left: auto; right: 4px; transform: none; }
.panel-map .map-node[data-edge-y="bottom"] .map-node-label { top: auto; bottom: 42px; }
.panel-map .map-avatar { position: absolute; z-index: 2; top: -43px; left: -11px; display: grid; place-items: center; overflow: hidden; width: 22px; height: 22px; border: 1px solid var(--line); border-radius: 50%; background: var(--surface-solid); color: var(--text); font-size: 10px; transition: transform var(--duration-drawer) var(--ease-out-expo); }
.panel-map .map-avatar img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; opacity: 0; transition: opacity var(--duration-micro) var(--ease-out-expo); }
.panel-map .map-avatar img.is-visible { opacity: 1; }
.panel-map .map-avatar.is-reactive { box-shadow: 0 -2px 5px var(--danger-solid); }
.panel-map .map-face { position: absolute; width: max-content; transform: translate(-50%, calc(-100% - 45px)); z-index: 2; pointer-events: none; font-size: 11px; }
.panel-map .map-face.is-below { transform: translate(-50%, calc(37px + 100%)); }
.panel-map .map-scale, .panel-map .map-zoom, .panel-map .map-empty { position: absolute; }
.panel-map .map-scale { top: var(--space-2); left: var(--space-2); pointer-events: none; }
.panel-map .map-zoom { right: var(--space-2); bottom: var(--space-2); display: flex; gap: var(--space-1); }
.panel-map .map-zoom .control { padding-inline: var(--space-1); min-width: 36px; height: 36px; }
.panel-map .map-empty { inset: 50% auto auto 50%; transform: translate(-50%, -50%); text-align: center; cursor: default; }
.panel-map .map-legend { padding: var(--space-1) var(--space-2); background: var(--surface-solid); }
.panel-map .map-key { display: inline-flex; align-items: center; gap: var(--space-1); font-size: 12px; }
.panel-map .map-key::before { content: ""; display: block; width: 14px; border-top: 2px solid var(--line); }
.panel-map .map-key.remote::before { border-top: 2px dashed var(--signal); }
.panel-map .map-key.anomaly::before { width: 9px; height: 9px; border: 1px solid var(--danger-solid); border-radius: 50%; }
.panel-map .map-hint { margin-inline-start: auto; font-size: 12px; }
.panel-map .map-drawer { position: relative; inset: auto; z-index: 4; width: 100%; height: clamp(390px, 60dvh, 700px); padding: var(--space-2); margin: 0; overflow-x: hidden; overscroll-behavior: contain; color: var(--text); animation: solaris-map-side var(--duration-drawer) var(--ease-out-expo) both; }
.panel-map .map-drawer-head { display: flex; justify-content: space-between; gap: var(--space-1); align-items: flex-start; margin-bottom: var(--space-2); }
.panel-map .map-drawer h2 { font-size: clamp(20px, 2.5vw, 28px); line-height: 1.2; }
.panel-map .map-drawer h3 { font-size: 14px; }
.panel-map .map-details, .panel-map .map-detail-block, .panel-map .map-form { display: grid; gap: var(--space-1); }
.panel-map .map-details, .panel-map .map-form { gap: var(--space-2); }
.panel-map .map-detail-block { border-top: 1px solid var(--line-subtle); padding-top: var(--space-1); }
.panel-map .map-facts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-1); margin: 0; }
.panel-map .map-facts div { padding: var(--space-1); border: 1px solid var(--line-subtle); border-radius: var(--radius-sm); background: var(--surface-raised); }
.panel-map .map-facts dd, .panel-map .map-list { margin: 0; }
.panel-map .map-facts dt, .panel-map .map-list .muted { font-size: 12px; }
.panel-map .map-list { padding-inline-start: var(--space-3); }
.panel-map .map-list li + li { margin-top: var(--space-1); }
.panel-map .map-danger { color: var(--danger); }
.panel-map .map-route { max-width: 100%; text-align: start; white-space: normal; overflow-wrap: anywhere; }
.panel-map .map-field { display: grid; gap: 4px; }
.panel-map .map-form .map-field > .control { width: 100%; padding-inline: var(--space-1); border-radius: var(--radius-sm); }
.panel-map .map-form textarea { min-height: 72px; resize: vertical; }
.panel-map .map-form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-1); }
.panel-map .map-toggle { display: inline-flex; align-items: center; gap: 4px; }
@keyframes solaris-map-beam {
  from { transform: translate3d(0, 0, 0); opacity: 0; }
  20%, 80% { opacity: .9; }
  to { transform: translate3d(var(--delta-x), var(--delta-y), 0); opacity: 0; }
}
@keyframes solaris-map-pulse {
  from { transform: scale(.8); opacity: .85; }
  to { transform: scale(2); opacity: 0; }
}
@keyframes solaris-map-side {
  from { transform: translate3d(16px, 0, 0); opacity: 0; }
  to { transform: translate3d(0, 0, 0); opacity: 1; }
}
@keyframes solaris-map-sheet {
  from { transform: translate3d(0, 28px, 0); opacity: 0; }
  to { transform: translate3d(0, 0, 0); opacity: 1; }
}
@media (max-width: 680px) {
  .panel-map .map-header { padding: var(--space-2); gap: var(--space-1); }
  .panel-map .map-stage { height: clamp(352px, 49dvh, 500px); }
  .panel-map .map-workspace.has-drawer { grid-template-columns: minmax(0, 1fr); }
  .panel-map .map-drawer { position: fixed; inset: auto 0 0; height: auto; max-height: 82dvh; animation-name: solaris-map-sheet; padding-bottom: max(var(--space-2), env(safe-area-inset-bottom)); }
  .panel-map .map-hint { flex-basis: 100%; margin: 0; }
}
@media (prefers-reduced-motion: reduce) {
  .panel-map .map-pulse, .panel-map .map-drawer, .panel-map .map-beam { animation: none; }
  .panel-map .map-beam { display: none; }
}
`;

function element(tag, className = "", text = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

function button(text, action, { primary = false, label, type = "button" } = {}) {
  const node = element("button", primary ? "control primary-button" : "control", text);
  node.type = type;
  if (action) node.dataset.action = action;
  if (label) node.setAttribute("aria-label", label);
  return node;
}

function svg(tag, attributes) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

function terrain() {
  const image = svg("svg", { class: "map-terrain", viewBox: "0 0 1000 600", preserveAspectRatio: "none", "aria-hidden": "true" });
  const paths = svg("g", { fill: "none", stroke: "currentColor", "stroke-width": "1.2" });
  const contours = [
    "M -180 378 C -35 310 6 108 158 99 S 272 270 398 237 S 530 20 670 51 S 795 165 1120 75",
    "M -60 519 C 107 637 220 326 397 365 S 567 563 727 507 S 844 339 1080 403",
  ];
  for (const path of contours) {
    for (let step = 0; step < 8; step += 1) {
      paths.append(svg("path", { d: path, transform: "translate(0 " + (step * 17 - 52) + ")" }));
    }
  }
  image.append(paths);
  return image;
}

function mountDom(container) {
  const root = element("section", "panel-map");
  root.setAttribute("aria-label", "世界地图");
  const header = element("header", "map-card panel-card map-header");
  const intro = element("div");
  const heading = element("h1", "map-heading");
  const summary = element("p", "muted");
  intro.append(heading, summary);
  const tools = element("div", "map-tools");
  const upload = button("上传底图", "upload");
  const editToggle = button("拖拽编辑节点", "drag-toggle");
  editToggle.setAttribute("aria-pressed", "false");
  const add = button("新建节点", "new");
  const layout = button("✨ 一键自动舒展排版", "layout", { primary: true });
  const undo = button("撤销上次排版", "undo");
  const file = element("input");
  file.type = "file";
  file.accept = "image/png,image/jpeg,image/webp";
  file.hidden = true;
  tools.append(upload, editToggle, add, layout, undo, file);
  header.append(intro, tools);

  const workspace = element("div", "map-workspace");
  const stage = element("div", "map-stage panel-card");
  stage.tabIndex = 0;
  stage.setAttribute("aria-label", "拓扑画布，方向键平移，加减键缩放，Home 复位");
  const world = element("div", "map-world");
  const links = svg("svg", { class: "map-links", viewBox: "0 0 100 100", preserveAspectRatio: "none", "aria-hidden": "true" });
  const beams = element("div", "map-beams");
  const nodes = element("div", "map-nodes");
  const avatars = element("div", "map-avatars");
  beams.setAttribute("aria-hidden", "true");
  avatars.setAttribute("aria-hidden", "true");
  world.append(links, beams, avatars, nodes);
  const scale = element("output", "map-scale badge numerals");
  scale.setAttribute("aria-label", "当前缩放比例");
  const zoom = element("div", "map-zoom");
  zoom.append(button("−", "zoom-out", { label: "缩小" }), button("+", "zoom-in", { label: "放大" }), button("复位", "reset", { label: "复位地图" }));
  const empty = element("p", "map-empty badge", "此大区尚无地点");
  stage.append(element("div", "map-mist"), terrain(), world, empty, scale, zoom);
  const drawer = element("aside", "map-drawer drawer map-card panel-card");
  drawer.hidden = true;
  drawer.setAttribute("aria-label", "地点态势");
  const drawerHead = element("header", "map-drawer-head");
  const drawerTitle = element("h2");
  drawerTitle.tabIndex = -1;
  drawerHead.append(drawerTitle, button("关闭", "close"));
  const drawerBody = element("div");
  drawer.append(drawerHead, drawerBody);
  workspace.append(stage, drawer);

  const legend = element("div", "map-legend panel-card muted");
  const hint = element("p", "map-hint");
  legend.append(element("span", "map-key", "区内路线"), element("span", "map-key remote", "跨区信标"),
    element("span", "map-key anomaly", "无音区异常"), hint);
  root.append(header, workspace, legend);
  container.append(root);
  return { root, heading, summary, workspace, stage, world, links, beams, nodes, avatars, scale, empty,
    file, drawer, drawerTitle, drawerBody, hint, upload, editToggle, add, layout, undo };
}

const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
const coordinates = ({ id, x, y }) => ({ id, x, y });

/**
 * 在有留边的网格上把节点分配给最近的未占用格，保持大致方位。
 * 网格行列由画布比例和节点数计算。每个格仅用一次，自动输出与原始坐标均用百分比。
 */
function spread(nodes, aspect) {
  if (nodes.length === 1) return [{ id: nodes[0].id, x: 50, y: 50 }];
  const columns = clamp(Math.ceil(Math.sqrt(nodes.length * aspect)), 1, nodes.length);
  const rows = Math.ceil(nodes.length / columns);
  const axis = (index, count) => count === 1 ? 50 : clamp(8 + 84 * index / (count - 1), 8, 92);
  const slots = Array.from({ length: rows * columns }, (_, index) => ({
    x: axis(index % columns, columns), y: axis(Math.floor(index / columns), rows),
  }));
  return [...nodes].sort((a, b) => a.x - b.x || a.y - b.y || a.id.localeCompare(b.id)).map((node) => {
    let nearest = 0;
    let distance = Infinity;
    slots.forEach(({ x, y }, index) => {
      const squared = ((x - node.x) * aspect) ** 2 + (y - node.y) ** 2;
      if (squared < distance) {
        nearest = index;
        distance = squared;
      }
    });
    return { id: node.id, ...slots.splice(nearest, 1)[0] };
  });
}

function imageSource(value) {
  if (typeof value !== "string") return "";
  if (/^asset:\/\/[a-f0-9]{16}\.(?:png|jpg|webp)$/.test(value)) return value;
  if (!/^https?:\/\//i.test(value)) return "";
  try {
    const url = new URL(value);
    return url.hostname && !url.username && !url.password ? url.href : "";
  } catch {
    return "";
  }
}

/** 一张图一个槽位。旧元素先撤下再释放租约，事件回调与异步解析均校验本代请求。 */
function imageSlot(assets, key, className, insert, isLive) {
  let source;
  let node;
  let generation = 0;
  const clear = () => {
    generation += 1;
    source = undefined;
    if (node) {
      node.onload = node.onerror = null;
      node.removeAttribute("src");
      node.remove();
      node = undefined;
    }
    assets.release(key);
  };
  return {
    clear,
    update(value) {
      const input = imageSource(value);
      if (input === source) return;
      clear();
      source = input;
      if (!input) return;
      const version = generation;
      const local = input.startsWith("asset://");
      const lease = local ? assets.set(key, input) : null;
      // 迟到的 Bridge 响应由作用域释放；只有当前租约能写入新元素。HTTP(S) 直接走浏览器。
      void (async () => {
        const url = lease ? await lease : input;
        if (!isLive() || version !== generation || (lease && !assets.isCurrent(key, lease))) return;
        if (!url) {
          assets.release(key);
          return;
        }
        const image = element("img", className);
        node = image;
        image.alt = "";
        image.draggable = false;
        image.decoding = "async";
        image.referrerPolicy = "no-referrer";
        image.onload = () => {
          if (isLive() && version === generation) image.classList.add("is-visible");
          image.onload = image.onerror = null;
        };
        image.onerror = () => {
          if (version !== generation) return;
          clear();
          source = input; // 同一失败地址保留占位，换图或再次进入大区时才重试。
        };
        insert(image);
        image.src = url;
      })();
    },
  };
}

function placement(node, { x, y }) {
  node.style.left = x + "%";
  node.style.top = y + "%";
}

function field(label, name, value, { type = "text", required = false, min, max, step } = {}) {
  const wrap = element("label", "map-field");
  const input = element(type === "textarea" ? "textarea" : "input", "control");
  if (type !== "textarea") input.type = type;
  input.name = name;
  input.required = required;
  input.value = value ?? "";
  if (min !== undefined) input.min = min;
  if (max !== undefined) input.max = max;
  if (step !== undefined) input.step = step;
  wrap.append(element("span", "", label), input);
  return wrap;
}

function checkbox(label, name, checked) {
  const wrap = element("label", "map-toggle");
  const input = element("input");
  input.type = "checkbox";
  input.name = name;
  input.checked = Boolean(checked);
  wrap.append(input, element("span", "", label));
  return wrap;
}

function detailList(title, items, emptyCopy = "") {
  const group = element("section", "map-detail-block");
  group.append(element("h3", "", title));
  if (items.length) {
    const list = element("ul", "map-list");
    list.append(...items);
    group.append(list);
  } else {
    group.append(element("p", "muted", emptyCopy));
  }
  return group;
}

function readUpload(file, extension, mime, signal) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    const abort = () => reader.abort();
    reader.onloadend = () => {
      signal.removeEventListener("abort", abort);
      if (typeof reader.result !== "string") {
        reject(new Error("无法读取图片，请重新选择"));
        return;
      }
      resolve({ filename: "region-background." + extension, mime_type: mime, data_base64: reader.result.split(",")[1] });
    };
    signal.addEventListener("abort", abort, { once: true });
    reader.readAsDataURL(file);
  });
}

function mergeById(previous, updates) {
  const byId = new Map(previous.map((entry) => [entry.id, entry]));
  for (const entry of updates) byId.set(entry.id, entry);
  return [...byId.values()];
}

function locationState(regions, locations) {
  return { locations, regions: regions.map((region) => ({
    ...region, locations: locations.filter((node) => node.region_id === region.id),
  })) };
}

function createMap(container, { api, store, toast, utils }) {
  const dom = mountDom(container);
  const { assets } = utils;
  const controller = new AbortController();
  const { signal } = controller;
  const mobile = matchMedia("(max-width: 680px)");
  const undo = undoByStore.get(store) ?? new Map();
  undoByStore.set(store, undo);
  const markers = new Map();
  const portraits = new Map();
  const meetings = new Map();
  const pending = new Set();
  const camera = { x: 0, y: 0, scale: 1 };
  let state;
  let regionId;
  let selectedId;
  let drawerMode;
  let drawerVersion = 0;
  let opener;
  let gesture;
  let ignoreClick = false;
  let dropDepth = 0;
  let frame = 0;
  let cameraTransform;
  let presence;
  let events;
  let eventsVersion = 0;
  let eventsTick;
  let uploadRegion;

  const live = () => !signal.aborted && !utils.signal.aborted;
  const scene = imageSlot(assets, "region-bg", "map-scenery", (image) => dom.stage.prepend(image), live);
  const listen = (target, name, callback, options) => target.addEventListener(name, callback, { ...options, signal });
  const storageEnabled = () => available("world_packs");
  const regionNodes = () => state.locations.filter((node) => node.region_id === regionId);

  function available(namespace) {
    return state.manifest?.modules.some((module) => module.route_namespace === namespace && module.enabled) ?? false;
  }

  function updateTools() {
    const writable = Boolean(regionId && storageEnabled());
    const busy = pending.has(topologyLock);
    dom.upload.disabled = !writable || pending.has(regionLock);
    dom.add.disabled = !writable || busy;
    dom.editToggle.disabled = !writable || busy;
    dom.layout.disabled = !writable || busy || !markers.size;
    dom.undo.disabled = !writable || busy || !undo.has(regionId);
    dom.drawerBody.querySelectorAll('[data-action="edit"], [data-action="delete"], [data-operation="location"]').forEach((control) => {
      control.disabled = !writable || busy;
    });
    dom.drawerBody.querySelectorAll('[data-action="move"]').forEach((control) => {
      control.disabled = selectedId === state.world_state?.player_location_id || pending.has(moveLock);
    });
    dom.drawerBody.querySelectorAll('[data-action="god-drop"], [data-operation="drop"]').forEach((control) => {
      control.disabled = !available("director") || pending.has(dropLock);
    });
  }

  /** 所有写入口在锁内提交；在等待响应时保留共享状态和正在编辑的表单。 */
  function commit(key, control, action) {
    if (!live() || pending.has(key)) return;
    pending.add(key);
    const task = utils.withLock(key, action, control);
    updateTools();
    void task.catch(async (error) => {
      if (!live()) return;
      const normalized = error?.status === "error" ? error : await api.normalizeBridgeError(error);
      if (!live()) return;
      const message = normalized.code === "LOCATION_IN_USE" ? "该地点仍被玩家、家园或角色使用，无法删除"
        : normalized.code === "TICK_IN_PROGRESS" ? "世界正在推演，请稍候再试"
          : normalized.message;
      toast.error(message);
    }).finally(() => {
      pending.delete(key);
      if (live()) updateTools();
    });
  }

  /** 指针事件合并到一帧，只改合成层 transform。地形、图片及路线无需随镜头重绘。 */
  function scheduleFrame() {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      if (!live()) return;
      const transform = "translate3d(" + camera.x + "px," + camera.y + "px,0) scale(" + camera.scale + ")";
      if (cameraTransform !== transform) {
        cameraTransform = transform;
        dom.world.style.transform = transform;
      }
      const percent = Math.round(camera.scale * 100) + "%";
      if (dom.scale.value !== percent) dom.scale.value = percent;
      if (gesture?.node && gesture.moved) {
        gesture.marker.style.transform = "translate3d(" + gesture.dx + "px," + gesture.dy + "px,0)";
      }
    });
  }

  function resetCamera() {
    Object.assign(camera, { x: 0, y: 0, scale: 1 });
    scheduleFrame();
  }

  function zoomBy(factor, clientX, clientY) {
    const scale = clamp(camera.scale * factor, .6, 3);
    if (scale === camera.scale) return;
    const stage = dom.stage.getBoundingClientRect();
    const left = stage.left + dom.stage.clientLeft + dom.world.offsetLeft;
    const top = stage.top + dom.stage.clientTop + dom.world.offsetTop;
    const anchorX = (clientX ?? stage.left + stage.width / 2) - left;
    const anchorY = (clientY ?? stage.top + stage.height / 2) - top;
    camera.x = anchorX - (anchorX - camera.x) * scale / camera.scale;
    camera.y = anchorY - (anchorY - camera.y) * scale / camera.scale;
    camera.scale = scale;
    scheduleFrame();
  }

  function cancelGesture() {
    if (!gesture) return;
    const { id, marker } = gesture;
    gesture = undefined;
    if (marker) marker.style.transform = "";
    if (dom.stage.hasPointerCapture(id)) dom.stage.releasePointerCapture(id);
    dom.stage.classList.remove("is-grabbing");
  }

  function presentCharacters() {
    return state.characters.filter((character) => character.active_tier !== "dormant"
      && (!presence || presence.location !== character.current_location_id || presence.ids.has(character.id)));
  }

  function drawLinks(nodes, byId) {
    const edges = [];
    const lights = [];
    const seen = new Set();
    const incoming = new Map();
    for (const node of state.locations) {
      if (node.region_id === regionId) continue;
      for (const targetId of node.neighbors ?? []) {
        if (byId.get(targetId)?.region_id !== regionId) continue;
        const senders = incoming.get(targetId) ?? [];
        senders.push(node.id);
        incoming.set(targetId, senders);
      }
    }
    for (const node of nodes) {
      const neighbors = [...new Set([...(node.neighbors ?? []), ...(incoming.get(node.id) ?? [])])];
      let remoteIndex = 0;
      for (const id of neighbors) {
        const target = byId.get(id);
        if (!target || target.id === node.id) continue;
        const key = JSON.stringify([node.id, id].sort());
        if (seen.has(key)) continue;
        seen.add(key);
        const remote = target.region_id !== regionId;
        // 跨区线只画本区端的出站方向，避免把另一个大区的坐标误投影到本区。
        const x = remote ? node.x + (node.x < 50 ? 1 : -1) * 14 : target.x;
        const y = remote ? clamp(node.y - 8 + 5 * remoteIndex++, 0, 100) : target.y;
        edges.push(svg("line", { x1: node.x, y1: node.y, x2: x, y2: y, class: remote ? "map-link remote" : "map-link" }));
        if (remote) {
          const beam = element("span", "map-beam");
          beam.style.setProperty("--from-x", node.x + "%");
          beam.style.setProperty("--from-y", node.y + "%");
          beam.style.setProperty("--delta-x", (x - node.x) + "%");
          beam.style.setProperty("--delta-y", (y - node.y) + "%");
          lights.push(beam);
        }
      }
    }
    dom.links.replaceChildren(...edges);
    dom.beams.replaceChildren(...lights);
  }

  function drawNodes(nodes) {
    const ids = new Set(nodes.map(({ id }) => id));
    for (const [id, marker] of markers) {
      if (ids.has(id)) continue;
      marker.remove();
      markers.delete(id);
    }
    for (const node of nodes) {
      let marker = markers.get(node.id);
      if (!marker) {
        marker = element("div", "map-node");
        const pin = element("button", "map-pin");
        pin.type = "button";
        pin.dataset.nodeId = node.id;
        const pulse = element("span", "map-pulse");
        pulse.setAttribute("aria-hidden", "true");
        const glyph = element("span", "map-pin-glyph");
        glyph.setAttribute("aria-hidden", "true");
        pin.append(pulse, glyph, element("span", "map-node-label"));
        marker.append(pin);
        dom.nodes.append(marker);
        markers.set(node.id, marker);
      }
      const pin = marker.firstElementChild;
      const [pulse, glyph, label] = pin.children;
      const isPlayer = node.id === state.world_state?.player_location_id;
      placement(marker, node);
      marker.dataset.edgeX = node.x < 20 ? "left" : node.x > 80 ? "right" : "";
      marker.dataset.edgeY = node.y > 85 ? "bottom" : "";
      marker.classList.toggle("is-selected", node.id === selectedId);
      pin.classList.toggle("is-beacon", node.node_type === "beacon");
      pin.classList.toggle("is-player", isPlayer);
      pin.title = node.name;
      pin.setAttribute("aria-label", node.name + (isPlayer ? "，玩家所在地点" : "") + (node.tacet_anomaly === true ? "，无音区异常" : ""));
      pin.setAttribute("aria-expanded", String(node.id === selectedId));
      glyph.textContent = isPlayer ? "✦" : node.node_type === "beacon" ? "◇" : "•";
      pulse.hidden = node.tacet_anomaly !== true;
      label.textContent = node.name;
    }
    dom.empty.hidden = Boolean(nodes.length);
  }

  function drawPortraits(nodes = regionNodes()) {
    const width = dom.world.clientWidth;
    const height = dom.world.clientHeight;
    const grouped = new Map(nodes.map((node) => [node.id, []]));
    for (const character of presentCharacters()) grouped.get(character.current_location_id)?.push(character);

    const visible = new Set();
    const faceLocations = new Set();
    for (const node of nodes) {
      const group = grouped.get(node.id);
      if (group.length && node.id === state.world_state?.player_location_id) {
        faceLocations.add(node.id);
        if (!meetings.has(node.id)) {
          const meeting = element("span", "map-face badge", "此刻面对面");
          meetings.set(node.id, meeting);
          dom.nodes.append(meeting);
        }
        const meeting = meetings.get(node.id);
        // 边界坐标保留节点真实位置，仅把文字拉回画布可读范围。
        placement(meeting, { x: clamp(node.x, 12, 88), y: node.y });
        meeting.classList.toggle("is-below", node.y < 16);
      }
      for (const [index, character] of group.entries()) {
        visible.add(character.id);
        let portrait = portraits.get(character.id);
        if (!portrait) {
          const node = element("span", "map-avatar");
          const initial = element("span");
          node.append(initial);
          dom.avatars.append(node);
          // 人物 ID 持有独立槽位。角色跨节点时保留同一元素和租约，只缓动其 transform；
          // 改头像、离开本区、进入休眠或卸载时先移除旧图，再释放该槽位的一个引用。
          // 同一素材还被底图或其他人物持有时不会提前回收，最后一个引用由外壳收回。
          const image = imageSlot(assets, "avatar:" + character.id, "", (imageNode) => node.append(imageNode), live);
          portrait = { node, initial, image };
          portraits.set(character.id, portrait);
        }
        portrait.node.title = character.name;
        portrait.initial.textContent = Array.from(character.name ?? "")[0] ?? "•";
        portrait.node.classList.toggle("is-reactive", character.visual?.halo_mode === "subtle_reactive" && character.resonance_stability < 70);
        const column = index % 4;
        const row = Math.floor(index / 4);
        const rowSize = Math.min(4, group.length - row * 4);
        const x = width * node.x / 100 + (column - (rowSize - 1) / 2) * 23;
        const y = height * node.y / 100 + (node.y < 16 ? 112 + row * 23 : -row * 23);
        portrait.node.style.transform = "translate3d(" + x + "px," + y + "px,0)";
        portrait.image.update(character.visual?.avatar_url);
      }
    }
    for (const [id, portrait] of portraits) {
      if (visible.has(id)) continue;
      portrait.image.clear();
      portrait.node.remove();
      portraits.delete(id);
    }
    for (const [id, node] of meetings) {
      if (faceLocations.has(id)) continue;
      node.remove();
      meetings.delete(id);
    }
  }

  function resetPortraits() {
    for (const portrait of portraits.values()) {
      portrait.image.clear();
      portrait.node.remove();
    }
    portraits.clear();
  }

  function syncDrawerSurface() {
    const opened = Boolean(drawerMode);
    dom.workspace.classList.toggle("has-drawer", opened);
    if (!opened || !mobile.matches) {
      if (dom.drawer.matches(":popover-open")) dom.drawer.hidePopover();
      dom.drawer.removeAttribute("popover");
    }
    dom.drawer.hidden = !opened;
    if (opened && mobile.matches) {
      // 共享外壳有进场 transform。手机抽屉进入顶层后仍以视口底边定位。
      dom.drawer.setAttribute("popover", "manual");
      if (!dom.drawer.matches(":popover-open")) dom.drawer.showPopover();
    }
  }

  function closeDrawer(restoreFocus = true) {
    drawerVersion += 1;
    eventsVersion += 1;
    events = undefined;
    eventsTick = undefined;
    selectedId = undefined;
    drawerMode = undefined;
    syncDrawerSurface();
    dom.drawerBody.replaceChildren();
    for (const marker of markers.values()) {
      marker.classList.remove("is-selected");
      marker.firstElementChild.setAttribute("aria-expanded", "false");
    }
    if (restoreFocus && opener?.isConnected) opener.focus({ preventScroll: true });
    opener = undefined;
  }

  function facts(node) {
    const grid = element("dl", "map-facts");
    const weather = node.current_weather || state.world_state?.global_weather;
    for (const [label, value, className] of [
      ["天气", WEATHER.get(weather) ?? weather ?? "未记录", ""],
      ["危险度", node.danger_level + " / 5", "numerals"],
      ["无音区", node.tacet_anomaly === true ? "异常" : "平稳", node.tacet_anomaly === true ? "map-danger" : ""],
      ["节点坐标", Number(node.x.toFixed(2)) + ", " + Number(node.y.toFixed(2)), "numerals"],
    ]) {
      const item = element("div");
      item.append(element("dt", "muted", label), element("dd", className, value));
      grid.append(item);
    }
    return grid;
  }

  function renderDetails(node) {
    const body = element("div", "map-details");
    dom.drawerTitle.textContent = node.name;
    const subheading = node.subtitle || NODE_TYPES.get(node.node_type) || node.node_type;
    if (subheading) body.append(element("p", "muted", subheading));
    body.append(element("p", "", node.atmosphere || "暂无地点描述"), facts(node));

    const visitors = presentCharacters().filter((character) => character.current_location_id === node.id);
    const names = new Map(visitors.map(({ id, name }) => [id, name]));
    const visitorsGroup = detailList("在场角色", visitors.map((character) => {
      const row = element("li", "", character.name);
      const copy = [character.title, character.current_activity].filter(Boolean).join(" · ");
      if (copy) row.append(element("div", "muted", copy));
      return row;
    }), "暂时无人驻留");
    if (visitors.length && node.id === state.world_state?.player_location_id) {
      visitorsGroup.firstElementChild.append(" ", element("span", "badge", "此刻面对面"));
    }
    const todos = state.pending_todos.filter((todo) => todo.status === "pending" && names.has(todo.character_id));
    body.append(visitorsGroup, detailList("待办提醒", todos.map((todo) => {
      const row = element("li", "", todo.content);
      row.append(element("div", "muted", [names.get(todo.character_id), todo.due_hint].filter(Boolean).join(" · ")));
      return row;
    }), "在场角色暂无未完成待办"));

    const byId = new Map(state.locations.map((location) => [location.id, location]));
    const outbound = new Set(node.neighbors ?? []);
    for (const location of state.locations) if (location.neighbors?.includes(node.id)) outbound.add(location.id);
    const routes = [...outbound].map((id) => byId.get(id)).filter(Boolean).map((destination) => {
      const scope = destination.region_id === regionId ? ""
        : (state.regions.find(({ id }) => id === destination.region_id)?.name ?? "其他大区") + " · ";
      const route = button(scope + destination.name, "route");
      route.classList.add("map-route");
      route.dataset.locationId = destination.id;
      const row = element("li");
      row.append(route);
      return row;
    });
    if (routes.length) body.append(detailList("相邻地点", routes));

    const recent = (events ?? []).filter((event) => event.location_id === node.id && event.is_public !== false).slice(0, 3);
    body.append(detailList("近期事件", recent.map((event) => {
      const row = element("li", "", event.title);
      if (event.summary) row.append(element("div", "muted", event.summary));
      return row;
    }), events === undefined ? "正在读取事件" : events === null ? "暂时无法读取事件" : "暂无近期事件"));

    const actions = element("div", "map-actions");
    actions.append(button(node.id === state.world_state?.player_location_id ? "已在此处" : "移动至此", "move", { primary: true }),
      button("在此空投事件", "god-drop"), button("编辑节点", "edit"), button("删除节点", "delete"));
    body.prepend(actions);
    const focused = dom.drawerBody.contains(document.activeElement) ? document.activeElement : null;
    const scroll = dom.drawer.scrollTop;
    dom.drawerBody.replaceChildren(body);
    dom.drawer.scrollTop = scroll;
    updateTools();
    if (focused?.dataset.action) {
      const candidates = [...body.querySelectorAll("[data-action]")];
      candidates.find((control) => control.dataset.action === focused.dataset.action
        && control.dataset.locationId === focused.dataset.locationId && !control.disabled)?.focus({ preventScroll: true });
    }
  }

  function readEvents(force = false) {
    const tick = state.world_state?.tick_count;
    if (!force && eventsTick === tick) return;
    eventsTick = tick;
    const generation = ++eventsVersion;
    const refresh = (items) => {
      if (!live() || generation !== eventsVersion) return;
      events = items;
      if (drawerMode === "detail") {
        const node = state.locations.find(({ id }) => id === selectedId);
        if (node) renderDetails(node);
      }
    };
    if (!available("director")) {
      refresh(null);
      return;
    }
    void api.apiGet(DIRECTOR + "events", { region_id: regionId, page_size: 50 })
      .then((result) => refresh(result.items)).catch(() => refresh(null));
  }

  function openDetail(id, trigger) {
    const node = state.locations.find((entry) => entry.id === id && entry.region_id === regionId);
    if (!node || !live()) return;
    const entered = drawerMode !== "detail" || selectedId !== id;
    selectedId = id;
    drawerMode = "detail";
    drawerVersion += 1;
    if (trigger) opener = trigger;
    syncDrawerSurface();
    drawNodes(regionNodes());
    renderDetails(node);
    if (entered) {
      dom.drawer.scrollTop = 0;
      dom.drawerTitle.focus({ preventScroll: true });
    }
    readEvents();
  }

  function formActions(form, text, operation) {
    const actions = element("div", "map-actions");
    const submit = button(text, "", { primary: true, type: "submit" });
    submit.dataset.operation = operation;
    actions.append(submit, button("取消", "cancel"));
    form.append(actions);
  }

  function openForm(mode, node, trigger) {
    drawerVersion += 1;
    drawerMode = mode;
    if (trigger) opener = trigger;
    syncDrawerSurface();
    const form = element("form", "map-form");
    form.dataset.form = mode;
    if (mode === "drop") {
      dom.drawerTitle.textContent = "在 " + node.name + " 空投事件";
      form.append(field("事件标题", "title", "", { required: true }),
        field("事件描述", "description", "", { type: "textarea", required: true }),
        checkbox("立即推演", "trigger_now", false));
      formActions(form, "提交空投", "drop");
    } else {
      dom.drawerTitle.textContent = node ? "编辑节点" : "新建节点";
      const idField = field("节点 ID", "id", node?.id, { required: true });
      idField.querySelector("input").readOnly = Boolean(node);
      const axes = element("div", "map-form-grid");
      const coord = { type: "number", required: true, min: 0, max: 100, step: "any" };
      axes.append(field("横坐标", "x", node?.x ?? 50, coord), field("纵坐标", "y", node?.y ?? 50, coord));
      form.append(idField, field("节点名称", "name", node?.name, { required: true }),
        field("副标题", "subtitle", node?.subtitle),
        field("地点氛围", "atmosphere", node?.atmosphere, { type: "textarea", required: true }), axes,
        field("节点类型", "node_type", node?.node_type ?? "landmark", { required: true }),
        field("天气（留空使用全局天气）", "current_weather", node?.current_weather),
        field("危险度", "danger_level", node?.danger_level ?? 0, { type: "number", min: 0, max: 5, step: 1, required: true }),
        field("相邻节点 ID（逗号分隔）", "neighbors", node?.neighbors?.join(", ")),
        checkbox("无音区异常", "tacet_anomaly", node?.tacet_anomaly));
      formActions(form, "保存节点", "location");
    }
    dom.drawerBody.replaceChildren(form);
    dom.drawer.scrollTop = 0;
    updateTools();
    form.querySelector("input:not([readonly])")?.focus({ preventScroll: true });
  }

  function applyLocations(updates) {
    const latest = store.getState();
    store.setState(locationState(latest.regions, mergeById(latest.locations, updates)));
  }

  function saveLayout(revert, control) {
    const targetRegion = regionId;
    const nodes = regionNodes();
    const original = revert ? undo.get(targetRegion) : nodes.map(coordinates);
    if (!original?.length) return;
    const updates = revert ? original : spread(nodes, Math.max(.25, dom.world.clientWidth / dom.world.clientHeight));
    commit(topologyLock, control, async () => {
      const data = await api.apiPost(PACKS + "location/save", { locations: updates });
      // 后端按整批原子提交。失败时这里不会执行，坐标与上一份有效快照保持原值。
      if (revert) undo.delete(targetRegion);
      else undo.set(targetRegion, original);
      applyLocations(data.locations);
      if (live()) toast.success(revert ? "已撤销上次排版" : "已保存舒展排版");
    });
  }

  function movePlayer(node, control) {
    commit(moveLock, control, async () => {
      const data = await api.apiPost("console/player/move", { location_id: node.id });
      const previous = store.getState().characters;
      const byId = new Map(previous.map((character) => [character.id, character]));
      const characters = mergeById(previous, data.present_characters.map((character) => {
        const original = byId.get(character.id);
        return { ...original, ...character, visual: { ...original?.visual, ...character.visual } };
      }));
      // 移动回包对目标地点的在场名单最权威。缺席者的新地点未知，等下一份完整档案同步。
      presence = { location: node.id, ids: new Set(data.present_characters.map(({ id }) => id)), characters };
      store.applyWorldState(data.world_state, { characters });
      if (live()) toast.success("已移动至 " + node.name);
    });
  }

  function deleteLocation(node, control) {
    const regionAtStart = regionId;
    commit(topologyLock, control, async () => {
      const confirmed = await utils.confirmAction("确定删除「" + node.name + "」及其地图连接？", { title: "删除节点", confirmLabel: "删除" });
      if (!confirmed || !live() || regionId !== regionAtStart) return;
      const result = await api.apiPost(PACKS + "location/delete", { location_id: node.id });
      const latest = store.getState();
      const id = result.deleted_id;
      if (live() && selectedId === id) closeDrawer(false);
      const locations = latest.locations.filter((entry) => entry.id !== id).map((entry) => entry.neighbors?.includes(id)
        ? { ...entry, neighbors: entry.neighbors.filter((neighbor) => neighbor !== id) } : entry);
      store.setState(locationState(latest.regions, locations));
      if (live()) toast.success("已删除节点");
    });
  }

  function submitForm(event) {
    event.preventDefault();
    const form = event.target;
    const data = new FormData(form);
    const read = (key) => String(data.get(key) ?? "").trim();
    const version = drawerVersion;
    const exit = (id) => {
      if (!live() || version !== drawerVersion) return;
      if (id) openDetail(id);
      else closeDrawer();
    };
    if (form.dataset.form === "drop") {
      const title = read("title");
      const description = read("description");
      if (!title || !description) {
        toast.warning("请输入事件标题和描述");
        return;
      }
      const location_id = selectedId;
      commit(dropLock, event.submitter, async () => {
        const response = await api.apiPost(DIRECTOR + "god_drop", { location_id, title, description, trigger_now: data.has("trigger_now") });
        const tick = response.tick_result;
        if (tick && !tick.preview_only && !tick.dry_run) {
          const latest = store.getState();
          if (latest.world_state && tick.tick_count >= latest.world_state.tick_count) {
            store.applyWorldState({
              ...latest.world_state, tick_count: tick.tick_count,
              world_time_iso: tick.event?.world_time_iso ?? latest.world_state.world_time_iso,
            });
          }
          // 回包没有角色与待办投影。按字段同步新数据，避免晚到的聚合响应覆盖地图保存。
          const committed = store.getState();
          void api.apiGet("console/bootstrap").then((data) => {
            store.setState((current) => current.world_state?.tick_count !== data.world_state?.tick_count ? {} : {
              characters: current.characters === committed.characters ? data.characters : current.characters,
              pending_todos: current.pending_todos === committed.pending_todos ? data.pending_todos : current.pending_todos,
            });
          }).catch(() => {});
        }
        exit(location_id);
        if (!live()) return;
        toast.success(tick?.preview_only || tick?.dry_run ? "已生成演练预览" : response.triggered ? "已完成空投推演" : "空投事件已加入队列");
      });
      return;
    }

    const id = read("id");
    const name = read("name");
    const atmosphere = read("atmosphere");
    const node_type = read("node_type");
    const editing = form.dataset.form === "edit";
    if (!id || !name || !atmosphere || !node_type) {
      toast.warning("请填写节点 ID、名称、类型和地点氛围");
      return;
    }
    if (!editing && state.locations.some((entry) => entry.id === id)) {
      toast.warning("该节点 ID 已存在，请换一个 ID");
      return;
    }
    const patch = {
      id, name, atmosphere, node_type, x: Number(read("x")), y: Number(read("y")),
      subtitle: read("subtitle"), current_weather: read("current_weather") || null,
      danger_level: Number(read("danger_level")), tacet_anomaly: data.has("tacet_anomaly"),
      neighbors: [...new Set(read("neighbors").split(/[,，]/).map((value) => value.trim()).filter(Boolean))],
    };
    if (!editing) patch.region_id = regionId;
    commit(topologyLock, event.submitter, async () => {
      const response = await api.apiPost(PACKS + "location/save", patch);
      applyLocations(response.locations);
      exit(response.locations[0]?.id);
      if (live()) toast.success(editing ? "已保存节点" : "已新建节点");
    });
  }

  function uploadImage(file, targetRegion) {
    if (!file || !targetRegion || !storageEnabled()) return;
    if (file.size > MAX_IMAGE_BYTES) {
      toast.warning("底图不能超过 5 MB");
      return;
    }
    const ext = /\.([^.]+)$/.exec(file.name)?.[1]?.toLowerCase();
    const mime = IMAGE_TYPES.get(ext);
    if (!file.size || !mime || (file.type && file.type !== mime)) {
      toast.warning("请选择 PNG、JPEG 或 WebP 图片");
      return;
    }
    commit(regionLock, dom.upload, async () => {
      const head = new Uint8Array(await file.slice(0, 12).arrayBuffer());
      const starts = (...bytes) => bytes.every((byte, index) => head[index] === byte);
      const matches = mime === "image/png" ? starts(137, 80, 78, 71, 13, 10, 26, 10)
        : mime === "image/jpeg" ? starts(255, 216, 255)
          : starts(82, 73, 70, 70) && String.fromCharCode(...head.slice(8, 12)) === "WEBP";
      if (!live()) return;
      if (!matches) {
        toast.warning("图片内容与文件格式不匹配");
        return;
      }
      const body = await readUpload(file, ext, mime, signal);
      if (!live()) return;
      const { asset_url } = await api.apiPost("console/assets/upload", body);
      // 后续操作始终绑定用户选取时的大区。切区不会把上传结果写入另一个大区。
      const { region } = await api.apiPost(PACKS + "region/save", { id: targetRegion, background_image_url: asset_url });
      const latest = store.getState();
      store.setState({
        regions: latest.regions.map((item) => item.id === region.id
          ? { ...region, locations: latest.locations.filter((node) => node.region_id === item.id) } : item),
      });
      if (live()) toast.success("已更新「" + region.name + "」的底图");
    });
  }

  function startPointer(event) {
    if (event.button !== 0 || gesture) return;
    ignoreClick = false;
    const target = event.target.closest("button");
    const node = target?.dataset.nodeId && state.locations.find(({ id }) => id === target.dataset.nodeId);
    if (target && (!node || !dom.stage.classList.contains("is-editing") || pending.has(topologyLock))) return;
    const bounds = dom.world.getBoundingClientRect();
    gesture = {
      id: event.pointerId, node, marker: node && markers.get(node.id), x: event.clientX, y: event.clientY,
      cameraX: camera.x, cameraY: camera.y, scale: camera.scale, width: bounds.width, height: bounds.height,
      dx: 0, dy: 0, moved: false,
    };
  }

  function movePointer(event) {
    if (gesture?.id !== event.pointerId) return;
    const dx = event.clientX - gesture.x;
    const dy = event.clientY - gesture.y;
    if (!gesture.moved && Math.hypot(dx, dy) < 4) return;
    if (!gesture.moved) {
      gesture.moved = true;
      dom.stage.classList.add("is-grabbing");
      if (dom.stage.isConnected) dom.stage.setPointerCapture(event.pointerId);
    }
    if (gesture.node) {
      // 拖动的像素用按下时已缩放的坐标域换算，留边只用于自动排版。
      const { node, width, height, scale } = gesture;
      gesture.newX = clamp(node.x + 100 * dx / width, 0, 100);
      gesture.newY = clamp(node.y + 100 * dy / height, 0, 100);
      gesture.dx = (gesture.newX - node.x) * width / (100 * scale);
      gesture.dy = (gesture.newY - node.y) * height / (100 * scale);
    } else {
      camera.x = gesture.cameraX + dx;
      camera.y = gesture.cameraY + dy;
    }
    scheduleFrame();
  }

  function endPointer(event) {
    if (gesture?.id !== event.pointerId) return;
    const { node, moved, newX, newY } = gesture;
    ignoreClick = moved;
    cancelGesture();
    if (!moved || !node || event.type !== "pointerup" || (newX === node.x && newY === node.y)) return;
    commit(topologyLock, null, async () => {
      const data = await api.apiPost(PACKS + "location/save", { id: node.id, x: newX, y: newY });
      applyLocations(data.locations);
      if (live()) toast.success("已保存节点位置");
    });
  }

  function click(event) {
    const control = event.target.closest("button");
    if (!control || control.disabled) return;
    if (ignoreClick && event.detail > 0 && dom.stage.contains(control)) {
      ignoreClick = false;
      return;
    }
    if (control.dataset.nodeId) {
      openDetail(control.dataset.nodeId, control);
      return;
    }
    const node = state.locations.find(({ id }) => id === selectedId);
    switch (control.dataset.action) {
      case "zoom-in": zoomBy(1.25); break;
      case "zoom-out": zoomBy(.8); break;
      case "reset": resetCamera(); break;
      case "upload":
        uploadRegion = regionId;
        dom.file.click();
        break;
      case "drag-toggle": {
        const editing = dom.stage.classList.toggle("is-editing");
        control.setAttribute("aria-pressed", String(editing));
        updateHint();
        break;
      }
      case "new":
        selectedId = undefined;
        drawNodes(regionNodes());
        openForm("new", null, control);
        break;
      case "layout": saveLayout(false, control); break;
      case "undo": saveLayout(true, control); break;
      case "close": closeDrawer(); break;
      case "cancel": if (node) openDetail(node.id); else closeDrawer(); break;
      case "edit": if (node) openForm("edit", node); break;
      case "god-drop": if (node) openForm("drop", node); break;
      case "move": if (node) movePlayer(node, control); break;
      case "delete": if (node) deleteLocation(node, control); break;
      case "route": {
        const destination = state.locations.find(({ id }) => id === control.dataset.locationId);
        if (!destination) break;
        if (destination.region_id !== regionId) store.switchRegion(destination.region_id);
        openDetail(destination.id, markers.get(destination.id)?.firstElementChild);
        break;
      }
    }
  }

  function updateHint() {
    dom.hint.textContent = dom.stage.classList.contains("is-editing") ? "拖拽节点以更改坐标"
      : "拖动画布平移，滚轮缩放，可拖入底图";
  }

  function render(next, previous) {
    if (!live()) return;
    const switched = !previous || next.currentRegion?.id !== regionId;
    state = next;
    if (presence && presence.characters !== state.characters) presence = undefined;
    if (switched) {
      regionId = next.currentRegion?.id;
      cancelGesture();
      closeDrawer(false);
      resetCamera();
      scene.clear();
      resetPortraits();
    }
    if (switched || next.currentRegion !== previous?.currentRegion) {
      dom.heading.textContent = next.currentRegion?.name ?? "世界地图";
      dom.summary.textContent = next.currentRegion?.description ?? "";
      dom.summary.hidden = !dom.summary.textContent;
      scene.update(next.currentRegion?.background_image_url);
    }
    const geometryChanged = switched || next.locations !== previous?.locations;
    const playerChanged = next.world_state?.player_location_id !== previous?.world_state?.player_location_id;
    const peopleChanged = next.characters !== previous?.characters;
    const nodes = regionNodes();
    if (geometryChanged || playerChanged) drawNodes(nodes);
    if (geometryChanged) drawLinks(nodes, new Map(next.locations.map((node) => [node.id, node])));
    if (geometryChanged || peopleChanged || playerChanged) drawPortraits(nodes);
    if (drawerMode === "detail") {
      const node = nodes.find(({ id }) => id === selectedId);
      if (!node) closeDrawer(false);
      else if (geometryChanged || peopleChanged || playerChanged || next.pending_todos !== previous?.pending_todos
        || next.world_state?.global_weather !== previous?.world_state?.global_weather) renderDetails(node);
      if (node && eventsTick !== next.world_state?.tick_count) readEvents(true);
    }
    updateTools();
  }

  function acceptDrag(event) {
    return Array.from(event.dataTransfer?.types ?? []).includes("Files");
  }

  listen(dom.root, "click", click);
  listen(dom.root, "submit", submitForm);
  listen(dom.root, "keydown", (event) => {
    if (event.key === "Escape" && drawerMode) {
      event.preventDefault();
      closeDrawer();
    }
    if (event.target !== dom.stage) return;
    if (event.key === "+" || event.key === "=") zoomBy(1.25);
    else if (event.key === "-") zoomBy(.8);
    else if (event.key === "Home") resetCamera();
    else if (event.key === "ArrowLeft") camera.x += 36;
    else if (event.key === "ArrowRight") camera.x -= 36;
    else if (event.key === "ArrowUp") camera.y += 36;
    else if (event.key === "ArrowDown") camera.y -= 36;
    else return;
    event.preventDefault();
    scheduleFrame();
  });
  listen(dom.stage, "pointerdown", startPointer);
  listen(window, "pointermove", movePointer);
  listen(window, "pointerup", endPointer);
  listen(window, "pointercancel", endPointer);
  listen(dom.stage, "lostpointercapture", (event) => {
    if (gesture?.id === event.pointerId) cancelGesture();
  });
  listen(dom.stage, "wheel", (event) => {
    event.preventDefault();
    if (!gesture && event.deltaY) zoomBy(event.deltaY > 0 ? .9 : 1 / .9, event.clientX, event.clientY);
  }, { passive: false });
  listen(dom.file, "change", () => {
    uploadImage(dom.file.files?.[0], uploadRegion);
    dom.file.value = "";
  });
  listen(dom.root, "dragenter", (event) => {
    if (!acceptDrag(event)) return;
    event.preventDefault();
    dropDepth += 1;
    dom.stage.classList.add("is-drop-target");
  });
  listen(dom.root, "dragover", (event) => {
    if (!acceptDrag(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  });
  listen(dom.root, "dragleave", () => {
    if (dropDepth > 0) dropDepth -= 1;
    if (!dropDepth) dom.stage.classList.remove("is-drop-target");
  });
  listen(dom.root, "drop", (event) => {
    if (!acceptDrag(event)) return;
    event.preventDefault();
    dropDepth = 0;
    dom.stage.classList.remove("is-drop-target");
    if (event.dataTransfer.files.length !== 1) {
      toast.warning("一次只能上传一张底图");
      return;
    }
    uploadImage(event.dataTransfer.files[0], regionId);
  });
  listen(mobile, "change", syncDrawerSurface);

  updateHint();
  render(store.getState());
  resetCamera();
  const observer = new ResizeObserver(() => {
    if (live()) drawPortraits();
  });
  observer.observe(dom.world);
  const unsubscribe = store.subscribe(render);
  const dispose = () => {
    if (signal.aborted) return;
    controller.abort();
    unsubscribe();
    observer.disconnect();
    cancelGesture();
    if (frame) cancelAnimationFrame(frame);
    if (dom.drawer.matches(":popover-open")) dom.drawer.hidePopover();
    scene.clear();
    resetPortraits();
    dom.root.remove();
  };
  listen(utils.signal, "abort", dispose, { once: true });
  return dispose;
}

export async function mount(container, context) {
  await unmount();
  if (context.utils.signal.aborted) return;
  const style = element("style");
  style.dataset.panelStyle = "map";
  style.textContent = styles;
  document.head.append(style);
  const dispose = createMap(container, context);
  active = () => {
    dispose();
    style.remove();
  };
}

export async function unmount() {
  active?.();
  active = undefined;
}
