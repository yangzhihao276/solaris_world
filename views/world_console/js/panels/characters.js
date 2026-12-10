/**
 * 角色控制台只依赖外壳提供的 DTO、请求和资源作用域。
 * 表单节点只在切换编辑对象或保存成功后替换，状态轮询和业务拒绝均保留输入。
 */
import { BOT_UID_HELP, parseBotUid } from "../bot_uid.js";

const ROUTES = {
  upload: "console/assets/upload",
  character: "console/mod/world_packs/character/save",
  relation: "console/mod/world_packs/relation/save",
  todos: "console/mod/chat_bridge/todos",
  todo: "console/mod/chat_bridge/todo/save",
  diaries: "console/mod/director/diaries",
};
const TIERS = { main: "主角色", resident: "常驻", cameo: "偶遇", dormant: "暂离休眠" };
const STAGES = { stranger: "陌生", acquaintance: "相识", trusted: "信任", close: "亲近", bonded: "羁绊" };
const STATUSES = { pending: "待完成", completed: "已完成", cancelled: "已取消" };
const HALOS = { none: "无光环", subtle_reactive: "银绯微光 · 随状态显现", always: "常亮光环" };
const IMAGE_EXTENSIONS = { "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp" };
const KEY_MASK = "***已配置***";
const PAGE_SIZE = 5;
const DAY_MS = 86400000;
let currentPanel;

const CSS_TEXT = `
.panel-characters { display: grid; gap: var(--space-2); overflow-wrap: anywhere; }
.panel-characters .character-layout {
  display: grid;
  grid-template-columns: minmax(0, 248px) minmax(0, 1fr);
  align-items: start;
  gap: var(--space-2);
}
.panel-characters :is(.character-card, .character-block) { padding: clamp(16px, 2vw, 24px); }
.panel-characters .character-card {
  background: linear-gradient(155deg, var(--surface), var(--surface-solid));
  box-shadow: inset 0 0 0 3px color-mix(in srgb, var(--surface-solid) 52%, transparent);
}
.panel-characters .character-heading, .panel-characters .character-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
}
.panel-characters .character-stack { display: grid; gap: var(--space-2); align-content: start; }
.panel-characters .character-compact { display: grid; gap: var(--space-1); align-content: start; }
.panel-characters .character-actions { justify-content: flex-end; }
.panel-characters .character-menu { display: grid; gap: var(--space-1); }
.panel-characters .character-name { font: 500 clamp(24px, 4vw, 38px)/1.2 var(--font-serif); }
.panel-characters .character-identity { display: flex; align-items: center; gap: var(--space-2); }
.panel-characters .character-tabs { justify-content: start; }
.panel-characters .character-choice {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: var(--space-1);
  align-items: center;
  text-align: start;
  white-space: normal;
  width: 100%;
  padding: var(--space-1);
  border-radius: var(--radius-md);
  border-color: var(--line-subtle);
  background: var(--surface-solid);
}
.panel-characters .character-choice[aria-current="true"],
.panel-characters .character-tabs [aria-pressed="true"] {
  border-color: var(--inset-line);
  background: var(--selected-bg);
  color: var(--selected-text);
  box-shadow: inset 0 0 0 2px var(--selected-bg), inset 0 0 0 3px var(--line-subtle);
}
.panel-characters .character-choice strong, .panel-characters .choice-copy > span:not(.badge) { display: block; }
.panel-characters .choice-copy > span, .panel-characters .character-meta { font-size: .86em; }
.panel-characters .character-tier[data-tier="dormant"] { background: var(--surface-raised); color: var(--text-muted); }
.panel-characters .character-avatar {
  --avatar-size: 40px;
  position: relative;
  isolation: isolate;
  display: grid;
  place-items: center;
  width: var(--avatar-size);
  height: var(--avatar-size);
  flex: 0 0 var(--avatar-size);
  border: var(--hairline) solid var(--inset-line);
  border-radius: var(--radius-sm);
  background: var(--surface-raised);
  color: var(--accent);
  font: 600 1.15em var(--font-serif);
}
.panel-characters .avatar-large { --avatar-size: 72px; border-radius: var(--radius-md); font-size: 1.55em; }
.panel-characters .character-avatar img { position: absolute; width: 100%; height: 100%; object-fit: cover; border-radius: inherit; }
.panel-characters .character-avatar[data-halo]::after {
  content: "";
  position: absolute;
  z-index: 1;
  inset: 0;
  pointer-events: none;
  border-radius: inherit;
  box-shadow: inset 0 2px 3px #f4f8ffed, inset 0 -2px 4px #db597fee;
}
.panel-characters .character-avatar[data-halo="subtle_reactive"]::after {
  animation: characters-halo 2400ms var(--ease-out-expo) alternate infinite;
}
@keyframes characters-halo {
  from { opacity: .56; transform: scale(.97); }
  to { opacity: 1; transform: scale(1); }
}
.panel-characters .character-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-2); }
.panel-characters .character-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-2); }
.panel-characters .character-meter[role="progressbar"] { height: 6px; border-radius: 999px; overflow: hidden; background: var(--surface-raised); }
.panel-characters .character-meter > span { display: block; height: 100%; border-radius: inherit; background: var(--signal); }
.panel-characters .character-meter[data-low] > span { background: var(--danger-solid); }
.panel-characters .character-error, .panel-characters .character-risk { color: var(--danger); }
.panel-characters .character-field { display: grid; align-content: start; gap: 4px; }
.panel-characters .character-field > .control { width: 100%; border-radius: var(--radius-sm); }
.panel-characters textarea { resize: vertical; }
.panel-characters .character-full { grid-column: 1 / -1; }
.panel-characters .character-entry {
  border: var(--hairline) solid var(--line-subtle);
  border-radius: var(--radius-md);
  background: var(--surface-solid);
  padding: var(--space-2);
  margin: 0;
}
.panel-characters fieldset.character-stack { border: 0; padding: 0; margin: 0; }
.panel-characters .character-tags { display: flex; flex-wrap: wrap; gap: var(--space-1); }
.panel-characters .character-tags > .badge { white-space: normal; }
.panel-characters .character-fields-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: end; gap: var(--space-1); }
.panel-characters .character-outfit { grid-template-columns: minmax(0, 1fr) minmax(0, 1.35fr) auto; }
.panel-characters .character-toggles { display: flex; gap: var(--space-1) var(--space-2); flex-wrap: wrap; align-items: center; }
.panel-characters .character-copy { white-space: pre-wrap; overflow-wrap: anywhere; }
.panel-characters .character-upload { position: relative; }
.panel-characters .character-upload[data-dragging] { outline: 2px dashed var(--focus); outline-offset: -2px; }
.panel-characters .drawer {
  margin: 0;
  color: var(--text);
  max-width: 100%;
  max-height: calc(100dvh - var(--space-4));
  overflow-wrap: anywhere;
  overflow-x: hidden;
  overscroll-behavior: contain;
  box-shadow: var(--shadow);
}
.panel-characters .diary-entry {
  background: linear-gradient(180deg, var(--surface-solid), var(--surface-raised));
  border-inline-start: 2px solid var(--inset-line);
  padding: var(--space-2);
}
.panel-characters .diary-date { font: 500 clamp(22px, 4vw, 32px)/1.25 var(--font-serif); color: var(--accent); }
.panel-characters .diary-pagination { justify-content: center; }
@media (max-width: 890px) {
  .panel-characters .character-layout { grid-template-columns: minmax(0, 1fr); }
  .panel-characters .character-menu { grid-template-columns: repeat(auto-fit, minmax(min(150px, 100%), 1fr)); }
}
@media (max-width: 520px) {
  .panel-characters :is(.character-grid, .character-metrics, .character-outfit) { grid-template-columns: minmax(0, 1fr); }
  .panel-characters .character-menu { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .panel-characters .character-choice { grid-template-columns: minmax(0, 1fr); align-content: start; }
  .panel-characters .character-outfit button { justify-self: end; }
  .panel-characters .diary-pagination { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .panel-characters .diary-pagination output { grid-column: 1 / -1; grid-row: 1; text-align: center; }
}
@media (max-width: 680px) {
  .panel-characters .drawer { max-height: 82dvh; }
}
@media (prefers-reduced-motion: reduce) {
  .panel-characters .character-avatar[data-halo]::after { animation: none; }
}
`;

