/** M6.3 只读面板，通过外壳的 API、状态与生命周期接入世界控制台。 */
const EVENTS = "console/mod/director/events";
const QUOTA = "console/mod/proactive/quota";
const LOGS = {
  proactive: "console/mod/proactive/logs",
  visual_nai: "console/mod/visual_nai/logs",
};
const CATEGORIES = {
  daily: "日常", social: "社交波澜", crisis: "无音区危机", arc: "暗线",
  prologue: "序幕", god_drop: "造物主空投",
};
const ARC_STATUS = { active: "进行中", pending: "待推进", completed: "已完成", dormant: "休眠" };
const DELIVERY_STATUS = { sent: "已送达", skipped: "已跳过", dry_run: "演练", failed: "发送失败" };
const PAGE_SIZES = [1, 10, 20, 50].map((size) => [String(size), String(size) + " 条 / 页"]);

const CSS = [
  ".panel-chronicle, .panel-chronicle .stack { display:grid; gap:var(--space-2); min-width:0; }",
  ".panel-chronicle { overflow-wrap:anywhere; }",
  ".panel-chronicle :is(p, dd, pre) { white-space:pre-wrap; }",
  ".panel-chronicle .panel-card { padding:clamp(16px, 2.4vw, 32px); }",
  ".panel-chronicle h1 { font-size:clamp(28px, 4vw, 44px); line-height:1.2; font-weight:500; }",
  ".panel-chronicle h2 { font-size:clamp(18px, 2vw, 23px); line-height:1.35; }",
  ".panel-chronicle .arc-title { display:inline; font:600 20px/1.35 var(--font-serif); }",
  ".panel-chronicle .lineup { display:flex; align-items:center; flex-wrap:wrap; gap:var(--space-1); }",
  ".panel-chronicle .heading { justify-content:space-between; gap:var(--space-2); }",
  ".panel-chronicle summary { cursor:pointer; }",
  ".panel-chronicle summary::marker { color:var(--accent); }",
  ".panel-chronicle .tab, .panel-chronicle .source { padding-inline:clamp(8px, 1.5vw, 16px); white-space:normal; }",
  ".panel-chronicle :is([aria-selected='true'], [aria-pressed='true'], .is-gold) {",
  "  background:var(--selected-bg); color:var(--selected-text); border-color:var(--inset-line);",
  "}",
  ".panel-chronicle .badge { display:inline-block; overflow:hidden; text-overflow:ellipsis; }",
  ".panel-chronicle .inset {",
  "  background:var(--surface-solid); border:var(--hairline) solid var(--line-subtle);",
  "  border-radius:var(--radius-md); padding:var(--space-2);",
  "}",
  ".panel-chronicle .arc-list, .panel-chronicle .quota-grid {",
  "  display:grid; grid-template-columns:repeat(auto-fit, minmax(min(100%, 16rem), 1fr)); gap:var(--space-2);",
  "}",
  ".panel-chronicle .arc-list { margin-block-start:var(--space-2); }",
  ".panel-chronicle .compact { gap:var(--space-1); }",
  ".panel-chronicle dl { margin:0; }",
  ".panel-chronicle dt { color:var(--text-muted); font-size:12px; }",
  ".panel-chronicle dd { margin:0; }",
  ".panel-chronicle progress { display:block; width:100%; height:8px; accent-color:var(--accent); }",
  ".panel-chronicle .filters {",
  "  display:grid; grid-template-columns:repeat(auto-fit, minmax(min(100%, 9rem), 1fr));",
  "  align-items:end; gap:var(--space-1) var(--space-2);",
  "}",
  ".panel-chronicle .field { display:grid; gap:4px; color:var(--text-muted); }",
  ".panel-chronicle .field .control { width:100%; border-radius:var(--radius-sm); }",
  ".panel-chronicle .field .control::placeholder { color:var(--text-muted); opacity:1; }",
  ".panel-chronicle .checkbox { min-height:36px; align-self:end; width:fit-content; cursor:pointer; }",
  ".panel-chronicle .checkbox input { margin:0; accent-color:var(--accent); }",
  ".panel-chronicle .page-bar { justify-content:flex-end; }",
  ".panel-chronicle .result-status:empty { display:none; }",
  ".panel-chronicle .timeline, .panel-chronicle .dialogues, .panel-chronicle .moves {",
  "  margin:0; padding:0; list-style:none; display:grid; gap:var(--space-1);",
  "}",
  ".panel-chronicle .timeline {",
  "  gap:var(--space-2); border-inline-start:var(--hairline) solid var(--line);",
  "  padding-inline-start:clamp(8px, 1.7vw, 24px);",
  "}",
  ".panel-chronicle .timeline > li { position:relative; }",
  ".panel-chronicle .timeline > li::before {",
  "  content:''; position:absolute; width:7px; height:7px; inset-block-start:26px;",
  "  inset-inline-start:calc(-1 * clamp(8px, 1.7vw, 24px) - 4px);",
  "  background:var(--accent); transform:rotate(45deg);",
  "}",
  ".panel-chronicle .event[open] { border-color:var(--inset-line); box-shadow:inset 0 0 0 1px var(--selected-bg); }",
  ".panel-chronicle .event > summary { display:block; list-style:none; }",
  ".panel-chronicle .event > summary::-webkit-details-marker { display:none; }",
  ".panel-chronicle .event-heading {",
  "  display:grid; gap:var(--space-2); grid-template-columns:minmax(0, 1fr) auto; align-items:start;",
  "}",
  ".panel-chronicle .event-title { display:block; font:600 clamp(19px, 2.3vw, 28px)/1.3 var(--font-serif); }",
  ".panel-chronicle .event-meta {",
  "  display:flex; flex-wrap:wrap; align-items:baseline; gap:0 var(--space-2);",
  "}",
  ".panel-chronicle .world-tick { color:var(--accent); font-size:clamp(23px, 3vw, 34px); line-height:1.2; }",
  ".panel-chronicle .world-date { font-size:clamp(16px, 2vw, 21px); }",
  ".panel-chronicle .event-chevron { color:var(--accent); font-size:21px; line-height:1; }",
  ".panel-chronicle .event[open] > summary .event-chevron { transform:rotate(180deg); }",
  ".panel-chronicle .scene { margin-block-start:var(--space-2); padding-block-start:var(--space-2); border-block-start:var(--hairline) solid var(--line-subtle); }",
  ".panel-chronicle .scene-section { display:grid; gap:var(--space-1); }",
  ".panel-chronicle .dialogues > li {",
  "  background:var(--control-bg); padding:var(--space-1) var(--space-2);",
  "  border-inline-start:var(--hairline) solid var(--inset-line); border-radius:var(--radius-sm);",
  "}",
  ".panel-chronicle .action { font-style:italic; }",
  ".panel-chronicle .trace pre { margin:var(--space-1) 0 0; font-size:12px; }",
  ".panel-chronicle .quota-count { font-size:clamp(21px, 3vw, 30px); line-height:1.2; }",
  ".panel-chronicle .is-failed { color:var(--danger); }",
  ".panel-chronicle .logs-table { table-layout:fixed; }",
  ".panel-chronicle .logs-table :is(th, td) { vertical-align:top; }",
  ".panel-chronicle .logs-table th:first-child { width:25%; }",
  ".panel-chronicle .logs-table th:nth-child(2) { width:23%; }",
  ".panel-chronicle .mobile-label { display:none; }",
  "@media (max-width:680px) {",
  "  .panel-chronicle .filters { grid-template-columns:repeat(2,minmax(0,1fr)); }",
  "  .panel-chronicle .page-bar { justify-content:flex-start; }",
  "  .panel-chronicle .logs-table :is(tbody, tr, td) { display:block; }",
  "  .panel-chronicle .logs-table thead { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); }",
  "  .panel-chronicle .logs-table tbody tr { padding-block:var(--space-1); border-block-end:var(--hairline) solid var(--line-subtle); }",
  "  .panel-chronicle .logs-table td { padding:4px 0; border:0; }",
  "  .panel-chronicle .mobile-label { display:block; }",
  "}",
].join("\n");