// 后端内容、表单值和错误提示一律写入文本节点或原生控件。
function el(tag, classes = "", text = "") {
  const node = document.createElement(tag);
  node.className = classes;
  node.textContent = text;
  return node;
}

function button(label, handler, primary = false) {
  const node = el("button", primary ? "control primary-button" : "control", label);
  node.type = "button";
  if (handler) node.addEventListener("click", handler);
  return node;
}

function select(options, label) {
  const node = el("select", "control");
  node.setAttribute("aria-label", label);
  setOptions(node, options);
  return node;
}

function setOptions(node, options, value) {
  node.replaceChildren(...options.map(([id, label]) => new Option(label, id)));
  if (value !== undefined) node.value = value;
}

function choice(options, value, label) {
  const items = Object.entries(options);
  if (value && !Object.hasOwn(options, value)) items.push([value, value]);
  const node = select(items, label);
  if (value) node.value = value;
  return node;
}

function field(label, control, full = false) {
  const node = el("label", full ? "character-field character-full" : "character-field");
  node.append(el("span", "", label), control);
  return node;
}

function input(name, value = "", type = "text") {
  const node = el(type === "textarea" ? "textarea" : "input", "control");
  if (type === "textarea") node.rows = 3;
  else node.type = type;
  node.name = name;
  node.value = value ?? "";
  return node;
}

function checkbox(label, checked) {
  const node = el("label");
  const control = document.createElement("input");
  control.type = "checkbox";
  control.checked = checked;
  node.append(control, document.createTextNode(label));
  return { node, control };
}

function notice() {
  const node = el("p", "character-error");
  node.setAttribute("role", "alert");
  node.hidden = true;
  return node;
}

function showNotice(node, message = "") {
  node.textContent = message;
  node.hidden = !message;
}

function metric(label, score, threshold = 0) {
  const value = Number.isFinite(score) ? Math.min(100, Math.max(0, score)) : null;
  const low = value !== null && value < threshold;
  const heading = el("div", "character-row");
  heading.append(el("span", "", label), el("span", "numerals", value === null ? "—" : `${value} / 100`));
  if (low) heading.append(el("span", "badge character-risk", "低值风险"));
  const track = el("div", "character-meter");
  track.setAttribute("role", "progressbar");
  track.setAttribute("aria-label", label);
  track.setAttribute("aria-valuemin", "0");
  track.setAttribute("aria-valuemax", "100");
  if (value !== null) track.setAttribute("aria-valuenow", value);
  if (low) track.dataset.low = "";
  const fill = el("span");
  fill.style.width = `${value ?? 0}%`;
  track.append(fill);
  const component = el("div", "character-compact");
  component.append(heading, track);
  return component;
}

function changed(values, original) {
  return Object.fromEntries(Object.entries(values)
    .filter(([name, value]) => JSON.stringify(value) !== JSON.stringify(original[name])));
}

function section(title) {
  const root = el("section", "panel-card character-card character-stack");
  const heading = el("header", "character-heading");
  heading.append(el("h2", "", title));
  root.append(heading);
  return { root, heading };
}

function bindingIdentity(binding, previous) {
  return binding.channel_type === previous.channel_type
    && (binding.bound_session_umo
      ? binding.bound_session_umo === previous.bound_session_umo
      : !previous.bound_session_umo && binding.bot_uid === previous.bot_uid && binding.target_id === previous.target_id);
}

function fileBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => resolve(String(reader.result).split(",", 2)[1]), { once: true });
    reader.addEventListener("error", () => reject(reader.error), { once: true });
    reader.readAsDataURL(file);
  });
}

function installStyle() {
  const existing = document.head.querySelector('style[data-panel-style="characters"]');
  if (existing) return existing;
  const style = el("style", "", CSS_TEXT);
  style.dataset.panelStyle = "characters";
  document.head.append(style);
  return style;
}

/** 单次 mount 持有自己的节点、编辑器、资源槽位和请求序号。 */
export async function mount(container, { api, store, toast, utils }) {
  await unmount();
  if (utils.signal.aborted) return;
  const controller = new AbortController();
  const live = () => !controller.signal.aborted && !utils.signal.aborted;
  const style = installStyle();
  const root = el("div", "panel-characters");
  const layout = el("div", "character-layout");
  const roster = section("角色名录");
  const rosterList = el("div", "character-menu");
  const tierFilter = select([["", "全部层级"], ...Object.entries(TIERS)], "筛选活跃层级");
  roster.heading.append(tierFilter);
  roster.root.append(rosterList);
  const work = el("div", "character-stack");
  const summary = el("div", "panel-card character-card character-stack character-upload");
  const tabs = el("nav", "character-row character-tabs");
  tabs.setAttribute("aria-label", "角色工作区");
  const profile = el("div", "character-stack");
  const relations = section("有向关系网");
  const todos = section("约定待办");
  work.append(summary, tabs, profile, relations.root, todos.root);
  layout.append(roster.root, work);
  root.append(layout);
  container.replaceChildren(root);

  let state = store.getState();
  let selectedId = "";
  let selectionVersion = 0;
  let profileEditor;
  let relationEditor;
  let todoEditor;
  let view = "profile";
  let todoSequence = 0;
  let diarySequence = 0;
  let loadedCharacterId = "";
  let diaryOpen = false;
  let diaryTrigger;
  let todoItems = [];
  let todoIssue = "";
  let todoTotal = 0;
  let todoLoading = false;
  let chatDisabled = false;
  let busyTodo = false;
  let bootstrapQueue = Promise.resolve();
  const locks = new Map();
  const savingCharacters = new Set();
  const avatarSlots = new Map();

  const character = (id = selectedId) => state.characters.find((entry) => entry.id === id);
  const locationFor = (entry) => state.locations.find(({ id }) => id === entry.current_location_id);
  const nameFor = (id) => id === "player" ? `${state.player_profile?.name || "玩家"}（玩家）` : character(id)?.name || id;
  const castOptions = () => state.characters.filter(({ id }) => id !== "player").map(({ id, name }) => [id, name || id]);
  const lockKey = (id) => {
    if (!locks.has(id)) locks.set(id, Symbol("角色保存"));
    return locks.get(id);
  };
  const errorOf = (error) => api.normalizeBridgeError(error);

  function syncBootstrap() {
    // 返回的写入结果已并入共享状态，刷新失败单独提示，避免把已存操作误报为失败。
    bootstrapQueue = bootstrapQueue.then(() => store.bootstrap()).catch(() => {
      if (live()) toast.warning("已保存，世界数据刷新失败，请稍后重试");
    });
    return bootstrapQueue;
  }

  function publishCharacter(saved) {
    if (!saved) return;
    store.setState((snapshot) => ({
      characters: snapshot.characters.map((entry) => entry.id === saved.id ? saved : entry),
    }));
  }

  function avatar(key, entry, large = false) {
    const node = el("span", large ? "character-avatar avatar-large" : "character-avatar");
    node.setAttribute("aria-hidden", "true");
    const fallback = el("span", "", Array.from(entry.name?.trim() || "◇")[0]);
    const image = el("img");
    image.alt = "";
    image.hidden = true;
    image.referrerPolicy = "no-referrer";
    node.append(fallback, image);
    const local = locationFor(entry);
    const reactive = entry.visual?.halo_mode === "subtle_reactive";
    // 光环独立于选中态，只由视觉配置和低共鸣、情绪波动标记或高危环境触发。
    const unstable = (Number.isFinite(entry.resonance_stability) && entry.resonance_stability < 70)
      || entry.ext?.mood_volatile === true || local?.danger_level >= 4 || local?.tacet_anomaly === true;
    if (reactive && unstable) node.dataset.halo = "subtle_reactive";
    if (entry.visual?.halo_mode === "always") node.dataset.halo = "always";

    const request = utils.assets.set(key, entry.visual?.avatar_url ?? "");
    // 同一 URL 可复用租约。节点标识另外检查重绘时仍使用同一个 Promise 的情况。
    avatarSlots.set(key, node);
    const isCurrent = () => live() && avatarSlots.get(key) === node && utils.assets.isCurrent(key, request);
    image.addEventListener("load", () => {
      if (!isCurrent()) return;
      image.hidden = false;
      fallback.hidden = true;
    });
    image.addEventListener("error", () => {
      if (!isCurrent()) return;
      image.hidden = true;
      fallback.hidden = false;
      image.removeAttribute("src");
    });
    void request.then((url) => {
      if (url && isCurrent()) image.src = url;
    });
    return node;
  }

  function releaseAvatar(key) {
    avatarSlots.delete(key);
    utils.assets.release(key);
  }

  function renderRoster() {
    const active = document.activeElement?.dataset.characterId;
    const visible = state.characters.filter((entry) => !tierFilter.value || entry.active_tier === tierFilter.value);
    const visibleSlots = new Set(visible.map(({ id }) => "roster:" + id));
    for (const key of avatarSlots.keys()) {
      if (key.startsWith("roster:") && !visibleSlots.has(key)) releaseAvatar(key);
    }
    const items = visible.map((entry) => {
      const row = button("", () => selectCharacter(entry.id));
      row.classList.add("character-choice");
      row.dataset.characterId = entry.id;
      if (entry.id === selectedId) row.setAttribute("aria-current", "true");
      const copy = el("span", "choice-copy");
      const tier = el("span", "badge character-tier", TIERS[entry.active_tier] ?? entry.active_tier ?? "未分层");
      tier.dataset.tier = entry.active_tier ?? "";
      const pending = state.pending_todos.filter(({ character_id }) => character_id === entry.id).length;
      const bound = entry.channel_bindings?.filter(({ enabled }) => enabled).length ?? 0;
      const status = [pending ? `${pending} 项待办` : "无待办", bound ? `${bound} 项绑定` : "未绑定"];
      copy.append(el("strong", "", entry.name), tier,
        el("span", "muted", [entry.mood, locationFor(entry)?.name || entry.current_location_id].filter(Boolean).join(" · ")),
        el("span", "muted numerals", status.join(" · ")));
      row.append(avatar("roster:" + entry.id, entry), copy);
      return row;
    });
    rosterList.replaceChildren(...(items.length ? items : [el("p", "muted", "此层级暂无角色")]));
    if (active) items.find((node) => node.dataset.characterId === active)?.focus({ preventScroll: true });
  }

  function renderSummary() {
    const entry = character();
    if (!entry) {
      releaseAvatar("selected");
      summary.replaceChildren(el("h1", "character-name", "暂无角色档案"));
      return;
    }
    const heading = el("div", "character-heading");
    const identity = el("div", "character-identity");
    const copy = el("div", "character-compact");
    copy.append(el("h1", "character-name", entry.name),
      el("p", "muted", [entry.title, locationFor(entry)?.name || entry.current_location_id].filter(Boolean).join(" · ")));
    identity.append(avatar("selected", entry, true), copy);
    const actions = el("div", "character-row");
    const upload = button("上传头像");
    const chooser = input("avatar", "", "file");
    chooser.hidden = true;
    chooser.accept = Object.keys(IMAGE_EXTENSIONS).join(",");
    upload.title = "可拖入 PNG、JPEG 或 WebP" + (state.max_upload_bytes ? `，最大 ${state.max_upload_bytes / 1048576} MiB` : "");
    upload.addEventListener("click", () => chooser.click());
    chooser.addEventListener("change", () => {
      const file = chooser.files[0];
      chooser.value = "";
      if (file) void uploadAvatar(entry.id, file, upload);
    });
    const diariesButton = button("偷看私密日记", () => openDiary(diariesButton));
    diariesButton.setAttribute("aria-expanded", String(diaryOpen));
    diariesButton.setAttribute("aria-controls", "character-diary");
    if (diaryOpen) diaryTrigger = diariesButton;
    actions.append(chooser, upload, diariesButton);
    heading.append(identity, actions);
    const metrics = el("div", "character-metrics");
    metrics.append(metric("心情", entry.mood_score, 30), metric("精力", entry.energy, 30),
      metric("共鸣稳定度", entry.resonance_stability, 70));
    summary.replaceChildren(heading, metrics);
  }

  async function uploadAvatar(id, file, control) {
    if (!live() || id !== selectedId) return;
    const extension = IMAGE_EXTENSIONS[file.type];
    if (!extension || !file.size || (state.max_upload_bytes && file.size > state.max_upload_bytes)) {
      toast.error("请选择 PNG、JPEG 或 WebP 图片" + (state.max_upload_bytes ? `，最大 ${state.max_upload_bytes / 1048576} MiB` : ""));
      return;
    }
    if (savingCharacters.has(id)) {
      toast.info("当前角色正在保存，请稍候");
      return;
    }
    const version = selectionVersion;
    const isCurrent = () => live() && id === selectedId && version === selectionVersion;
    savingCharacters.add(id);
    await utils.withLock(lockKey(id), async () => {
      try {
        const data_base64 = await fileBase64(file);
        if (!isCurrent()) return;
        const { asset_url } = await api.apiPost(ROUTES.upload, {
          filename: `avatar.${extension}`, mime_type: file.type, data_base64,
        });
        if (!isCurrent()) return;
        const { character: saved } = await api.apiPost(ROUTES.character, { id, visual: { avatar_url: asset_url } });
        publishCharacter(saved);
        if (live()) toast.success("头像已保存");
        await syncBootstrap();
      } catch (error) {
        const failure = await errorOf(error);
        if (isCurrent()) toast.error(failure.message);
      } finally {
        savingCharacters.delete(id);
      }
    }, control);
  }

  function acceptsDrop(event) {
    return event.dataTransfer?.types.includes("Files");
  }

  summary.addEventListener("dragover", (event) => {
    if (!character() || !acceptsDrop(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    summary.dataset.dragging = "";
  });
  summary.addEventListener("dragleave", (event) => {
    if (!summary.contains(event.relatedTarget)) delete summary.dataset.dragging;
  });
  summary.addEventListener("drop", (event) => {
    delete summary.dataset.dragging;
    if (!acceptsDrop(event)) return;
    event.preventDefault();
    const [file] = event.dataTransfer.files;
    if (file && selectedId) void uploadAvatar(selectedId, file, null);
  });

  function renderProfile(entry) {
    profileEditor = undefined;
    profile.replaceChildren();
    if (!entry) return;
    const visual = entry.visual ?? {};
    const form = el("form", "character-stack");
    const controls = el("fieldset", "character-stack");
    const editor = { id: entry.id, dirty: false, form };
    profileEditor = editor;
    const details = section("档案与近况");
    const grid = el("div", "character-grid");
    const basic = {};
    function addBasic(name, label, control = input(name, entry[name])) {
      basic[name] = control;
      grid.append(field(label, control, control.tagName === "TEXTAREA"));
    }
    addBasic("name", "姓名");
    basic.name.required = true;
    addBasic("title", "称号");
    addBasic("active_tier", "活跃层级", choice(TIERS, entry.active_tier, "活跃层级"));
    const locations = state.locations.map(({ id, name }) => [id, name]);
    if (!locations.some(([id]) => id === entry.current_location_id)) {
      locations.unshift([entry.current_location_id || "", entry.current_location_id || "请选择地点"]);
    }
    const spot = select(locations, "当前位置");
    spot.value = entry.current_location_id || "";
    addBasic("current_location_id", "当前位置", spot);
    addBasic("mood", "当前心情");
    addBasic("current_activity", "当前活动");
    for (const [name, label] of [
      ["personality", "角色人设"], ["short_term_goal", "短期目标"], ["aftermath_hook", "余韵钩子"],
    ]) addBasic(name, label, input(name, entry[name], "textarea"));
    details.root.append(grid);

    const knowledge = section("认知词墙");
    const wordList = el("div", "character-compact");
    function addWord(value = "", focus = false) {
      const row = el("div", "character-fields-row");
      const word = input("world_knowledge", value);
      row.append(field("认知词", word), button("移除", () => { row.remove(); editor.dirty = true; }));
      wordList.append(row);
      if (focus) word.focus();
    }
    for (const word of entry.world_knowledge ?? []) addWord(word);
    knowledge.heading.append(button("新增认知词", () => { addWord("", true); editor.dirty = true; }));
    knowledge.root.append(wordList);

    const wardrobe = section("视觉与衣橱");
    const wardrobeGrid = el("div", "character-grid");
    const visualFields = {
      danbooru_name_hint: input("danbooru_name_hint", visual.danbooru_name_hint),
      danbooru_tag: input("danbooru_tag", visual.danbooru_tag),
      halo_mode: choice(HALOS, visual.halo_mode ?? "none", "光环模式"),
      default_outfit: input("default_outfit", visual.default_outfit, "textarea"),
      current_outfit: input("current_outfit", visual.current_outfit, "textarea"),
    };
    for (const [key, label] of [
      ["danbooru_name_hint", "Danbooru 检索名"], ["danbooru_tag", "Danbooru 标签"], ["halo_mode", "光环模式"],
      ["default_outfit", "默认穿搭"], ["current_outfit", "当前穿搭"],
    ]) wardrobeGrid.append(field(label, visualFields[key]));
    const outfitRows = el("div", "character-compact");
    const outfits = [];
    function addOutfit(key = "", value = "", focus = false) {
      const row = el("div", "character-fields-row character-outfit");
      const name = input("outfit_name", key);
      const copy = input("outfit_description", value);
      const actions = el("div", "character-tags");
      const record = { name, copy };
      actions.append(button("换上", () => {
        visualFields.current_outfit.value = copy.value;
        editor.dirty = true;
      }), button("移除", () => {
        outfits.splice(outfits.indexOf(record), 1);
        row.remove();
        editor.dirty = true;
      }));
      row.append(field("衣橱名称", name), field("穿搭描述", copy), actions);
      outfitRows.append(row);
      outfits.push(record);
      if (focus) name.focus();
    }
    Object.entries(visual.wardrobe ?? {}).forEach(([name, copy]) => addOutfit(name, copy));
    wardrobe.heading.append(button("新增穿搭", () => { addOutfit("", "", true); editor.dirty = true; }));
    wardrobe.root.append(wardrobeGrid, outfitRows);

    const bindings = section("角色通道绑定");
    const bindingNotice = notice();
    const bindingRows = el("div", "character-stack");
    const rows = [];
    const originals = entry.channel_bindings ?? [];
    const channelChoices = (type) => {
      const channels = new Map([["vocechat_dm", "VoceChat 私聊"]]);
      for (const item of state.manifest?.channels ?? []) channels.set(item.channel_type, item.label);
      for (const item of state.available_sessions) {
        if (!channels.has(item.channel_type)) channels.set(item.channel_type, item.channel_type);
      }
      if (!channels.has(type)) channels.set(type, type);
      return [...channels];
    };

    function addBinding(old = {}, focus = false) {
      const row = el("fieldset", "character-entry character-grid");
      row.append(el("legend", "", "通道绑定"));
      const type = select(channelChoices(old.channel_type || "vocechat_dm"), "通道类型");
      type.value = old.channel_type || "vocechat_dm";
      const session = select([], "AstrBot 会话");
      const uid = input("bot_uid", old.bot_uid);
      uid.inputMode = "numeric";
      const target = input("target_id", old.target_id);
      const enabled = checkbox("启用", old.enabled ?? true);
      const primary = checkbox("设为主绑定", old.is_primary ?? false);
      const persona = choice({ takeover: "全权接管角色人设", append: "仅追加世界状态卡" },
        old.persona_mode ?? "takeover", "对话人设模式");
      const key = input("api_key", "", "password");
      key.autocomplete = "new-password";
      key.placeholder = old.api_key === KEY_MASK ? KEY_MASK : "未配置";
      const record = { type, session, uid, target, enabled: enabled.control, primary: primary.control, persona, key, old };
      rows.push(record);
      function updateSessions(value) {
        const options = [["", "不选择会话"]];
        for (const item of state.available_sessions.filter((item) => item.channel_type === type.value)) {
          const owner = item.bound_character_id;
          const suffix = owner && owner !== entry.id ? ` · 已被 ${nameFor(owner)} 占用` : owner ? " · 当前角色" : "";
          options.push([item.session_umo, (item.label || item.session_umo) + suffix]);
        }
        if (value && !options.some(([id]) => id === value)) options.push([value, value + " · 未在可用会话中"]);
        setOptions(session, options, value);
      }
      record.refresh = () => updateSessions(session.value);
      updateSessions(old.bound_session_umo || "");
      type.addEventListener("change", () => updateSessions(""));
      function choosePrimary() {
        if (!enabled.control.checked || !primary.control.checked) return;
        for (const other of rows) {
          if (other !== record && other.enabled.checked) other.primary.checked = false;
        }
      }
      enabled.control.addEventListener("change", choosePrimary);
      primary.control.addEventListener("change", choosePrimary);
      const toggles = el("div", "character-toggles character-full");
      toggles.append(enabled.node, primary.node, button("删除绑定", () => {
        rows.splice(rows.indexOf(record), 1);
        row.remove();
        editor.dirty = true;
      }));
      const uidField = field("Bot UID", uid);
      uidField.append(el("small", "muted", BOT_UID_HELP));
      row.append(field("通道类型", type), field("AstrBot 会话", session), uidField,
        field("目标 ID", target), field("对话人设模式", persona), field("API Key", key), toggles);
      bindingRows.append(row);
      if (focus) type.focus();
    }
    editor.refreshSessions = () => rows.forEach((row) => row.refresh());
    originals.forEach((binding) => addBinding(binding));
    bindings.heading.append(button("新增绑定", () => { addBinding({}, true); editor.dirty = true; }));
    bindings.root.append(el("p", "muted", "同一角色只能启用一个主绑定。已配置的密钥在原会话留空时会保留。"),
      bindingRows, bindingNotice);

    const errorLine = notice();
    const actions = el("div", "character-row character-actions");
    const save = button("✦ 保存角色档案", null, true);
    save.type = "submit";
    actions.append(save);
    controls.append(details.root, knowledge.root, wardrobe.root, bindings.root, errorLine, actions);
    form.append(controls);
    profile.append(form);
    form.addEventListener("input", () => { editor.dirty = true; });
    form.addEventListener("change", () => { editor.dirty = true; });

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      showNotice(errorLine);
      showNotice(bindingNotice);
      const outfitEntries = outfits.map(({ name, copy }) => [name.value.trim(), copy.value])
        .filter(([name, copy]) => name || copy);
      const outfitNames = outfitEntries.map(([name]) => name);
      if (outfitNames.some((name) => !name) || new Set(outfitNames).size !== outfitNames.length) {
        const message = "请给衣橱条目填写不重复的名称";
        showNotice(errorLine, message);
        toast.error(message);
        return;
      }
      const fields = Object.fromEntries(Object.entries(basic).map(([name, node]) => [name, node.value]));
      const words = [...wordList.querySelectorAll("input")].map((node) => node.value.trim()).filter(Boolean);
      const patch = changed({ ...fields, world_knowledge: words }, { ...entry, world_knowledge: entry.world_knowledge ?? [] });
      const visualPatch = changed({
        ...Object.fromEntries(Object.entries(visualFields).map(([name, node]) => [name, node.value])),
        wardrobe: Object.fromEntries(outfitEntries),
      }, { ...visual, wardrobe: visual.wardrobe ?? {} });
      if (Object.keys(visualPatch).length) patch.visual = visualPatch;

      const uids = [];
      for (const row of rows) {
        try {
          uids.push(parseBotUid(row.uid.value));
        } catch (error) {
          showNotice(bindingNotice, error.message);
          toast.error(error.message);
          row.uid.focus();
          return;
        }
      }
      const nextBindings = rows.map((row, index) => {
        const binding = {
          channel_type: row.type.value, enabled: row.enabled.checked, is_primary: row.primary.checked,
          bot_uid: uids[index], target_id: row.target.value,
          bound_session_umo: row.session.value, persona_mode: row.persona.value, ext: row.old.ext ?? {},
        };
        // 空密钥只替原身份续用掩码。换到另一会话时不沿用旧会话的密钥。
        const matches = originals.filter((previous) => bindingIdentity(binding, previous));
        binding.api_key = row.key.value || (matches.length === 1 && matches[0].api_key === KEY_MASK ? KEY_MASK : "");
        return binding;
      });
      const bindingFields = (binding) => [binding.channel_type ?? "vocechat_dm", binding.enabled ?? true,
        binding.is_primary ?? false, binding.bot_uid ?? null, binding.target_id ?? "", binding.bound_session_umo ?? "",
        binding.persona_mode ?? "takeover", binding.api_key ?? "", binding.ext ?? {}];
      if (JSON.stringify(nextBindings.map(bindingFields)) !== JSON.stringify(originals.map(bindingFields))) {
        patch.channel_bindings = nextBindings;
      }
      if (!Object.keys(patch).length) {
        toast.info("档案暂无改动");
        return;
      }
      if (savingCharacters.has(entry.id)) {
        toast.info("当前角色正在保存，请稍候");
        return;
      }
      savingCharacters.add(entry.id);
      editor.dirty = true;
      void utils.withLock(lockKey(entry.id), async () => {
        controls.disabled = true;
        try {
          const { character: saved } = await api.apiPost(ROUTES.character, { id: entry.id, ...patch });
          publishCharacter(saved);
          if (profileDrafts.get(entry.id) === editor) profileDrafts.delete(entry.id);
          if (live() && profileEditor === editor) renderProfile(character(entry.id));
          if (live()) toast.success("角色档案已保存");
          await syncBootstrap();
        } catch (error) {
          const failure = await errorOf(error);
          if (!live()) return;
          const conflict = failure.code === "SESSION_BINDING_CONFLICT"
            || (patch.channel_bindings && failure.http_status === 409 && failure.code !== "MODULE_DISABLED");
          const bindingError = conflict || failure.code === "INVALID_CHANNEL_BINDING";
          let message = failure.message;
          if (conflict) {
            const duplicate = nextBindings.find((binding, index) => binding.bound_session_umo
              && nextBindings.findIndex((other) => bindingIdentity(binding, other)) < index);
            const occupied = state.available_sessions.find((session) => session.bound_character_id
              && session.bound_character_id !== entry.id && nextBindings.some((binding) => binding.enabled
                && binding.channel_type === session.channel_type && binding.bound_session_umo === session.session_umo));
            if (duplicate) message = "同一角色的会话重复（包含停用绑定）。" + message;
            else if (occupied) message = `会话已由 ${nameFor(occupied.bound_character_id)} 启用。${message}`;
          }
          showNotice(bindingError ? bindingNotice : errorLine, message);
          toast.error(message);
        } finally {
          savingCharacters.delete(entry.id);
          controls.disabled = false;
        }
      }, save);
    });
  }

  const relationList = el("div", "table-scroll character-grid");
  const relationFormSlot = el("div");
  const newRelation = button("新增关系", () => renderRelationForm(null, true));
  relations.heading.append(newRelation);
  relations.root.append(relationList, relationFormSlot);
  const relationLock = Symbol("有向关系保存");
  let busyRelation = false;

  function renderRelations() {
    const edges = state.relations.filter(({ source_id, target_id }) => source_id !== "player" && source_id !== target_id);
    const cards = edges.map((edge) => {
      const row = el("article", "character-entry character-stack");
      const heading = el("div", "character-heading");
      const direction = `${nameFor(edge.source_id)} → ${nameFor(edge.target_id)}`;
      heading.append(el("h3", "", direction), el("span", "badge", STAGES[edge.stage] ?? edge.stage));
      const scores = el("div", "character-grid");
      scores.append(metric("好感", edge.affection), metric("信任", edge.trust));
      row.append(heading, scores);
      if (edge.tags?.length) {
        const tags = el("div", "character-tags");
        tags.append(...edge.tags.map((tag) => el("span", "badge", tag)));
        row.append(tags);
      }
      if (edge.latest_impression) row.append(el("p", "character-copy muted", edge.latest_impression));
      const edit = button("编辑关系", () => renderRelationForm(edge, true));
      edit.disabled = busyRelation;
      edit.setAttribute("aria-label", "编辑关系 " + direction);
      const actions = el("div", "character-row character-actions");
      actions.append(edit);
      row.append(actions);
      return row;
    });
    relationList.replaceChildren(...(cards.length ? cards : [el("p", "muted", "暂无有向关系")]));
  }

  function renderRelationForm(edge, focus = false) {
    const cast = castOptions();
    const form = el("form", "character-entry character-stack");
    const editor = { form };
    relationEditor = editor;
    const controls = el("fieldset", "character-stack");
    const grid = el("div", "character-grid");
    const source = select(cast, "评价发起角色");
    source.value = edge?.source_id ?? selectedId;
    if (source.selectedIndex < 0 && cast.length) source.selectedIndex = 0;
    const target = select([], "评价目标");
    function refreshTargets(value) {
      setOptions(target, [["player", nameFor("player")], ...cast.filter(([id]) => id !== source.value)], value);
      if (target.selectedIndex < 0) target.value = "player";
    }
    refreshTargets(edge?.target_id ?? "player");
    source.disabled = target.disabled = Boolean(edge);
    const stage = choice(STAGES, edge?.stage ?? "stranger", "关系阶段");
    const scoreInput = (name, value) => {
      const node = input(name, value, "number");
      node.min = "0";
      node.max = "100";
      node.step = "1";
      node.required = true;
      return node;
    };
    const affinity = scoreInput("affinity", edge?.affection ?? 0);
    const trust = scoreInput("trust", edge?.trust ?? 0);
    const tags = input("tags", edge?.tags?.join("\n") ?? "", "textarea");
    const impression = input("impression", edge?.latest_impression, "textarea");
    grid.append(field("评价发起角色", source), field("评价目标", target), field("关系阶段", stage),
      field("好感", affinity), field("信任", trust), field("标签（每行一个）", tags, true),
      field("印象", impression, true));
    function reflectExisting() {
      const found = state.relations.find(({ source_id, target_id }) => source_id === source.value && target_id === target.value);
      stage.value = found?.stage ?? "stranger";
      affinity.value = found?.affection ?? 0;
      trust.value = found?.trust ?? 0;
      tags.value = found?.tags?.join("\n") ?? "";
      impression.value = found?.latest_impression ?? "";
      form.firstElementChild.textContent = found ? "微调选定关系" : "新增有向关系";
    }
    source.addEventListener("change", () => { refreshTargets(target.value); reflectExisting(); });
    target.addEventListener("change", reflectExisting);
    const errorLine = notice();
    const actions = el("div", "character-row character-actions");
    const save = button("保存关系", null, true);
    save.type = "submit";
    actions.append(button("关闭编辑", () => { relationEditor = undefined; form.remove(); }), save);
    controls.append(grid, errorLine, actions);
    form.append(el("h3", "", edge ? "微调有向关系" : "新增有向关系"), controls);
    relationFormSlot.replaceChildren(form);
    if (!edge) reflectExisting();
    if (focus) (edge ? stage : source).focus();

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (busyRelation) return;
      showNotice(errorLine);
      const source_id = source.value;
      const target_id = target.value;
      if (!source_id || !target_id || source_id === "player" || source_id === target_id) {
        const message = "请选择角色作为评价发起方，并选择不同的评价目标";
        showNotice(errorLine, message);
        toast.error(message);
        return;
      }
      // 读 DTO 用 affection/latest_impression，写 DTO 只发送 affinity/impression。
      const fields = {
        source_id, target_id, stage: stage.value, affinity: Number(affinity.value), trust: Number(trust.value),
        tags: tags.value.split(/\r?\n/).map((tag) => tag.trim()).filter(Boolean), impression: impression.value,
      };
      busyRelation = true;
      newRelation.disabled = true;
      renderRelations();
      void utils.withLock(relationLock, async () => {
        controls.disabled = true;
        try {
          const { relation } = await api.apiPost(ROUTES.relation, fields);
          store.setState((snapshot) => ({
            relations: [...snapshot.relations.filter((item) =>
              item.source_id !== relation.source_id || item.target_id !== relation.target_id), relation],
          }));
          if (live()) {
            toast.success("关系已保存");
            if (relationEditor === editor) {
              relationEditor = undefined;
              form.remove();
            }
          }
          await syncBootstrap();
        } catch (error) {
          const failure = await errorOf(error);
          if (!live()) return;
          showNotice(errorLine, failure.message);
          toast.error(failure.message);
        } finally {
          controls.disabled = false;
          busyRelation = false;
          newRelation.disabled = false;
          if (live()) renderRelations();
        }
      }, save);
    });
  }

  const todoScope = select([["selected", "当前角色"], ["all", "全部角色"]], "待办角色范围");
  const todoFilter = select([["", "全部状态"], ...Object.entries(STATUSES)], "筛选待办状态");
  const todoNew = button("新增约定", () => renderTodoForm(null, true));
  const todoFilters = el("div", "character-row");
  todoFilters.append(todoScope, todoFilter, todoNew);
  todos.heading.append(todoFilters);
  const todoList = el("div", "character-stack");
  const todoFormSlot = el("div");
  todos.root.append(todoFormSlot, todoList);
  const todoLock = Symbol("待办写入");

  function todoDeadline(item) {
    if (!item.due_time_iso) return "";
    const due = Date.parse(item.due_time_iso);
    const now = Date.parse(state.world_state?.world_time_iso);
    if (item.status !== "pending" || !Number.isFinite(due) || !Number.isFinite(now)) return "";
    if (due < now) return "已逾期";
    return due - now <= DAY_MS ? "临期" : "";
  }

  function renderTodos() {
    todoNew.disabled = chatDisabled || !castOptions().length || busyTodo;
    todoFormSlot.hidden = chatDisabled;
    if (todoIssue || todoLoading || !todoItems.length) {
      const message = todoIssue || (todoLoading ? "正在读取约定待办…" : "此筛选范围暂无约定待办");
      const status = el("p", todoIssue && !chatDisabled ? "character-error" : "muted", message);
      status.setAttribute("role", "status");
      todoList.replaceChildren(status);
      if (todoIssue) todoList.append(button("重新读取", () => void loadTodos()));
      return;
    }
    const rows = todoItems.map((item) => {
      const row = el("article", "character-entry character-compact");
      const header = el("div", "character-heading");
      header.append(el("span", "muted", nameFor(item.character_id)));
      const badges = el("div", "character-tags");
      badges.append(el("span", "badge", STATUSES[item.status] ?? item.status));
      const deadline = todoDeadline(item);
      if (deadline) badges.append(el("span", "badge character-risk", deadline));
      header.append(badges);
      row.append(header, el("p", "character-copy", item.content));
      if (item.due_hint) row.append(el("p", "muted character-copy", item.due_hint));
      if (item.due_time_iso) {
        row.append(el("time", "muted numerals", "世界期限 " + item.due_time_iso));
        row.lastElementChild.dateTime = item.due_time_iso;
      }
      const actions = el("div", "character-row character-actions");
      const edit = button("修改待办", () => renderTodoForm(item, true));
      edit.disabled = busyTodo;
      actions.append(edit);
      if (item.status === "pending") {
        for (const [action, label] of [["complete", "完成"], ["cancel", "取消约定"]]) {
          const control = button(label, () => void writeTodo({ action, id: item.id }, control, item.content));
          control.disabled = busyTodo;
          actions.append(control);
        }
      }
      row.append(actions);
      return row;
    });
    todoList.replaceChildren(el("p", "muted numerals", `共 ${todoTotal} 项约定`), ...rows);
  }

  async function loadTodos() {
    const sequence = ++todoSequence;
    const params = {};
    if (todoScope.value === "selected" && selectedId) params.character_id = selectedId;
    if (todoFilter.value) params.status = todoFilter.value;
    todoLoading = true;
    todoIssue = "";
    renderTodos();
    try {
      const result = await api.apiGet(ROUTES.todos, params);
      if (!live() || sequence !== todoSequence) return;
      todoItems = result.items;
      todoTotal = result.total;
      chatDisabled = false;
    } catch (error) {
      const failure = await errorOf(error);
      if (!live() || sequence !== todoSequence) return;
      chatDisabled = failure.code === "MODULE_DISABLED";
      todoIssue = chatDisabled ? "对话桥接卡带已停用。启用后可查看和管理约定待办。" : failure.message;
    } finally {
      if (live() && sequence === todoSequence) {
        todoLoading = false;
        renderTodos();
      }
    }
  }

  function renderTodoForm(item, focus = false) {
    const form = el("form", "character-entry character-stack");
    const controls = el("fieldset", "character-stack");
    const options = castOptions();
    const owner = select(options, "约定角色");
    owner.value = item?.character_id ?? selectedId;
    if (owner.selectedIndex < 0 && options.length) owner.selectedIndex = 0;
    const content = input("content", item?.content, "textarea");
    const hint = input("due_hint", item?.due_hint);
    const due = input("due_time_iso", item?.due_time_iso);
    due.placeholder = "2026-12-03T19:00:00+08:00";
    const status = choice(STATUSES, item?.status ?? "pending", "待办状态");
    const fields = el("div", "character-grid");
    fields.append(field("约定角色", owner), field("期限提示", hint),
      field("世界期限（含时区，留空清除）", due, true), field("约定内容", content, true));
    if (item) fields.append(field("待办状态", status));
    const errorLine = notice();
    const actions = el("div", "character-row character-actions");
    const save = button(item ? "保存修改" : "创建约定", null, true);
    save.type = "submit";
    const editor = { form, controls, errorLine };
    todoEditor = editor;
    actions.append(button("关闭编辑", () => {
      form.remove();
      todoEditor = undefined;
      todoNew.focus();
    }), save);
    controls.append(fields, errorLine, actions);
    form.append(el("h3", "", item ? "修改待办" : "新增约定"), controls);
    todoFormSlot.replaceChildren(form);
    if (focus) content.focus();

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      showNotice(errorLine);
      const values = {
        character_id: owner.value, content: content.value.trim(), due_hint: hint.value,
        due_time_iso: due.value.trim() || null,
      };
      let payload = { action: "create", character_id: values.character_id, content: values.content };
      if (item) {
        const patch = changed({ ...values, status: status.value }, item);
        if (!Object.keys(patch).length) {
          toast.info("待办暂无改动");
          return;
        }
        payload = { action: "update", id: item.id, ...patch };
      } else {
        if (values.due_hint) payload.due_hint = values.due_hint;
        if (values.due_time_iso) payload.due_time_iso = values.due_time_iso;
      }
      void writeTodo(payload, save, values.content, editor);
    });
  }

  async function writeTodo(payload, control, content, editor) {
    if (busyTodo || chatDisabled) return;
    busyTodo = true;
    if (editor) editor.controls.disabled = true;
    renderTodos();
    const label = { create: "创建约定", update: "保存修改", complete: "完成待办", cancel: "取消约定" }[payload.action];
    await utils.withLock(todoLock, async () => {
      try {
        const accepted = await utils.confirmAction(content || "确认提交本次待办操作？",
          { title: label, confirmLabel: label });
        if (!accepted || !live()) return;
        const { todo } = await api.apiPost(ROUTES.todo, payload);
        store.setState((snapshot) => {
          const pending_todos = snapshot.pending_todos.filter(({ id }) => id !== todo.id);
          if (todo.status === "pending") pending_todos.unshift(todo);
          return { pending_todos, badges: { ...snapshot.badges, pending_todos: pending_todos.length } };
        });
        if (live()) {
          if (editor && todoEditor === editor) {
            todoEditor = undefined;
            editor.form.remove();
          }
          toast.success("约定待办已更新");
        }
        await Promise.all([syncBootstrap(), live() ? loadTodos() : undefined]);
      } catch (error) {
        const failure = await errorOf(error);
        if (!live()) return;
        if (failure.code === "MODULE_DISABLED") {
          chatDisabled = true;
          todoIssue = "对话桥接卡带已停用。启用后可继续管理约定待办。";
        }
        if (editor && todoEditor === editor) showNotice(editor.errorLine, failure.message);
        toast.error(failure.message);
      } finally {
        busyTodo = false;
        if (editor) editor.controls.disabled = false;
        if (live()) renderTodos();
      }
    }, control);
  }

  const drawer = el("section", "drawer panel-card character-stack");
  drawer.id = "character-diary";
  // 非模态 top layer 绕开外壳面板的 transform，桌面上可在抽屉开启时继续切换名录。
  drawer.setAttribute("popover", "manual");
  drawer.setAttribute("role", "dialog");
  drawer.setAttribute("aria-labelledby", "character-diary-title");
  const diaryHead = el("header", "character-heading");
  const diaryTitle = el("h2", "", "私密日记");
  diaryTitle.id = "character-diary-title";
  const diaryClose = button("关闭", () => closeDiary());
  diaryClose.setAttribute("aria-label", "关闭私密日记");
  diaryHead.append(diaryTitle, diaryClose);
  const diaryBody = el("div", "character-stack");
  const diaryNav = el("nav", "character-row diary-pagination");
  diaryNav.setAttribute("aria-label", "日记分页");
  const diaryCounter = el("output", "numerals muted");
  diaryCounter.tabIndex = -1;
  let diaryPage = 1;
  let diaryLastPage = 1;
  const diaryFirst = button("首页", () => void loadDiary(1));
  const diaryPrev = button("上一页", () => void loadDiary(diaryPage - 1));
  const diaryNext = button("下一页", () => void loadDiary(diaryPage + 1));
  const diaryLast = button("末页", () => void loadDiary(diaryLastPage));
  diaryNav.append(diaryFirst, diaryPrev, diaryCounter, diaryNext, diaryLast);
  drawer.append(diaryHead, diaryBody, diaryNav);
  root.append(drawer);

  function openDiary(trigger) {
    if (!selectedId) return;
    diaryTrigger = trigger;
    if (diaryOpen) {
      diaryClose.focus();
      return;
    }
    diaryOpen = true;
    trigger.setAttribute("aria-expanded", "true");
    drawer.showPopover();
    diaryClose.focus();
    void loadDiary(1);
  }

  function closeDiary(restoreFocus = true) {
    if (!diaryOpen) return;
    diaryOpen = false;
    diarySequence += 1;
    loadedCharacterId = "";
    diaryBody.replaceChildren();
    drawer.hidePopover();
    diaryTrigger?.setAttribute("aria-expanded", "false");
    if (restoreFocus && diaryTrigger?.isConnected) diaryTrigger.focus();
    diaryTrigger = undefined;
  }

  async function loadDiary(page) {
    if (!diaryOpen || !selectedId) return;
    const id = selectedId;
    const sequence = ++diarySequence;
    loadedCharacterId = "";
    diaryTitle.textContent = nameFor(id) + "的私密日记";
    const pagerFocus = diaryNav.contains(document.activeElement) ? document.activeElement : null;
    diaryNav.hidden = true;
    if (pagerFocus) diaryClose.focus({ preventScroll: true });
    const loading = el("p", "muted", "正在翻阅日记…");
    loading.setAttribute("role", "status");
    diaryBody.replaceChildren(loading);
    drawer.scrollTop = 0;
    // Bridge 的 Query 只接受 DTO。挂载信号、请求序号和角色身份共同拦截迟到响应。
    const isCurrent = () => live() && diaryOpen && sequence === diarySequence && selectedId === id;
    try {
      const data = await api.apiGet(ROUTES.diaries, { character_id: id, page, page_size: PAGE_SIZE });
      if (!isCurrent()) return;
      loadedCharacterId = id;
      diaryPage = data.page;
      diaryLastPage = Math.max(1, Math.ceil(data.total / data.page_size));
      const items = data.items.filter(({ character_id }) => character_id === loadedCharacterId);
      const letters = items.map((item) => {
        const article = el("article", "character-entry diary-entry character-stack");
        const date = el("time", "diary-date numerals", item.world_date);
        date.dateTime = item.world_date;
        article.append(date, el("h3", "", item.title), el("p", "character-copy", item.content));
        if (item.hidden_emotion) article.append(el("p", "muted character-copy", "未说出口的心情 · " + item.hidden_emotion));
        return article;
      });
      diaryBody.replaceChildren(...(letters.length ? letters : [el("p", "muted", "这位角色暂无私密日记")]));
      diaryCounter.textContent = `${diaryPage} / ${diaryLastPage} 页`;
      diaryFirst.disabled = diaryPrev.disabled = diaryPage <= 1;
      diaryNext.disabled = diaryLast.disabled = diaryPage >= diaryLastPage;
      diaryNav.hidden = false;
      if (pagerFocus && document.activeElement === diaryClose) {
        (pagerFocus.disabled ? diaryCounter : pagerFocus).focus({ preventScroll: true });
      }
    } catch (error) {
      const failure = await errorOf(error);
      if (!isCurrent()) return;
      const disabled = failure.code === "MODULE_DISABLED";
      diaryBody.replaceChildren(el("p", disabled ? "muted" : "character-error",
        disabled ? "世界导演卡带已停用。启用后可查看私密日记。" : failure.message),
      button("重新读取", () => void loadDiary(page)));
    }
  }

  function selectCharacter(id) {
    if (id === selectedId) return;
    if (profileEditor?.dirty && profileEditor.form) profileDrafts.set(profileEditor.id, profileEditor);
    releaseAvatar("selected");
    selectedId = id;
    selectionVersion += 1;
    renderRoster();
    renderSummary();
    const draft = profileDrafts.get(id);
    if (draft) {
      profileEditor = draft;
      draft.refreshSessions();
      profile.replaceChildren(draft.form);
    } else renderProfile(character());
    if (diaryOpen) {
      if (id) void loadDiary(1);
      else closeDiary(false);
    }
    if (view === "todos" && todoScope.value === "selected") void loadTodos();
  }

  const profileDrafts = new Map();
  const views = { profile, relations: relations.root, todos: todos.root };
  const navButtons = new Map();
  function showView(id) {
    view = id;
    for (const [key, node] of Object.entries(views)) {
      node.hidden = id !== key;
      navButtons.get(key).setAttribute("aria-pressed", String(key === id));
    }
    if (id === "todos") void loadTodos();
  }
  for (const [id, label] of [["profile", "档案与衣橱"], ["relations", "有向关系"], ["todos", "约定待办"]]) {
    const control = button(label, () => showView(id));
    navButtons.set(id, control);
    tabs.append(control);
  }
  tierFilter.addEventListener("change", () => {
    const tier = tierFilter.value;
    const first = state.characters.find((entry) => entry.active_tier === tier);
    if (tier && first && character()?.active_tier !== tier) selectCharacter(first.id);
    else renderRoster();
  });
  todoScope.addEventListener("change", () => void loadTodos());
  todoFilter.addEventListener("change", () => void loadTodos());
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !diaryOpen || document.querySelector("dialog[open]")) return;
    event.preventDefault();
    closeDiary();
  }, { signal: controller.signal });

  const unsubscribe = store.subscribe((next, previous) => {
    if (!live()) return;
    const old = character();
    state = next;
    if (!character() && next.characters.length) selectCharacter(next.characters[0].id);
    else if (!character() && selectedId) selectCharacter("");
    if (next.characters !== previous.characters || next.locations !== previous.locations) {
      renderSummary();
      if (!profileEditor?.dirty && JSON.stringify(old) !== JSON.stringify(character())) renderProfile(character());
    }
    if (next.characters !== previous.characters || next.locations !== previous.locations
      || next.pending_todos !== previous.pending_todos) renderRoster();
    if (next.available_sessions !== previous.available_sessions) profileEditor?.refreshSessions();
    if (next.relations !== previous.relations || next.characters !== previous.characters
      || next.player_profile !== previous.player_profile) renderRelations();
    if (view === "todos" && (next.characters !== previous.characters
      || next.world_state?.world_time_iso !== previous.world_state?.world_time_iso)) renderTodos();
  });

  currentPanel = () => {
    controller.abort();
    unsubscribe();
    closeDiary(false);
    profileDrafts.clear();
    for (const key of avatarSlots.keys()) releaseAvatar(key);
    root.remove();
    style.remove();
  };

  showView("profile");
  if (state.characters.length) selectCharacter(state.characters[0].id);
  else {
    renderRoster();
    renderSummary();
  }
  renderRelations();
  renderTodos();
}

/** 使待处理响应失效，移除订阅、键盘监听、动态样式并释放全部头像租约。 */
export async function unmount() {
  const dispose = currentPanel;
  currentPanel = undefined;
  dispose?.();
}