let disposePanel;

function element(tag, className = "", text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function button(label, className = "") {
  const node = element("button", ("control " + className).trim(), label);
  node.type = "button";
  return node;
}

function badge(label, className = "") {
  const node = element("span", ("badge " + className).trim(), label);
  node.title = node.textContent;
  return node;
}

function labelFor(labels, value) {
  return Object.hasOwn(labels, value) ? labels[value] : value;
}

function field(label, control) {
  const node = element("label", "field");
  node.append(element("span", "", label), control);
  return node;
}

function description(label, value, className = "") {
  const node = element("div");
  const term = element("dd", className);
  term.append(value);
  node.append(element("dt", "", label), term);
  return node;
}

function select(name, choices, value = "") {
  const node = element("select", "control");
  node.name = name;
  setOptions(node, choices, value);
  return node;
}

function setOptions(node, choices, value = node.value) {
  node.replaceChildren(...choices.map(([id, label]) => new Option(label, id)));
  node.value = value;
  if (node.selectedIndex < 0) node.selectedIndex = 0;
}

function input(name, type) {
  const node = element("input", type === "checkbox" ? "" : "control");
  node.name = name;
  node.type = type;
  return node;
}

/** 世界时间与现实 +08:00 各自保留 API 字符串里的日期、时间和偏移。 */
function time(iso, className = "numerals") {
  const stamp = typeof iso === "string" && iso ? iso : null;
  const node = element("time", className, stamp?.replace("T", " ") ?? "—");
  if (stamp) node.dateTime = stamp;
  return node;
}

function namesFor({ characters, locations, regions, player_profile }) {
  const index = (items) => new Map(items.map(({ id, name }) => [id, name]));
  const people = index(characters);
  if (player_profile) people.set(player_profile.id, player_profile.name);
  const places = index(locations);
  const districts = index(regions);
  return {
    character: (id) => people.get(id) || id || "未知角色",
    location: (id) => places.get(id) || id || "未指定地点",
    region: (id) => districts.get(id) || id || "未指定大区",
  };
}

function arcCards(arcs, names) {
  if (!arcs.length) return [element("p", "muted", "暂无活跃暗线。")];
  return arcs.map((arc) => {
    const card = element("article", "inset stack compact");
    const heading = element("div", "lineup heading");
    heading.append(element("h3", "", arc.title), badge(labelFor(ARC_STATUS, arc.status)));
    const progress = element("progress");
    progress.max = 100;
    progress.value = arc.progress;
    progress.setAttribute("aria-label", "暗线进度");
    const details = element("dl", "stack compact");
    details.append(
      description("涉及角色", arc.involved_characters.map(names.character).join("、") || "暂无"),
      description("当前进展节点", arc.current_beat || "暂无"),
      description("后续伏笔", arc.next_foreshadowing || "暂无"),
    );
    card.append(heading, element("span", "numerals", progress.value + "%"), progress, details);
    return card;
  });
}

function sceneSection(title, contents) {
  const section = element("section", "scene-section");
  section.append(element("h3", "", title), contents);
  return section;
}

function eventCard(event, names, showTrace) {
  const card = element("details", "event inset");
  card.name = "chronicle-events";
  card.dataset.eventId = event.id;
  const summary = element("summary");
  const heading = element("span", "event-heading");
  const title = element("span", "stack compact");
  const clock = element("span", "event-meta");
  clock.append(element("span", "world-tick numerals", "Tick " + String(event.tick_id).padStart(3, "0")),
    time(event.world_time_iso, "world-date numerals"));
  title.append(clock, element("span", "event-title", event.title));
  const chevron = element("span", "event-chevron", "⌄");
  chevron.setAttribute("aria-hidden", "true");
  heading.append(title, chevron);
  const metadata = element("span", "lineup");
  metadata.append(badge(labelFor(CATEGORIES, event.category)));
  if (event.is_milestone) metadata.append(badge("里程碑", "is-gold"));
  if (event.scene_mode === "remote") metadata.append(badge("✦ 终端远程连线", "is-gold"));
  if (event.scene_mode === "in_person") metadata.append(badge("面对面"));
  metadata.append(element("span", "muted", names.region(event.region_id) + " / " + names.location(event.location_id)));
  title.append(metadata);
  summary.append(heading);

  const scene = element("div", "scene stack");
  if (event.summary) scene.append(element("p", "", event.summary));
  const dialogues = element("ol", "dialogues");
  for (const turn of event.dialogues) {
    const row = element("li");
    row.append(element("strong", "", turn.speaker_name || names.character(turn.speaker_id)));
    if (turn.action) row.append(element("p", "action muted", turn.action));
    row.append(element("p", "", turn.dialogue));
    dialogues.append(row);
  }
  scene.append(sceneSection("微型剧场", dialogues.childElementCount ? dialogues : element("p", "muted", "本次事件暂无剧本。")));

  if (event.planned_moves.length) {
    const moves = element("ul", "moves");
    for (const move of event.planned_moves) {
      const route = names.location(move.from_location_id) + " → " + names.location(move.to_location_id);
      const via = move.via_beacon_id ? "（经由 " + names.location(move.via_beacon_id) + "）" : "";
      moves.append(element("li", "", names.character(move.character_id) + " · " + route + via));
    }
    scene.append(sceneSection("计划动向", moves));
  }

  // Trace 由后端投影；前端同时检查当前门禁，并在调试关闭的同一次订阅中移除 DOM 与数据。
  if (showTrace && event.trace) {
    const trace = element("details", "trace inset");
    trace.append(element("summary", "", "调试 Trace"), element("pre", "", JSON.stringify(event.trace, null, 2)));
    scene.append(trace);
  }
  card.append(summary, scene);
  return card;
}

function quotaCards(quota, names) {
  const [text, image] = [
    ["今日文字", quota.text_used, quota.text_limit],
    ["今日生图", quota.image_used, quota.image_limit],
  ].map(([label, used, limit]) => {
    const card = element("div", "inset stack compact");
    card.append(element("span", "muted", label + " · 已用 / 上限"),
      element("strong", "numerals quota-count", used + " / " + limit),
      element("span", "numerals muted", "剩余 " + Math.max(0, limit - used)));
    return card;
  });
  const counters = element("div", "quota-grid");
  counters.append(text, image);
  const people = element("div", "quota-grid");
  for (const person of quota.characters) {
    const card = element("article", "inset stack compact");
    const info = element("dl", "stack compact");
    info.append(
      description("连续未回复 / 上限", person.consecutive_unreplied + " / " + person.unreplied_limit, "numerals"),
      description("冷却剩余", person.cooldown_remaining_minutes + " 分钟", "numerals"),
      description("预计最早可发送", person.next_allowed_at_iso === null
        ? "未回复已达上限，需玩家回信后解锁" : time(person.next_allowed_at_iso)),
    );
    card.append(element("h3", "", names.character(person.character_id)), info);
    people.append(card);
  }
  return [
    element("p", "muted", quota.quiet_hours_active ? "现实勿扰时段 · 进行中" : "现实勿扰时段 · 当前未生效"),
    counters, people.childElementCount ? people : element("p", "muted", "暂无绑定了启用会话的主角色。"),
  ];
}

function logTable(items, names, imagesOnly) {
  const labels = ["现实时间（+08:00）", "角色与结果", "记录详情"];
  const wrapper = element("div", "table-scroll inset");
  const table = element("table", "data-table logs-table");
  table.setAttribute("role", "table");
  const header = table.createTHead();
  header.setAttribute("role", "rowgroup");
  const headerRow = header.insertRow();
  headerRow.setAttribute("role", "row");
  for (const label of labels) {
    const cell = element("th", "muted", label);
    cell.scope = "col";
    cell.setAttribute("role", "columnheader");
    headerRow.append(cell);
  }
  const body = table.createTBody();
  body.setAttribute("role", "rowgroup");
  for (const item of items) {
    const row = body.insertRow();
    row.setAttribute("role", "row");
    const clock = element("div");
    clock.append(time(item.sent_at_iso), element("p", "muted", item.status === "sent" ? "送达时间" : "尝试或决策时间"));
    const result = element("div", "stack compact");
    const badges = element("div", "lineup");
    badges.append(badge(item.kind === "image" ? "图片" : "文字"),
      badge(labelFor(DELIVERY_STATUS, item.status), item.status === "failed" ? "is-failed" : ""));
    result.append(element("strong", "", names.character(item.character_id)), badges);
    const copy = element("div", "stack compact");
    if (item.summary) copy.append(element("p", "", item.summary));
    if (item.reason) copy.append(element("p", "muted", item.reason));
    if (imagesOnly && (item.scene_hint_preview || item.fallback_reason)) {
      const details = element("dl", "stack compact");
      if (item.scene_hint_preview) details.append(description("场景提示摘要", item.scene_hint_preview));
      if (item.fallback_reason) details.append(description("降级原因", item.fallback_reason));
      copy.append(details);
    }
    if (!copy.childElementCount) copy.append(element("p", "muted", "暂无详情。"));
    [clock, result, copy].forEach((content, index) => {
      const cell = row.insertCell();
      cell.setAttribute("role", "cell");
      const label = element("span", "mobile-label muted", labels[index]);
      label.setAttribute("aria-hidden", "true");
      cell.append(label, content);
    });
  }
  wrapper.append(table);
  return wrapper;
}

const isCount = (value) => Number.isSafeInteger(value) && value >= 0;
const hasFields = (value, keys) => value && Object.keys(value).length === keys.length
  && keys.every((key) => Object.hasOwn(value, key));

/** 编年史分页由 API 回显页号和大小，日志分页只携带项目和总数。 */
function readPage(data, full) {
  const fields = full ? ["items", "total", "page", "page_size"] : ["items", "total"];
  if (!hasFields(data, fields) || !Array.isArray(data.items) || !isCount(data.total)
    || (full && (!isCount(data.page) || !data.page || !isCount(data.page_size) || !data.page_size || data.page_size > 100))) {
    throw new Error("接口返回的分页格式无效。");
  }
  return data;
}

function readQuota(data) {
  const counts = ["text_used", "text_limit", "image_used", "image_limit"];
  const personCounts = ["consecutive_unreplied", "unreplied_limit", "cooldown_remaining_minutes"];
  if (!hasFields(data, ["quiet_hours_active", "characters", ...counts])
    || typeof data.quiet_hours_active !== "boolean" || !counts.every((key) => isCount(data[key]))
    || !Array.isArray(data.characters) || !data.characters.every((person) =>
      hasFields(person, ["character_id", "next_allowed_at_iso", ...personCounts])
      && typeof person.character_id === "string" && personCounts.every((key) => isCount(person[key]))
      && (person.next_allowed_at_iso === null || typeof person.next_allowed_at_iso === "string"))) {
    throw new Error("接口返回的配额格式无效。");
  }
  return data;
}

function withoutTrace(data) {
  if (!data) return null;
  return { ...data, items: data.items.map(({ trace, ...event }) => event) };
}

function resultView() {
  const node = element("div", "stack");
  const status = element("p", "result-status muted");
  status.setAttribute("role", "status");
  const body = element("div");
  node.append(status, body);
  return { node, status, body, generation: 0, busy: false, data: null };
}

function pagination() {
  const node = element("div", "lineup page-bar");
  const label = element("span", "numerals muted");
  label.setAttribute("aria-live", "polite");
  const previous = button("上一页");
  const next = button("下一页");
  node.append(label, previous, next);
  node.hidden = true;
  return { node, label, previous, next, page: 1, size: 20 };
}

function pageCount(total, size) {
  return Math.max(1, Math.ceil(total / size));
}

function showPagination(pager, data, busy) {
  pager.node.hidden = !data;
  if (!data) return;
  const end = pageCount(data.total, pager.size);
  pager.label.textContent = "第 " + pager.page + " / " + end + " 页 · 共 " + data.total + " 条";
  pager.previous.disabled = busy || pager.page <= 1;
  pager.next.disabled = busy || pager.page >= end;
}

/** 使用局部状态管理筛选与分页。mount 立即返回，Bridge 请求不会堵住外壳切换。 */
export async function mount(container, { api, store, utils }) {
  disposePanel?.();
  if (utils.signal.aborted) return;
  const root = element("section", "panel-chronicle stack");
  const style = document.head.querySelector('style[data-panel-style="chronicle"]') ?? element("style");
  style.dataset.panelStyle = "chronicle";
  style.textContent = CSS;
  if (!style.isConnected) document.head.append(style);

  const lifespan = new AbortController();
  const listen = (node, type, callback) => node.addEventListener(type, callback, { signal: lifespan.signal });
  let activeTab = "events";
  let logSource = "proactive";
  let state = store.getState();
  let names = namesFor(state);

  const intro = element("header", "panel-card lineup heading");
  intro.append(element("h1", "", "世界编年史"));
  const tabs = element("div", "lineup");
  tabs.setAttribute("role", "tablist");
  tabs.setAttribute("aria-label", "编年史视图");
  const eventTab = button("世界事件", "tab");
  const logTab = button("主动联系与生图记录", "tab");
  tabs.append(eventTab, logTab);
  intro.append(tabs);

  const arc = element("details", "panel-card");
  arc.open = true;
  const arcToggle = element("summary");
  arcToggle.append(element("h2", "arc-title", "活跃暗线"));
  const arcBody = element("div", "arc-list");
  arc.append(arcToggle, arcBody);

  const eventPanel = element("section", "panel-card stack");
  const logPanel = element("div", "stack");
  for (const [key, tab, panel] of [["events", eventTab, eventPanel], ["logs", logTab, logPanel]]) {
    tab.id = "chronicle-" + key + "-tab";
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", "chronicle-" + key);
    panel.id = "chronicle-" + key;
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", tab.id);
    listen(tab, "click", () => showTab(key));
    listen(tab, "keydown", (event) => {
      const target = { ArrowLeft: key === "events" ? "logs" : "events", ArrowRight: key === "events" ? "logs" : "events",
        Home: "events", End: "logs" }[event.key];
      if (!target) return;
      event.preventDefault();
      showTab(target);
      (target === "events" ? eventTab : logTab).focus();
    });
  }

  const eventHeader = element("div", "lineup heading");
  const worldTime = element("div", "lineup");
  const refreshEvents = button("刷新事件");
  worldTime.append(element("span", "muted", "游戏世界时间"), refreshEvents);
  eventHeader.append(element("h2", "", "事件时间轴"), worldTime);
  const eventFilters = element("form", "filters");
  const region = select("region_id", []);
  const participant = select("character_id", []);
  const category = input("category", "text");
  category.placeholder = "全部分类";
  category.setAttribute("list", "chronicle-categories");
  const categories = element("datalist");
  categories.id = "chronicle-categories";
  for (const [value, label] of Object.entries(CATEGORIES)) categories.append(new Option(label, value));
  const milestone = input("milestone_only", "checkbox");
  const milestoneLabel = element("label", "lineup checkbox");
  milestoneLabel.append(milestone, element("span", "", "仅看里程碑"));
  const eventSize = select("page_size", PAGE_SIZES, "20");
  eventFilters.append(field("大区", region), field("参与角色", participant), field("事件分类", category), categories,
    field("每页条数", eventSize), milestoneLabel);
  const eventResult = resultView();
  const eventPager = pagination();
  eventPanel.append(eventHeader, eventFilters, eventResult.node, eventPager.node);

  const quotaPanel = element("section", "panel-card stack");
  const quotaHeader = element("div", "lineup heading");
  quotaHeader.append(element("h2", "", "今日配额与角色节奏"), element("span", "muted", "现实时间（+08:00）"));
  const quotaResult = resultView();
  quotaResult.body.className = "stack";
  quotaPanel.append(quotaHeader, quotaResult.node);

  const records = element("section", "panel-card stack");
  const logHeader = element("div", "lineup heading");
  const refresh = button("刷新记录");
  logHeader.append(element("h2", "", "投递记录"), refresh);
  const sources = element("div", "lineup");
  sources.setAttribute("role", "group");
  sources.setAttribute("aria-label", "记录类型");
  const sourceButtons = { proactive: button("全部主动联系", "source"), visual_nai: button("生图记录", "source") };
  for (const [key, control] of Object.entries(sourceButtons)) {
    control.setAttribute("aria-pressed", String(key === logSource));
    sources.append(control);
    listen(control, "click", () => {
      if (key === logSource) return;
      logSource = key;
      for (const [id, source] of Object.entries(sourceButtons)) source.setAttribute("aria-pressed", String(key === id));
      logPager.page = 1;
      loadLogs();
    });
  }
  const logFilters = element("form", "filters");
  const recipient = select("character_id", []);
  const status = select("status", [["", "全部状态"], ...Object.entries(DELIVERY_STATUS)]);
  const wallDate = input("wall_date", "date");
  const logSize = select("page_size", PAGE_SIZES, "20");
  logFilters.append(field("角色", recipient), field("投递状态", status), field("现实日期（+08:00）", wallDate),
    field("每页条数", logSize));
  const logResult = resultView();
  const logPager = pagination();
  records.append(logHeader, sources, element("p", "muted", "演练/跳过/失败不扣当日配额"), logFilters, logResult.node, logPager.node);
  logPanel.append(quotaPanel, records);

  /** Bridge GET 无取消参数。代次令牌负责隔离迟到结果，信号同时限制面板生命周期。 */
  async function request(view, endpoint, params, parse, accept, { keep = false, cartridge } = {}) {
    if (lifespan.signal.aborted || utils.signal.aborted) return;
    const generation = ++view.generation;
    const current = () => generation === view.generation && !lifespan.signal.aborted && !utils.signal.aborted;
    view.busy = true;
    view.node.setAttribute("aria-busy", "true");
    view.status.textContent = keep && view.data ? "" : "正在读取…";
    if (!keep) {
      view.data = null;
      view.body.replaceChildren();
    }
    try {
      const data = await api.apiGet(endpoint, params);
      if (!current()) return;
      view.busy = false;
      accept(parse(data));
    } catch (error) {
      if (!current()) return;
      view.busy = false;
      view.data = null;
      view.body.replaceChildren();
      view.status.textContent = error?.code === "MODULE_DISABLED"
        ? cartridge + "卡带未启用，可在设置中心开启。"
        : error?.message || "暂时无法读取，请稍后重试。";
    } finally {
      if (current()) {
        view.node.setAttribute("aria-busy", "false");
        if (view === eventResult) showPagination(eventPager, view.data, false);
        if (view === logResult) showPagination(logPager, view.data, false);
      }
    }
  }

  function renderEvents() {
    const data = eventResult.data;
    if (!data) return;
    const opened = eventResult.body.querySelector(".event[open]")?.dataset.eventId;
    const timeline = element("ol", "timeline");
    for (const item of data.items) {
      const row = element("li");
      const card = eventCard(item, names, state.debugEnabled === true);
      card.open = item.id === opened;
      row.append(card);
      timeline.append(row);
    }
    eventResult.status.textContent = data.items.length ? "" : "暂无符合筛选条件的事件。";
    eventResult.body.replaceChildren(...(data.items.length ? [timeline] : []));
  }

  function loadEvents(keep = false) {
    if (activeTab !== "events") return;
    const { page, size } = eventPager;
    const query = { page, page_size: size, milestone_only: milestone.checked };
    if (region.value) query.region_id = region.value;
    if (participant.value) query.character_id = participant.value;
    if (category.value.trim()) query.category = category.value.trim();
    void request(eventResult, EVENTS, query, (data) => readPage(data, true), (data) => {
      eventPager.size = data.page_size;
      eventPager.page = Math.min(data.page, pageCount(data.total, data.page_size));
      if (eventPager.page !== data.page) {
        loadEvents();
        return;
      }
      eventResult.data = state.debugEnabled === true ? data : withoutTrace(data);
      renderEvents();
    }, { keep, cartridge: "世界导演" });
    showPagination(eventPager, eventResult.data, true);
  }

  function renderLogs() {
    const data = logResult.data;
    if (!data) return;
    logResult.status.textContent = data.items.length ? "" : "暂无符合筛选条件的记录。";
    logResult.body.replaceChildren(...(data.items.length ? [logTable(data.items, names, logSource === "visual_nai")] : []));
  }

  function loadLogs(keep = false) {
    if (activeTab !== "logs") return;
    const query = { page: logPager.page, page_size: logPager.size };
    for (const filter of [recipient, status, wallDate]) {
      if (filter.value) query[filter.name] = filter.value;
    }
    void request(logResult, LOGS[logSource], query, (data) => readPage(data, false), (data) => {
      const lastPage = pageCount(data.total, logPager.size);
      if (logPager.page > lastPage) {
        logPager.page = lastPage;
        loadLogs();
        return;
      }
      logResult.data = data;
      renderLogs();
    }, { keep, cartridge: logSource === "visual_nai" ? "视觉生图" : "主动联系" });
    showPagination(logPager, logResult.data, true);
  }

  function renderQuota() {
    if (!quotaResult.data) return;
    quotaResult.status.textContent = "";
    quotaResult.body.replaceChildren(...quotaCards(quotaResult.data, names));
  }

  function loadQuota(keep = false) {
    if (activeTab !== "logs") return;
    void request(quotaResult, QUOTA, undefined, readQuota, (data) => {
      quotaResult.data = data;
      renderQuota();
    }, { keep, cartridge: "主动联系" });
  }

  function resetResult(view) {
    view.generation += 1;
    view.busy = false;
    view.data = null;
    view.body.replaceChildren();
    view.status.textContent = "";
    view.node.removeAttribute("aria-busy");
  }

  function showTab(key) {
    if (key === activeTab) return;
    activeTab = key;
    syncTabs();
    if (key === "events") {
      resetResult(logResult);
      resetResult(quotaResult);
      loadEvents();
    } else {
      resetResult(eventResult);
      loadQuota();
      loadLogs();
    }
  }

  function syncTabs() {
    for (const [selected, tab, panel] of [[activeTab === "events", eventTab, eventPanel], [activeTab === "logs", logTab, logPanel]]) {
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      panel.hidden = !selected;
    }
  }

  for (const [form, size, pager, load] of [
    [eventFilters, eventSize, eventPager, loadEvents], [logFilters, logSize, logPager, loadLogs],
  ]) {
    const filter = () => {
      pager.page = 1;
      pager.size = Number(size.value);
      load();
    };
    listen(form, "change", filter);
    listen(form, "submit", (event) => {
      event.preventDefault();
      filter();
    });
    listen(pager.previous, "click", () => { pager.page -= 1; load(); });
    listen(pager.next, "click", () => { pager.page += 1; load(); });
  }
  listen(refreshEvents, "click", () => loadEvents(true));
  listen(refresh, "click", () => { loadQuota(true); loadLogs(true); });

  function updateOptions() {
    const characters = [["", "全部角色"], ...state.characters.map(({ id, name }) => [id, name])];
    setOptions(region, [["", "全部大区"], ...state.regions.map(({ id, name }) => [id, name])]);
    setOptions(participant, characters);
    setOptions(recipient, characters);
  }

  updateOptions();
  arcBody.replaceChildren(...arcCards(state.active_arcs, names));
  syncTabs();
  root.append(intro, arc, eventPanel, logPanel);
  container.append(root);

  const unsubscribe = store.subscribe((next, previous) => {
    if (lifespan.signal.aborted || utils.signal.aborted) return;
    state = next;
    const debugChanged = next.debugEnabled !== previous.debugEnabled;
    if (debugChanged && next.debugEnabled !== true) {
      eventResult.data = withoutTrace(eventResult.data);
      eventResult.body.querySelectorAll(".trace").forEach((node) => node.remove());
    }
    const namesChanged = next.characters !== previous.characters || next.locations !== previous.locations
      || next.regions !== previous.regions || next.player_profile !== previous.player_profile;
    const oldFilters = [region.value, participant.value, recipient.value];
    if (namesChanged) {
      names = namesFor(next);
      updateOptions();
      renderEvents();
      renderLogs();
      renderQuota();
    }
    if (namesChanged || next.active_arcs !== previous.active_arcs) {
      arcBody.replaceChildren(...arcCards(next.active_arcs, names));
    }

    const eventFilterChanged = region.value !== oldFilters[0] || participant.value !== oldFilters[1];
    const logFilterChanged = recipient.value !== oldFilters[2];
    if (eventFilterChanged) eventPager.page = 1;
    if (logFilterChanged) logPager.page = 1;
    const tickChanged = next.world_state?.tick_count !== previous.world_state?.tick_count;
    const latestChanged = (next.status?.latest_event_id ?? null) !== (previous.status?.latest_event_id ?? null);
    const moduleChanged = (id) => {
      const enabled = (snapshot) => snapshot.manifest?.modules?.find(({ route_namespace }) => route_namespace === id)?.enabled;
      return enabled(next) !== enabled(previous);
    };
    if (eventFilterChanged || tickChanged || latestChanged || debugChanged || moduleChanged("director")) {
      loadEvents(!eventFilterChanged);
    }
    const proactiveChanged = moduleChanged("proactive");
    if (proactiveChanged || (!quotaResult.busy && next.status !== previous.status)) loadQuota(!proactiveChanged);
    const countsChanged = next.status?.today_proactive_count !== previous.status?.today_proactive_count
      || next.status?.today_image_count !== previous.status?.today_image_count;
    if (logFilterChanged || tickChanged || countsChanged || moduleChanged(logSource)) loadLogs(!logFilterChanged);
  });

  const dispose = () => {
    lifespan.abort();
    unsubscribe();
    for (const view of [eventResult, logResult, quotaResult]) resetResult(view);
    utils.signal.removeEventListener("abort", dispose);
    root.remove();
    style.remove();
    if (disposePanel === dispose) disposePanel = undefined;
  };
  disposePanel = dispose;
  utils.signal.addEventListener("abort", dispose, { once: true });
  loadEvents();
}

/** 同时支持外壳先发取消信号以及直接卸载，两条路径共用幂等清理。 */
export async function unmount() {
  disposePanel?.();
}
