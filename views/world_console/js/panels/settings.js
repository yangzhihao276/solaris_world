/**
 * 设置中心只消费外壳状态与 Bridge DTO。编辑表单、向导、快照和日志分别保留
 * 本地状态，避免轮询或单项操作失败重建整页。可见的外部文本一律用 DOM 文本节点。
 */
import { BOT_UID_HELP, parseBotUid } from "../bot_uid.js";

const LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"];
const KEY_MASK = "***已配置***";
const DIRECTOR = "console/mod/director/";
const DEBUG = "console/debug/";
const METRICS = [
  ["call_count", "调用次数"], ["prompt_tokens", "输入 Token"],
  ["completion_tokens", "输出 Token"], ["total_tokens", "总 Token"],
];
const ERROR_TEXT = new Map([
  ["AUTO_SNAPSHOT_PROTECTED", "自动快照受保护不可手动删除"],
  ["DEBUG_MODE_REQUIRED", "请先在设置中心开启「开发者调试模式」后再执行此操作"],
  ["TICK_IN_PROGRESS", "世界正在推演中，请稍候片刻再操作"],
  ["SNAPSHOT_NOT_FOUND", "未找到该快照，可刷新列表后重试"],
]);
const LOG_EXPORT_FIELDS = [
  "exported_at_iso", "plugin_version", "world_state_summary", "manifest_summary",
  "recent_logs", "recent_traces", "error_summary",
];

const STYLES = `
.panel-settings { display: grid; gap: var(--space-3); }
.panel-settings .settings-card {
  display: grid; align-content: start; gap: var(--space-2);
  padding: clamp(16px, 2vw, 24px); background: var(--surface-solid);
}
.panel-settings .settings-summary {
  display: grid; gap: var(--space-2); padding: clamp(16px, 2.5vw, 32px);
  background: linear-gradient(130deg, var(--surface-solid) 34%, var(--surface-raised));
}
.panel-settings .settings-summary h1 { font-size: clamp(27px, 4vw, 40px); line-height: 1.15; font-weight: 600; }
.panel-settings h2 { font-size: 21px; line-height: 1.35; }
.panel-settings h3 { font-size: 15px; }
.panel-settings .settings-pair, .panel-settings .settings-fields, .panel-settings .settings-metrics {
  display: grid; gap: var(--space-2);
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 290px), 1fr));
}
.panel-settings .settings-fields {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 174px), 1fr));
}
.panel-settings .settings-metrics { grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--space-1); }
.panel-settings .settings-metric {
  display: grid; gap: 2px; padding: var(--space-1);
  border-inline-start: var(--hairline) solid var(--line); background: var(--surface-raised);
}
.panel-settings .settings-metric strong { font-size: clamp(18px, 2.5vw, 28px); line-height: 1.2; }
.panel-settings .settings-stack { display: grid; align-content: start; gap: var(--space-2); }
.panel-settings .settings-settings { margin: 0; padding: 0; border: 0; display: grid; gap: var(--space-2); }
.panel-settings .settings-field { display: grid; align-content: start; gap: 4px; }
.panel-settings .settings-label { font-weight: 600; }
.panel-settings .settings-help { font-size: 12px; }
.panel-settings .settings-field > .control {
  width: 100%; padding-inline: var(--space-1); border-radius: var(--radius-sm);
}
.panel-settings .settings-field input::placeholder { color: var(--text-muted); opacity: 1; }
.panel-settings .settings-field textarea { resize: vertical; min-height: 76px; }
.panel-settings .settings-check { display: flex; align-items: flex-start; gap: var(--space-1); width: fit-content; }
.panel-settings .settings-check input { flex: 0 0 auto; margin: .28em 0 0; accent-color: var(--focus); }
.panel-settings .settings-actions {
  display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-1);
}
.panel-settings .settings-actions > .control { white-space: normal; }
.panel-settings .settings-save {
  position: sticky; bottom: var(--space-1); z-index: 1; justify-content: flex-end;
  padding: var(--space-1); background: var(--surface-solid); box-shadow: var(--shadow);
}
.panel-settings .settings-subcard {
  padding: var(--space-2); border: var(--hairline) solid var(--line-subtle);
  border-radius: var(--radius-md); background: var(--surface-raised);
}
.panel-settings .settings-subcard > summary { cursor: pointer; font-weight: 600; }
.panel-settings .settings-subcard[open] > summary { margin-bottom: var(--space-2); }
.panel-settings .settings-modules { align-items: start; }
.panel-settings .settings-notice { padding: var(--space-1); border-inline-start: 2px solid var(--signal); }
.panel-settings .settings-warning { color: var(--danger); border-inline-start: 2px solid var(--danger-solid); padding: var(--space-1); }
.panel-settings .settings-steps {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
  padding: 0; margin: 0; gap: var(--space-1); list-style: none;
}
.panel-settings .settings-steps li {
  border: var(--hairline) solid var(--line-subtle); border-radius: var(--radius-sm);
  padding: var(--space-1); color: var(--text-muted);
}
.panel-settings .settings-steps [aria-current="step"] {
  color: var(--selected-text); background: var(--selected-bg); border-color: var(--inset-line);
}
.panel-settings .settings-table { table-layout: fixed; font-size: 13px; overflow-wrap: anywhere; }
.panel-settings .settings-table :is(th, td) { padding: var(--space-1) 4px; vertical-align: top; }
.panel-settings .settings-snapshot-status { margin-top: 4px; }
.panel-settings .settings-log summary { overflow-wrap: anywhere; }
.panel-settings .settings-log[open] summary { margin-bottom: var(--space-1); }
.panel-settings .settings-code {
  margin: 0; padding: var(--space-1); border-radius: var(--radius-sm);
  background: var(--control-bg); color: var(--text);
  white-space: pre-wrap; overflow-wrap: anywhere; font-size: 13px;
}
.panel-settings .settings-log-details { display: grid; gap: var(--space-1); }
.panel-settings .settings-summary .badge { white-space: normal; }
@media (max-width: 520px) {
  .panel-settings .settings-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .panel-settings .settings-save .control { width: 100%; }
}
`;

let current;

function node(tag, className = "", text = "") {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = text;
  return element;
}

function controlButton(text, primary = false, type = "button") {
  const button = node("button", primary ? "control primary-button" : "control", text);
  button.type = type;
  return button;
}

function card(title, description = "") {
  const section = node("section", "panel-card settings-card");
  section.append(node("h2", "", title));
  if (description) section.append(node("p", "muted", description));
  return section;
}

function choices(values) {
  return values.map((value) => ({ value, label: value }));
}

function setOptions(select, options, value) {
  select.replaceChildren(...options.map((option) => new Option(option.label, option.value)));
  if (!options.some((option) => option.value === value)) {
    const unavailable = new Option(value ? `当前值不可用 · ${value}` : "请选择", value);
    unavailable.disabled = true;
    select.prepend(unavailable);
  }
  select.value = value;
}

function checkbox(label, checked = false) {
  const wrapper = node("label", "settings-check");
  const input = node("input");
  input.type = "checkbox";
  input.checked = checked;
  wrapper.append(input, node("span", "", label));
  return { wrapper, input };
}

function spec(key, label, field_type, properties = {}) {
  return { key, label, field_type, ...properties };
}

/** 空值是显式状态，与空文本、空字符串模型路由及布尔 false 区分。 */
function field(meta, initial, id) {
  const { field_type: type, label, description, min_val: min, max_val: max } = meta;
  const wrapper = node("div", "settings-field");
  const numeric = type === "int" || type === "float";
  const nullable = meta.default === null;
  let input;
  if (type === "bool") {
    const check = checkbox(label);
    input = check.input;
    wrapper.append(check.wrapper);
  } else {
    input = node(type === "text" ? "textarea" : type === "select" ? "select" : "input", "control");
    const caption = node("label", "settings-label", label);
    caption.htmlFor = id;
    wrapper.append(caption, input);
    if (input.tagName === "INPUT") input.type = numeric ? "number" : type === "time" ? "time" : "text";
  }
  input.id = id;
  input.name = meta.key;
  if (numeric) {
    input.step = type === "int" ? "1" : "any";
    if (min != null) input.min = type === "int" ? Math.ceil(min) : min;
    if (max != null) input.max = type === "int" ? Math.floor(max) : max;
  }
  input.required = Boolean(meta.required ?? (numeric || type === "time"));
  const blank = nullable ? checkbox("未设置") : null;
  if (blank) {
    blank.input.setAttribute("aria-label", `${label}：未设置`);
    wrapper.append(blank.wrapper);
    blank.input.addEventListener("change", () => { input.disabled = blank.input.checked; });
  }
  const bounds = [
    min != null && `最小 ${min}`, max != null && `最大 ${max}`,
  ].filter(Boolean).join(" · ");
  if (description || bounds) {
    const help = node("p", "muted settings-help", [description, bounds].filter(Boolean).join(" · "));
    help.id = id + "-help";
    input.setAttribute("aria-describedby", help.id);
    wrapper.append(help);
  }
  const set = (value) => {
    if (type === "select") setOptions(input, meta.options ?? [], String(value ?? ""));
    else if (type === "bool") input.checked = value === true;
    else input.value = value ?? "";
    if (blank) {
      blank.input.checked = value === null;
      input.disabled = blank.input.checked;
    }
  };
  set(initial);
  const read = () => {
    if (blank?.input.checked) return null;
    if (type === "bool") return input.checked;
    if (numeric) return input.valueAsNumber;
    return input.value;
  };
  return { wrapper, input, set, read };
}

const CLOCK_FIELDS = [
  spec("clock_mode", "时间模式", "select", { default: "realtime", options: [
    { value: "realtime", label: "现实同步" }, { value: "scaled", label: "倍速" }, { value: "paused", label: "暂停" },
  ] }),
  spec("speed_multiplier", "世界时间倍率", "float", { default: 1, min_val: 1, max_val: 48 }),
  spec("tick_interval_minutes", "基础心跳间隔（分钟）", "int", { default: 90, min_val: 5, max_val: 1440 }),
  spec("low_power_enabled", "启用低功耗巡航", "bool", { default: true }),
  spec("low_power_idle_hours", "巡航闲置阈值（小时）", "int", { default: 48, min_val: 1 }),
  spec("low_power_multiplier", "巡航心跳间隔倍率", "float", { default: 3, min_val: 1, max_val: 48 }),
];
const LIMIT_FIELDS = [
  spec("quiet_hours_start", "勿扰开始", "time", { default: "23:00" }),
  spec("quiet_hours_end", "勿扰结束", "time", { default: "07:00" }),
  spec("max_proactive_per_day", "每日主动消息上限", "int", { default: 6, min_val: 0, max_val: 30 }),
  spec("max_images_per_day", "每日主动发图上限", "int", { default: 2, min_val: 0, max_val: 15 }),
  spec("proactive_cooldown_minutes", "单角色主动冷却（分钟）", "int", { default: 90, min_val: 5, max_val: 1440 }),
  spec("max_unanswered_proactive", "连续未回复上限", "int", { default: 2, min_val: 1, max_val: 5 }),
  spec("chat_idle_summary_minutes", "闲置对话反哺（分钟）", "int", { default: 10, min_val: 1, max_val: 120 }),
];
const LOG_LEVEL = spec("log_level", "运行日志级别", "select", { default: "INFO", options: choices(LEVELS) });
const PLAYER_FIELDS = [
  spec("name", "玩家姓名", "string"), spec("identity_title", "身份称号", "string"),
  spec("home_location_id", "家园地点", "select"),
  spec("bio", "身份简介", "text"), spec("appearance_hint", "外观提示", "text"), spec("notes", "备注", "text"),
];

function localized(error) {
  return ERROR_TEXT.get(error?.code) ?? error?.message ?? "无法完成操作，请稍后重试";
}

async function rebootstrap(store) {
  const characters = store.getState().characters;
  await store.bootstrap();
  // 外壳会丢弃被轮询或写入超越的聚合结果，此时再取一次正式视图。
  if (store.getState().characters === characters) await store.bootstrap();
}

function announceSync(ui, ...tasks) {
  return Promise.allSettled(tasks).then((results) => {
    if (ui.alive() && results.some(({ status }) => status === "rejected")) {
      ui.toast.warning("操作已完成，最新数据暂未全部同步，请刷新后查看");
    }
  });
}

/** 用同一个锁串行同类提交，确认期间也锁定；卸载后的异步结果不再写入视图。 */
function run(ui, key, button, action, onError = null) {
  return ui.utils.withLock(key, async () => {
    if (!ui.alive()) return;
    try {
      await action();
    } catch (error) {
      if (!ui.alive()) return;
      const message = localized(error);
      onError?.(error, message);
      ui.toast.error(message);
    }
  }, button);
}

function bind(ui, button, key, action, onError) {
  button.addEventListener("click", () => void run(ui, key, button, action, onError));
}

function submit(ui, form, button, key, action, onError) {
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    void run(ui, key, button, action, onError);
  });
}

function updateSummary(ui, state) {
  const world = state.world_state ?? {};
  const status = state.status;
  const minutes = status?.effective_tick_interval_minutes;
  const cruise = status ? (status.low_power_mode ? "低功耗巡航中" : "常规心跳") : "巡航状态同步中";
  const interval = minutes == null ? "" : ` · 实际间隔 ${minutes} 分钟`;
  ui.cruise.textContent = cruise + interval + (world.clock_mode === "paused" ? " · 世界时间已暂停" : "");
  ui.globalPreview.hidden = !(state.debugEnabled && world.dry_run_mode);
  const errors = status?.recent_error_count ?? state.badges?.recent_errors ?? 0;
  ui.recentErrors.hidden = state.debugEnabled || errors === 0;
  ui.recentErrors.textContent = `近 24 小时发现 ${errors} 条运行报错，开启调试模式可查看详情与导出。`;
}

function table(container, headers, label) {
  const scroll = node("div", "table-scroll");
  const grid = node("table", "data-table settings-table");
  grid.setAttribute("aria-label", label);
  const head = grid.createTHead().insertRow();
  for (const name of headers) {
    const cell = node("th", "", name);
    cell.scope = "col";
    head.append(cell);
  }
  const body = grid.createTBody();
  scroll.append(grid);
  container.append(scroll);
  return body;
}

function cell(row, value, className = "") {
  const item = node("td", className, value);
  row.append(item);
  return item;
}

function usagePanel() {
  const section = card("今日 LLM 调用与 Token");
  const date = node("p", "muted world-date");
  const metrics = node("div", "settings-metrics");
  const values = METRICS.map(([, label]) => {
    const box = node("div", "settings-metric");
    const amount = node("strong", "numerals");
    box.append(node("span", "muted", label), amount);
    metrics.append(box);
    return amount;
  });
  const details = node("details", "settings-subcard");
  details.append(node("summary", "", "按模型用途查看用量"));
  const body = table(details, ["用途", ...METRICS.map(([, label]) => label)], "模型用途用量");
  section.append(date, metrics, details);
  return {
    section,
    update(state) {
      const usage = state.llm_usage_today ?? {};
      date.textContent = usage.date ? `${usage.date} · 现实时间 +08:00` : "现实时间 +08:00";
      METRICS.forEach(([key], index) => { values[index].textContent = usage[key] ?? 0; });
      const purposes = new Map((state.manifest?.llm_purposes ?? []).map(({ key, label }) => [key, label]));
      for (const key of Object.keys(usage.by_purpose ?? {})) {
        if (!purposes.has(key)) purposes.set(key, key);
      }
      body.replaceChildren(...Array.from(purposes, ([key, label]) => {
        const row = node("tr");
        cell(row, label);
        for (const [metric] of METRICS) cell(row, usage.by_purpose?.[key]?.[metric] ?? 0, "numerals");
        return row;
      }));
      details.hidden = purposes.size === 0;
    },
  };
}

/**
 * 表单按保存基线生成补丁，避免重发未改动的旧位置、不可用模型或其他卡带设置。
 * 清单变化时只重建受影响的控件，用字段路径恢复尚未保存的值。
 */
function settingsForm(ui) {
  const form = node("form", "settings-stack");
  const controls = node("fieldset", "settings-settings");
  const clock = card("双时钟与巡航",
    "现实配额与冷却独立于游戏倍率。现实时间（+08:00）管理勿扰、配额、冷却、心跳和闲置反哺。游戏世界日管理日结、日记与自动快照。");
  const clockFields = node("div", "settings-fields");
  ui.cruiseRule = node("p", "muted settings-help");
  clock.append(clockFields, ui.cruiseRule);
  const limits = card("勿扰与主动限频", "勿扰可跨午夜。起止同一时刻时关闭勿扰。");
  const limitFields = node("div", "settings-fields");
  limits.append(limitFields);
  const player = card("玩家档案");
  const playerFields = node("div", "settings-fields");
  player.append(playerFields);
  const models = card("模型用途路由", "每个用途可独立选择模型，设置保存后即时生效。");
  const modelFields = node("div", "settings-fields");
  models.append(modelFields);
  const modules = card("世界卡带", "启停和单个卡带的配置随设置一起保存。");
  const moduleFields = node("div", "settings-pair settings-modules");
  modules.append(moduleFields);
  const mode = card("运行模式", "保存后同步顶栏与调试工具箱。");
  const modeFields = node("div", "settings-fields");
  mode.append(modeFields);
  const pair = node("div", "settings-pair");
  pair.append(clock, limits);
  const identity = node("div", "settings-pair");
  identity.append(player, models);
  controls.append(pair, identity, modules, mode);
  const save = controlButton("✦ 保存设置", true, "submit");
  const dock = node("div", "panel-card settings-actions settings-save");
  dock.append(save);
  form.append(controls, dock);

  const groups = new Map();
  let snapshot;
  let serial = 0;
  let speedBeforeRealtime;
  function paint(group, parent, fields, keepDraft, target = group) {
    const existing = groups.get(group) ?? [];
    const drafts = new Map(keepDraft ? existing.filter((entry) => !Object.is(entry.read(), entry.initial))
      .map((entry) => [JSON.stringify(entry.path), entry.read()]) : []);
    const entries = [];
    parent.replaceChildren();
    function add(where, meta, value, path = [target, meta.key]) {
      const ctl = field(meta, value, "settings-field-" + (++serial));
      const entry = { ...ctl, initial: ctl.read(), path };
      if (drafts.has(JSON.stringify(path))) ctl.set(drafts.get(JSON.stringify(path)));
      where.append(ctl.wrapper);
      entries.push(entry);
      return entry;
    }
    fields(add);
    groups.set(group, entries);
  }
  function worldFields(group, parent, specs, keepDraft) {
    paint(group, parent, (add) => {
      for (const meta of specs) add(parent, meta, snapshot.world_state[meta.key] ?? meta.default);
    }, keepDraft, "world_settings");
  }

  function clockHints() {
    const [mode, speed, , , idle, multiplier] = groups.get("clock");
    speed.input.disabled = mode.read() === "realtime";
    ui.cruiseRule.textContent = `启用后，连续 ${idle.read() || "—"} 小时无玩家活动时按 ${multiplier.read() || "—"} 倍间隔巡航，有效间隔封顶 1440 分钟。私聊或显式操作可恢复常规心跳。后台轮询与演练不刷新玩家活跃时间。`;
  }

  function render(state, { keepDraft = false, all = true, previous } = {}) {
    if (!snapshot) return;
    if (all) {
      worldFields("clock", clockFields, CLOCK_FIELDS, keepDraft);
      const [mode, speed] = groups.get("clock");
      speedBeforeRealtime = speed.read();
      mode.input.addEventListener("change", () => {
        if (mode.read() === "realtime") {
          speedBeforeRealtime = speed.read();
          speed.set(1);
        } else if (speed.input.disabled) speed.set(speedBeforeRealtime);
        clockHints();
      });
      worldFields("limits", limitFields, LIMIT_FIELDS, keepDraft);
      worldFields("mode", modeFields, [
        spec("debug_mode", "开发者调试模式", "bool", { default: false }), LOG_LEVEL,
      ], keepDraft);
      clockHints();
    }
    if (all || previous?.locations !== state.locations) {
      paint("player", playerFields, (add) => {
        for (const meta of PLAYER_FIELDS) {
          const fieldSpec = meta.key === "home_location_id"
            ? { ...meta, options: state.locations.map(({ id, name }) => ({ value: id, label: name })) } : meta;
          add(playerFields, fieldSpec, snapshot.player_profile?.[meta.key] ?? "");
        }
      }, keepDraft, "player_profile");
    }
    if (all || previous?.manifest !== state.manifest || previous?.available_providers !== state.available_providers) {
      paint("models", modelFields, (add) => {
        const timeout = spec("llm_timeout_seconds", "模型单步超时（秒）", "int", {
          default: 120, min_val: 15, max_val: 600,
          description: "包含格式修复重试。世界推演另有 180 秒的整轮时限。",
        });
        add(modelFields, timeout, snapshot.world_state.llm_timeout_seconds ?? timeout.default,
          ["world_settings", timeout.key]);
        const options = [{ value: "", label: "跟随 AstrBot 默认" },
          ...state.available_providers.map(({ id, label }) => ({ value: id, label }))];
        for (const { key, label, desc } of state.manifest?.llm_purposes ?? []) {
          add(modelFields, spec(key, label, "select", { description: desc, options }),
            snapshot.world_state.model_routes?.[key] ?? "", ["world_settings", "model_routes", key]);
        }
        if (!state.manifest?.llm_purposes?.length) modelFields.append(node("p", "muted", "当前没有已注册的模型用途。"));
      }, keepDraft);
    }
    if (all || previous?.manifest !== state.manifest) {
      const open = new Set([...moduleFields.children].filter((item) => item.open).map((item) => item.dataset.moduleId));
      paint("modules", moduleFields, (add) => {
        for (const entry of state.manifest?.modules ?? []) {
          const { id, name, desc, enabled, settings_schema: schema } = entry;
          const details = node("details", "settings-subcard");
          details.dataset.moduleId = id;
          details.open = open.has(id);
          const enabledInSnapshot = snapshot.enabled_modules?.[id] ?? snapshot.world_state.enabled_modules?.[id] ?? enabled;
          const title = node("summary", "", name);
          details.append(title);
          const content = node("div", "settings-stack");
          if (desc) content.append(node("p", "muted", desc));
          const toggle = add(content, spec(id, `启用${name}`, "bool"), enabledInSnapshot, ["enabled_modules", id]);
          const labelToggle = () => { title.textContent = name + (toggle.read() ? " · 启用" : " · 停用"); };
          labelToggle();
          toggle.input.addEventListener("change", labelToggle);
          const saved = (snapshot.module_settings ?? snapshot.world_state.module_settings)?.[id] ?? {};
          for (const meta of schema ?? []) {
            add(content, meta, Object.hasOwn(saved, meta.key) ? saved[meta.key] : meta.default, ["module_settings", id, meta.key]);
          }
          details.append(content);
          moduleFields.append(details);
        }
        if (!moduleFields.childElementCount) moduleFields.append(node("p", "muted", "当前没有已注册的卡带。"));
      }, keepDraft);
    }
  }

  function payload() {
    const patch = {};
    for (const entry of [...groups.values()].flat()) {
      const value = entry.read();
      if (Object.is(value, entry.initial)) continue;
      const path = entry.path;
      const parent = path.slice(0, -1).reduce((target, key) => {
        if (!Object.hasOwn(target, key)) Object.defineProperty(target, key, { value: {}, enumerable: true });
        return target[key];
      }, patch);
      Object.defineProperty(parent, path.at(-1), { value, enumerable: true, writable: true });
    }
    const [mode, speed] = groups.get("clock");
    if (mode.read() === "realtime" && (patch.world_settings?.clock_mode || !Object.is(speed.initial, speed.read()))) {
      patch.world_settings.speed_multiplier = 1;
    }
    if (patch.world_settings?.debug_mode === false) patch.world_settings.dry_run_mode = false;
    return patch;
  }

  clockFields.addEventListener("input", clockHints);
  form.addEventListener("invalid", (event) => {
    const details = event.target.closest("details");
    if (details) details.open = true;
  }, true);
  submit(ui, form, save, ui.settingsLock, async () => {
    const patch = payload();
    controls.disabled = true;
    try {
      await saveSettings(ui, patch, (response) => {
        if (ui.alive()) {
          snapshot = { ...snapshot, ...response };
          render(ui.store.getState());
        }
      });
    } finally {
      controls.disabled = false;
    }
  });
  return {
    form,
    load(data, keepDraft) {
      snapshot = data;
      render(ui.store.getState(), { keepDraft });
    },
    sync(state, previous) {
      if (!snapshot) return;
      if (state.debugEnabled !== previous.debugEnabled) {
        const [debug] = groups.get("mode");
        if (debug.read() === debug.initial) debug.set(state.debugEnabled);
        debug.initial = state.debugEnabled;
        snapshot = { ...snapshot, world_state: { ...snapshot.world_state, debug_mode: state.debugEnabled } };
      }
      render(state, { keepDraft: true, all: false, previous });
    },
  };
}

async function saveSettings(ui, patch, onSaved = null) {
  const response = await ui.api.apiPost("console/settings/save", patch);
  const world = response.world_state;
  ui.store.applyWorldState(world.debug_mode ? world : { ...world, dry_run_mode: false },
    { player_profile: response.player_profile });
  onSaved?.(response);
  if (ui.alive()) ui.toast.success("设置已保存并热生效");
  await announceSync(ui, ui.store.refreshManifest(), ui.store.refreshStatus());
}

/** 向导只替换选中的绑定，保留其余条目和 ext；未保存的凭据不进入共享状态。 */
function bindingWizard(ui) {
  const section = card("VoceChat 绑定向导",
    "为角色准备独立 VoceChat Bot，并在 AstrBot 添加独立平台收信。Docker 网桥示例为 <DOCKER_BRIDGE_IP>:8081；发信地址按本机通道配置填写。");
  const steps = node("ol", "settings-steps");
  ["角色与会话", "Bot 凭据", "人设与主绑定"].forEach((label) => steps.append(node("li", "", label)));
  const form = node("form", "settings-stack");
  const inputs = node("fieldset", "settings-settings");
  const pages = Array.from({ length: 3 }, () => node("div", "settings-stack"));
  const [identity, credentials, behavior] = pages;
  const select = (name, label) => field(spec(name, label, "select"), "", "settings-voce-" + name);
  const role = select("character_id", "目标角色");
  const channel = select("channel_type", "所属通道");
  const entry = select("binding", "编辑已有绑定或新增");
  const session = select("bound_session_umo", "AstrBot 会话");
  const identityFields = node("div", "settings-fields");
  identityFields.append(role.wrapper, channel.wrapper, entry.wrapper, session.wrapper);
  identity.append(identityFields, node("p", "muted settings-help", "会话占用仅作提示。停用项不占用其他角色的会话名额。"));
  const uid = field(spec("bot_uid", "Bot UID", "string", { description: BOT_UID_HELP }), "", "settings-voce-uid");
  uid.input.inputMode = "numeric";
  const target = field(spec("target_id", "目标 ID", "string"), "", "settings-voce-target");
  const key = field(spec("api_key", "私聊 API Key", "string"), "", "settings-voce-key");
  key.input.type = "password";
  key.input.autocomplete = "new-password";
  const keyHint = node("p", "muted settings-help");
  const credentialFields = node("div", "settings-fields");
  credentialFields.append(uid.wrapper, target.wrapper, key.wrapper);
  credentials.append(credentialFields, keyHint);
  const persona = field(spec("persona_mode", "对话人设模式", "select", { options: [
    { value: "takeover", label: "全权接管人设并兼容长期记忆" },
    { value: "append", label: "仅追加世界状态卡" },
  ] }), "takeover", "settings-voce-persona");
  const enabled = field(spec("enabled", "启用绑定", "bool"), true, "settings-voce-enabled");
  const primary = field(spec("is_primary", "设为主绑定", "bool"), false, "settings-voce-primary");
  const behaviorFields = node("div", "settings-fields");
  behaviorFields.append(persona.wrapper, enabled.wrapper, primary.wrapper);
  behavior.append(behaviorFields, node("p", "muted settings-help", "每个角色可有一个启用的主绑定。设为启用的主绑定会替换该角色原有的主绑定标记。"));
  const feedback = node("p");
  feedback.hidden = true;
  feedback.setAttribute("role", "status");
  const actions = node("div", "settings-actions");
  const back = controlButton("上一步");
  const next = controlButton("下一步", true);
  const save = controlButton("保存 VoceChat 绑定", true, "submit");
  actions.append(back, next, save);
  inputs.append(...pages, actions);
  form.append(inputs, feedback);
  section.append(steps, form);

  let characters = [];
  let activeStep = 0;
  let external = ui.store.getState();
  const character = () => characters.find(({ id }) => id === role.read());
  const bindings = () => character()?.channel_bindings ?? [];
  const selected = () => entry.read() === "" ? undefined : bindings()[Number(entry.read())];

  function showStep(index, focus = false) {
    activeStep = index;
    pages.forEach((page, step) => {
      page.hidden = step !== index;
      if (step === index) steps.children[step].setAttribute("aria-current", "step");
      else steps.children[step].removeAttribute("aria-current");
    });
    back.hidden = index === 0;
    next.hidden = index === 2;
    save.hidden = index !== 2;
    if (focus) pages[index].querySelector("input:not(:disabled), select:not(:disabled)")?.focus();
  }

  function showFeedback(message, warning = false) {
    feedback.textContent = message;
    feedback.className = warning ? "settings-warning" : "settings-notice";
    feedback.hidden = !message;
  }

  function syncSession(value) {
    const options = [{ value: "", label: "暂不关联 AstrBot 会话" }];
    const kind = channel.read();
    for (const available of external.available_sessions) {
      if (available.channel_type !== kind) continue;
      const ownerId = available.bound_character_id;
      const owner = characters.find(({ id }) => id === ownerId);
      const occupancy = !ownerId ? "未占用" : ownerId === role.read() ? "当前角色已绑定"
        : `已由 ${owner?.name ?? ownerId} 占用`;
      options.push({ value: available.session_umo, label: `${available.label} · ${occupancy}` });
    }
    setOptions(session.input, options, value);
  }

  function hydrateBinding() {
    const binding = selected();
    syncSession(binding?.bound_session_umo ?? "");
    uid.set(binding?.bot_uid ?? null);
    target.set(binding?.target_id ?? "");
    key.set(binding?.api_key === KEY_MASK ? KEY_MASK : "");
    key.input.placeholder = binding?.api_key === KEY_MASK ? KEY_MASK : "";
    keyHint.textContent = binding?.api_key === KEY_MASK
      ? `密钥 ${KEY_MASK} 表示保留当前绑定的密钥。更换绑定会话时请填写该绑定的 API Key。`
      : "输入独立 Bot 的私聊 API Key。";
    persona.set(binding?.persona_mode ?? "takeover");
    enabled.set(binding?.enabled ?? true);
    primary.set(binding?.is_primary ?? false);
    showFeedback("");
  }

  function syncEntries(value) {
    const matching = bindings().flatMap((binding, index) => binding.channel_type === channel.read()
      ? [{ value: String(index), label: `${binding.bound_session_umo || binding.target_id || "未关联会话"} · ${binding.enabled ? "启用" : "停用"}` }] : []);
    const selection = value ?? matching[0]?.value ?? "";
    setOptions(entry.input, [...matching, { value: "", label: "新增绑定" }], selection);
    hydrateBinding();
  }

  function syncChannels(value) {
    const channels = new Map((external.manifest?.channels ?? [])
      .filter(({ channel_type }) => channel_type.startsWith("vocechat"))
      .map(({ channel_type, label, enabled: active }) => [channel_type, active ? label : `${label} · 已停用`]));
    for (const { channel_type } of [...external.available_sessions, ...bindings()]) {
      if (channel_type.startsWith("vocechat") && !channels.has(channel_type)) channels.set(channel_type, channel_type);
    }
    if (!channels.size) channels.set("vocechat_dm", "VoceChat 私聊");
    const options = Array.from(channels, ([value, label]) => ({ value, label }));
    const currentType = bindings().find(({ channel_type }) => channels.has(channel_type))?.channel_type;
    setOptions(channel.input, options, channels.has(value) ? value : currentType ?? options[0].value);
  }

  function load(data) {
    characters = data.characters ?? external.characters ?? [];
    const roleId = characters.some(({ id }) => id === role.read()) ? role.read() : characters[0]?.id ?? "";
    setOptions(role.input, characters.map(({ id, name }) => ({ value: id, label: name })), roleId);
    role.input.disabled = !characters.length;
    next.disabled = !characters.length;
    syncChannels(channel.read());
    syncEntries();
    showStep(0);
  }

  role.input.addEventListener("change", () => { syncChannels(""); syncEntries(); });
  channel.input.addEventListener("change", () => syncEntries());
  entry.input.addEventListener("change", hydrateBinding);
  back.addEventListener("click", () => showStep(activeStep - 1, true));
  next.addEventListener("click", () => {
    if (activeStep === 1) {
      try {
        parseBotUid(uid.read());
      } catch (error) {
        showFeedback(error.message, true);
        uid.input.focus();
        return;
      }
    }
    showFeedback("");
    showStep(activeStep + 1, true);
  });
  form.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.target instanceof HTMLInputElement && activeStep < 2) {
      event.preventDefault();
      next.click();
    }
  });
  submit(ui, form, save, Symbol("binding"), async () => {
    if (activeStep !== 2 || !character()) return;
    let bot_uid;
    try {
      bot_uid = parseBotUid(uid.read());
    } catch (error) {
      showStep(1);
      showFeedback(error.message, true);
      uid.input.focus();
      return;
    }
    const id = role.read();
    const previous = selected();
    const value = {
      ...previous,
      channel_type: channel.read(), bound_session_umo: session.read(),
      bot_uid,
      target_id: target.read().trim(), api_key: key.read(),
      persona_mode: persona.read(), enabled: enabled.read(), is_primary: primary.read(),
    };
    const position = entry.read() === "" ? bindings().length : Number(entry.read());
    const channel_bindings = [...bindings()];
    channel_bindings[position] = value;
    if (value.enabled && value.is_primary) {
      for (const [index, binding] of channel_bindings.entries()) {
        if (index !== position && binding.enabled && binding.is_primary) {
          channel_bindings[index] = { ...binding, is_primary: false };
        }
      }
    }
    inputs.disabled = true;
    try {
      const result = await ui.api.apiPost("console/mod/world_packs/character/save", { id, channel_bindings });
      if (ui.alive()) {
        const updated = characters.map((item) => item.id === id ? result.character : item);
        load({ characters: updated });
        syncEntries(String(position));
        showFeedback("VoceChat 绑定已保存。");
        ui.toast.success("VoceChat 绑定已保存");
      }
      await announceSync(ui, rebootstrap(ui.store), ui.refreshBindings());
    } finally {
      inputs.disabled = false;
    }
  }, (error, message) => {
    const hints = {
      SESSION_BINDING_CONFLICT: "会话绑定冲突，请检查会话占用或同角色的重复绑定。",
      INVALID_CHANNEL_BINDING: "通道绑定无效，请检查 Bot UID、目标、密钥及主绑定。",
    };
    const hint = hints[error?.code];
    showFeedback(hint ? `${hint} ${message}` : message, true);
  });

  showStep(0);
  return {
    section, load,
    // 成功刷新不重开向导。新开编辑时使用刷新后的脱敏绑定与最新会话占用。
    refresh(data) {
      characters = data.characters ?? characters;
      syncSession(session.read());
    },
    sync(state) {
      const previous = external;
      external = state;
      if (previous.available_sessions !== state.available_sessions) syncSession(session.read());
      if (previous.manifest !== state.manifest) syncChannels(channel.read());
    },
  };
}

function downloadJson(data, filename) {
  const blob = new Blob([JSON.stringify(data, null, 2) + "\n"], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = node("a");
  anchor.href = url;
  anchor.download = filename;
  try {
    document.body.append(anchor);
    anchor.click();
  } finally {
    anchor.remove();
    URL.revokeObjectURL(url);
  }
}

function timeMachine(ui) {
  const section = card("时光机与世界导出", "自动快照仅保留最近 14 份滚删，手动与读档前安全备份不参与自动淘汰。");
  const form = node("form", "settings-stack");
  const label = field(spec("label", "手动快照名称", "string", { required: true }), "", "settings-snapshot-label");
  const actions = node("div", "settings-actions");
  const create = controlButton("创建手动快照", false, "submit");
  const refresh = controlButton("刷新快照");
  actions.append(create, refresh);
  form.append(label.wrapper, actions);
  const feedback = node("p", "settings-notice");
  feedback.hidden = true;
  feedback.setAttribute("role", "status");
  const warnings = node("ul");
  warnings.hidden = true;
  const items = node("div");
  const empty = node("p", "muted", "正在读取快照…");
  const body = table(items, ["快照", "记录时间", "操作"], "时光机快照");
  const exportActions = node("div", "settings-actions");
  const exportButton = controlButton("导出世界内容包");
  exportActions.append(exportButton);
  const controls = node("fieldset", "settings-settings");
  controls.append(form, feedback, warnings, empty, items);
  section.append(controls, exportActions,
    node("p", "muted settings-help", "导出为 JSON，角色通道绑定为空，不含密钥。上传素材仅导出引用。"));
  let records = [];
  let loaded = false;
  const lock = Symbol("snapshots");
  const withControlsLocked = (action) => async () => {
    controls.disabled = true;
    try {
      await action();
    } finally {
      controls.disabled = false;
    }
  };

  function paint() {
    empty.textContent = loaded ? "暂无快照。" : "暂未读取快照，可手动刷新。";
    empty.hidden = records.length > 0;
    items.hidden = !records.length;
    body.replaceChildren(...records.map((item) => {
      const row = node("tr");
      const summary = cell(row, "");
      summary.append(node("strong", "", item.label), node("p", "muted settings-snapshot-status", item.is_auto ? "自动" : "手动"));
      const stamp = cell(row, item.created_at_iso, "world-date");
      stamp.append(node("p", "muted world-tick", `Tick ${item.tick_count}`));
      const rowActions = node("div", "settings-actions");
      const restore = controlButton("恢复");
      bind(ui, restore, lock, withControlsLocked(async () => {
        if (!await ui.utils.confirmAction(
          `恢复「${item.label}」？读档会先创建安全备份，仅回滚剧情。模型设置、演练模式、Bot 密钥、已上传素材及已送达记录保留。`,
          { title: "恢复快照", confirmLabel: "恢复" },
        ) || !ui.alive()) return;
        const result = await ui.api.apiPost("console/snapshots/restore", { snapshot_id: item.id });
        if (ui.alive()) {
          feedback.textContent = `已恢复快照。读档前安全备份 ID：${result.backup_id}`;
          feedback.hidden = false;
          warnings.replaceChildren(...(result.warnings ?? []).map((warning) => node("li", "settings-warning", warning)));
          warnings.hidden = !warnings.childElementCount;
          ui.toast.success(feedback.textContent);
        }
        await announceSync(ui, rebootstrap(ui.store).then(() => ui.store.refreshStatus()), ui.reloadSettings(true), load());
      }));
      const remove = controlButton("删除");
      if (item.is_auto) {
        remove.disabled = true;
        rowActions.append(restore, remove, node("span", "muted settings-help", "自动快照受保护"));
      } else {
        rowActions.append(restore, remove);
      }
      // 自动项在正常 UI 中禁用删除。接口仍可能拒绝刚更新类型的列表项。
      bind(ui, remove, lock, withControlsLocked(async () => {
        if (!await ui.utils.confirmAction(`删除「${item.label}」？删除后无法恢复。`,
          { title: "删除快照", confirmLabel: "删除" }) || !ui.alive()) return;
        const result = await ui.api.apiPost("console/snapshots/delete", { snapshot_id: item.id });
        if (!ui.alive()) return;
        records = records.filter(({ id }) => id !== result.deleted_id);
        paint();
        ui.toast.success("快照已删除");
      }));
      cell(row, "").append(rowActions);
      return row;
    }));
  }

  async function load() {
    const data = await ui.api.apiGet("console/snapshots");
    if (!ui.alive()) return;
    records = data.items;
    loaded = true;
    paint();
  }

  submit(ui, form, create, lock, withControlsLocked(async () => {
    const name = label.read().trim();
    if (!name) {
      ui.toast.error("请输入快照名称");
      return;
    }
    const result = await ui.api.apiPost("console/snapshots/create", { label: name });
    if (!ui.alive()) return;
    records = [result.snapshot, ...records];
    loaded = true;
    if (label.read().trim() === name) label.set("");
    paint();
    ui.toast.success("已创建手动快照");
  }));
  bind(ui, refresh, lock, withControlsLocked(load));
  bind(ui, exportButton, Symbol("world export"), async () => {
    const data = await ui.api.apiGet("console/mod/world_packs/export");
    if (!ui.alive()) return;
    const exported = {
      ...data,
      characters: data.characters.map((character) => ({ ...character, channel_bindings: [] })),
    };
    downloadJson(exported, "solaris-world-pack.json");
    ui.toast.success("已开始下载世界内容包");
  });
  items.hidden = true;
  return { section, init: () => run(ui, lock, null, withControlsLocked(load), paint) };
}

async function tick(ui, body, showResult) {
  const result = await ui.api.apiPost(DIRECTOR + "tick", body);
  if (!result.preview_only) {
    const world = ui.store.getState().world_state;
    if (world) ui.store.applyWorldState({
      ...world, tick_count: result.tick_count,
      world_time_iso: result.event?.world_time_iso ?? world.world_time_iso,
    });
  }
  if (ui.alive()) {
    if (result.preview_only) ui.toast.info("演练预览已生成，世界未推进");
    else ui.toast.success(`世界已推进至 Tick ${result.tick_count}`);
  }
  showResult?.(result);
  if (!result.preview_only) await announceSync(ui, ui.store.refreshStatus());
}

function diagnostic(container, result) {
  container.hidden = false;
  container.className = result.ok ? "settings-subcard settings-stack" : "settings-subcard settings-stack settings-warning";
  const meta = `耗时 ${result.latency_ms ?? 0} ms`
    + (Object.hasOwn(result, "provider_id") ? ` · 模型提供方 ${result.provider_id || "未选中"}` : "");
  container.replaceChildren(node("strong", "", result.ok ? "探测通过" : "探测未通过"),
    node("p", "", result.detail_zh), node("p", "muted numerals", meta));
  if (result.sample_preview) container.append(node("pre", "settings-code", result.sample_preview));
  if (result.usage) {
    const usage = node("details");
    usage.append(node("summary", "", "探测用量"),
      node("p", "numerals", METRICS.slice(1).map(([key, label]) => `${label} ${result.usage[key] ?? 0}`).join(" · ")));
    container.append(usage);
  }
}

async function copyJson(value) {
  try {
    await navigator.clipboard.writeText(JSON.stringify(value, null, 2));
  } catch {
    // 宿主 iframe 可能限制 Clipboard API。通过用户点击触发的选区复制兼容该场景。
    const input = node("textarea", "settings-code");
    input.value = JSON.stringify(value, null, 2);
    input.style.position = "fixed";
    input.style.inset = "0 auto auto 0";
    input.style.opacity = "0";
    const previous = document.activeElement;
    document.body.append(input);
    input.select();
    try {
      if (!document.execCommand("copy")) throw new Error("无法访问剪贴板，请展开日志后手动复制");
    } finally {
      input.remove();
      previous?.focus();
    }
  }
}

function logConsole(ui, allowed, debugRun) {
  const section = card("实时运行日志", "筛选和复制脱敏记录。切换到其他页面时暂停刷新。");
  const form = node("form", "settings-stack");
  const fields = node("div", "settings-fields");
  const specs = [
    spec("level", "日志级别", "select", { options: [{ value: "", label: "全部级别" }, ...choices(LEVELS)] }),
    spec("module", "卡带或模块", "string"), spec("trace_id", "Trace ID", "string"),
    spec("keyword", "关键词", "string"), spec("limit", "条数上限", "int", { min_val: 1, max_val: 500 }),
  ];
  const filters = Object.fromEntries(specs.map((meta) => {
    const control = field(meta, meta.key === "limit" ? 100 : "", "settings-log-" + meta.key);
    fields.append(control.wrapper);
    return [meta.key, control];
  }));
  const actions = node("div", "settings-actions");
  const search = controlButton("筛选并刷新", false, "submit");
  const reset = controlButton("重置筛选");
  const copyRecent = controlButton("复制近 24 小时报错");
  const exportButton = controlButton("导出脱敏排障包");
  const clearView = controlButton("仅清空当前日志视图");
  const archive = controlButton("归档并清空");
  actions.append(search, reset, copyRecent, exportButton, clearView, archive);
  form.append(fields, actions);
  const metrics = node("p", "muted numerals");
  const feedback = node("p", "settings-notice");
  feedback.hidden = true;
  feedback.setAttribute("role", "status");
  const error = node("p", "settings-warning");
  error.hidden = true;
  error.setAttribute("role", "status");
  const list = node("div", "settings-stack");
  section.append(form, metrics, feedback, error, list);

  let query = { limit: 100 };
  let signature;
  let generation = 0;
  let pending = false;
  let clearing = false;
  const filterLock = Symbol("log filter");
  const clearLock = Symbol("log clear");

  function paint(data) {
    metrics.textContent = `近 24 小时报错 ${data.recent_error_count ?? 0} 条 · 当前日志文件 ${data.log_file_size_bytes ?? 0} 字节`;
    const next = JSON.stringify(data.items);
    if (next === signature) return;
    signature = next;
    const expanded = new Set([...list.children].filter((item) => item.open).map((item) => item.dataset.record));
    list.replaceChildren(...data.items.map((item) => {
      const row = node("details", "settings-subcard settings-log");
      row.dataset.record = JSON.stringify([item.ts_iso, item.module, item.event, item.trace_id, item.message]);
      row.open = expanded.has(row.dataset.record);
      const summary = node("summary");
      summary.append(node("span", item.level === "ERROR" ? "settings-warning" : "", item.level),
        document.createTextNode(` · ${item.module} · ${item.message}`));
      const detail = node("div", "settings-log-details");
      detail.append(node("p", "muted numerals", item.ts_iso), node("p", "muted", item.event));
      if (item.trace_id) detail.append(node("p", "muted numerals", `Trace ID · ${item.trace_id}`));
      if (item.detail && Object.keys(item.detail).length) detail.append(node("pre", "settings-code", JSON.stringify(item.detail, null, 2)));
      if (item.traceback) detail.append(node("pre", "settings-code", item.traceback));
      const rowActions = node("div", "settings-actions");
      const copy = controlButton("复制本条 JSON");
      bind(ui, copy, copy, () => debugRun(async () => {
        await copyJson(item);
        if (allowed()) ui.toast.success("已复制日志 JSON");
      }));
      rowActions.append(copy);
      if (item.trace_id) {
        const trace = controlButton("追踪此链路");
        bind(ui, trace, filterLock, () => debugRun(async () => {
          for (const [key, control] of Object.entries(filters)) {
            control.set(key === "trace_id" ? item.trace_id : key === "limit" ? 500 : "");
          }
          await applyFilters();
          if (allowed()) filters.trace_id.input.focus();
        }));
        rowActions.append(trace);
      }
      detail.append(rowActions);
      row.append(summary, detail);
      return row;
    }));
    if (!data.items.length) list.append(node("p", "muted", "没有符合筛选条件的日志。"));
  }

  async function load({ automatic = false } = {}) {
    if (!allowed() || clearing || (automatic && pending)) return;
    const version = ++generation;
    pending = true;
    try {
      const data = await ui.api.apiGet(DEBUG + "logs", query);
      if (version === generation && allowed()) {
        paint(data);
        error.hidden = true;
      }
    } catch (failure) {
      if (version !== generation || !allowed()) return;
      error.textContent = localized(failure);
      error.hidden = false;
      if (!automatic) throw failure;
    } finally {
      if (version === generation) pending = false;
    }
  }

  function applyFilters() {
    query = Object.fromEntries(Object.entries(filters).flatMap(([key, control]) => {
      const value = control.read();
      return key === "limit" || value.trim() ? [[key, key === "limit" ? value : value.trim()]] : [];
    }));
    return load();
  }

  submit(ui, form, search, filterLock, () => debugRun(applyFilters));
  bind(ui, reset, filterLock, () => debugRun(async () => {
    for (const [key, control] of Object.entries(filters)) control.set(key === "limit" ? 100 : "");
    await applyFilters();
  }));
  bind(ui, copyRecent, Symbol("copy errors"), () => debugRun(async () => {
    const data = await ui.api.apiGet(DEBUG + "logs/export");
    if (!allowed()) return;
    const recent = data.error_summary.recent_errors;
    if (!recent.length) {
      ui.toast.info("近 24 小时没有可复制的报错");
      return;
    }
    await copyJson(recent);
    if (allowed()) ui.toast.success("已复制近 24 小时报错");
  }));
  bind(ui, exportButton, Symbol("log export"), () => debugRun(async () => {
    const data = await ui.api.apiGet(DEBUG + "logs/export");
    if (!allowed()) return;
    const payload = Object.fromEntries(LOG_EXPORT_FIELDS.map((key) => [key, data[key]]));
    if (Object.values(payload).includes(undefined)) throw new Error("排障包缺少必要字段，无法下载");
    downloadJson(payload, "solaris-diagnostics.json");
    ui.toast.success("已开始下载脱敏排障包");
  }));
  for (const [button, archiveLogs] of [[clearView, false], [archive, true]]) {
    bind(ui, button, clearLock, () => debugRun(async () => {
      const message = archiveLogs ? "归档当前日志文件并开启新日志，同时清空当前视图？"
        : "仅清空当前日志视图，磁盘历史保留，已清记录不会重新载入。继续吗？";
      if (!await ui.utils.confirmAction(message, { title: button.textContent, confirmLabel: "清空" }) || !allowed()) return;
      clearing = true;
      generation += 1;
      pending = false;
      let result;
      try {
        result = await ui.api.apiPost(DEBUG + "logs/clear", { archive: archiveLogs });
      } finally {
        clearing = false;
      }
      if (!allowed()) return;
      const count = `已清空 ${result.cleared_count} 条记录`;
      feedback.textContent = result.archived_file ? `${count} · 归档文件 ${result.archived_file}` : count;
      feedback.hidden = false;
      error.hidden = true;
      paint({ items: [], recent_error_count: 0, log_file_size_bytes: 0 });
      ui.toast.success(feedback.textContent);
      await announceSync(ui, load(), ui.store.refreshStatus());
    }));
  }

  const poll = () => {
    if (!document.hidden) void load({ automatic: true });
  };
  const timer = setInterval(poll, 12000);
  document.addEventListener("visibilitychange", poll);
  return {
    section, poll,
    dispose() {
      generation += 1;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", poll);
    },
  };
}

function debugTools(ui) {
  let active = true;
  const allowed = () => active && ui.alive() && ui.store.getState().debugEnabled === true;
  const debugRun = async (action) => {
    if (allowed()) await action();
  };
  const section = card("开发者调试工具箱");
  const dryRun = checkbox("全局演练模式");
  const drySave = controlButton("保存演练模式");
  const dryActions = node("div", "settings-actions");
  dryActions.append(dryRun.wrapper, drySave);
  const dryStatus = node("p", "muted settings-help");
  section.append(dryActions, dryStatus, node("p", "muted",
    "演练仅生成预览，不落盘、不发消息，可能消耗上游模型额度。强制主动遵循勿扰、资格、配额和冷却；全局演练关闭时可能实际发送。运行日志级别可在运行模式中调整。"));
  bind(ui, drySave, ui.settingsLock, () => debugRun(async () => {
    const value = dryRun.input.checked;
    dryRun.input.disabled = true;
    try {
      await saveSettings(ui, { world_settings: { dry_run_mode: value } });
    } finally {
      dryRun.input.disabled = false;
    }
  }));

  const director = node("div", "settings-actions");
  const preview = node("div", "settings-subcard settings-stack");
  preview.hidden = true;
  preview.setAttribute("role", "status");
  function paintPreview(message, event, traceId) {
    if (!allowed()) return;
    preview.hidden = false;
    preview.replaceChildren(node("strong", "", message));
    if (event?.title) preview.append(node("p", "", event.title));
    if (event?.summary) preview.append(node("p", "", event.summary));
    if (traceId) preview.append(node("p", "muted numerals", `Trace ID · ${traceId}`));
  }
  for (const [title, body] of [
    ["普通推进", {}], ["演练预览", { dry_run: true }], ["强制主动联系", { force_proactive: true }],
  ]) {
    const button = controlButton(title);
    bind(ui, button, ui.tickLock, () => debugRun(() => tick(ui, body, (result) => {
      paintPreview(result.preview_only ? "演练预览 · 世界未推进" : `已提交 Tick ${result.tick_count}`,
        result.event, result.trace_id);
    })));
    director.append(button);
  }
  for (const [title, action] of [["触发序幕", "trigger"], ["重置序幕", "reset"]]) {
    const button = controlButton(title);
    bind(ui, button, ui.tickLock, () => debugRun(async () => {
      if (action === "reset" && (!await ui.utils.confirmAction("重置序幕完成标记，保留历史记录。继续吗？",
        { title, confirmLabel: "重置" }) || !allowed())) return;
      const result = await ui.api.apiPost(DIRECTOR + "prologue", { action });
      const dryRun = result.delivery_status === "dry_run";
      if (!dryRun) {
        const world = ui.store.getState().world_state;
        if (world) ui.store.applyWorldState({
          ...world, prologue_completed: result.prologue_completed,
          tick_count: result.event?.tick_id ?? world.tick_count,
          world_time_iso: result.event?.world_time_iso ?? world.world_time_iso,
        });
      }
      const message = action === "reset" ? "序幕完成标记已重置" : dryRun ? "序幕演练预览已生成" : "序幕已触发";
      paintPreview(message, result.event);
      if (allowed()) ui.toast[dryRun ? "info" : "success"](message);
      if (!dryRun) await announceSync(ui, ui.store.refreshStatus());
    }));
    director.append(button);
  }
  section.append(director, preview);

  const channelForm = node("form", "settings-subcard settings-stack");
  const modelForm = node("form", "settings-subcard settings-stack");
  const makeSelect = (key, label) => field(spec(key, label, "select"), "", "settings-probe-" + key);
  const character = makeSelect("character_id", "探测角色");
  const binding = makeSelect("binding_index", "通道绑定");
  const purpose = makeSelect("purpose", "模型用途");
  const handshake = checkbox("发送握手测试消息");
  const testChannel = controlButton("测试通道", false, "submit");
  const testModel = controlButton("测试模型", false, "submit");
  const channelResult = node("div");
  const modelResult = node("div");
  for (const target of [channelResult, modelResult]) {
    target.hidden = true;
    target.setAttribute("role", "status");
  }
  channelForm.append(node("h3", "", "通道连通测试"), character.wrapper, binding.wrapper, handshake.wrapper,
    node("p", "muted settings-help", "启用握手会向该会话发一条测试消息。"), testChannel, channelResult);
  modelForm.append(node("h3", "", "模型用途测试"), purpose.wrapper, testModel, modelResult);
  const probes = node("div", "settings-pair");
  probes.append(channelForm, modelForm);
  section.append(probes);
  const probe = (form, button, route, body, result) => submit(ui, form, button, button, () => debugRun(async () => {
    const response = await ui.api.apiPost(DEBUG + route, body());
    if (allowed()) diagnostic(result, response);
  }));
  submit(ui, channelForm, testChannel, testChannel, () => debugRun(async () => {
    const character_id = character.read();
    const index = binding.read() === "" ? null : Number(binding.read());
    const entries = characters.find(({ id }) => id === character_id)?.channel_bindings ?? [];
    const enabled = entries.filter((entry) => entry.enabled);
    const selected = index === null ? enabled.find((entry) => entry.is_primary) ?? enabled[0] : entries[index];
    if (selected?.enabled && selected.channel_type === "vocechat_dm" && selected.bot_uid == null) {
      diagnostic(channelResult, { ok: false, detail_zh: "角色 Bot UID 在连通测试和握手消息中必填。请先保存该绑定的 Bot UID。" });
      return;
    }
    const response = await ui.api.apiPost(DEBUG + "channel/test", {
      character_id,
      ...(index !== null ? { binding_index: index } : {}),
      send_handshake: handshake.input.checked,
    });
    if (allowed()) diagnostic(channelResult, response);
  }));
  probe(modelForm, testModel, "llm/test", () => ({ purpose: purpose.read() }), modelResult);

  let characters;
  function refreshBindings() {
    const selected = characters.find(({ id }) => id === character.read());
    const options = [{ value: "", label: "使用启用的主绑定或首个启用绑定" }];
    (selected?.channel_bindings ?? []).forEach((item, index) => {
      if (item.enabled) options.push({ value: String(index),
        label: `${item.channel_type} · ${item.bound_session_umo || item.target_id || index}` });
    });
    const value = binding.read();
    setOptions(binding.input, options, options.some((item) => item.value === value) ? value : "");
  }
  character.input.addEventListener("change", () => { binding.set(""); refreshBindings(); });

  const logs = logConsole(ui, allowed, debugRun);
  const root = node("div", "settings-stack");
  root.append(section, logs.section);

  function sync(state, previous = {}) {
    if (previous.world_state?.dry_run_mode !== state.world_state?.dry_run_mode) {
      dryRun.input.checked = state.world_state?.dry_run_mode === true;
      dryStatus.textContent = dryRun.input.checked ? "全局演练已开启。普通推进与触发序幕也只返回预览。"
        : "全局演练已关闭。";
    }
    if (!characters || previous.characters !== state.characters) {
      characters = state.characters;
      const options = characters.map(({ id, name }) => ({ value: id, label: name }));
      const value = character.read();
      setOptions(character.input, options, characters.some(({ id }) => id === value) ? value : characters[0]?.id ?? "");
      testChannel.disabled = !characters.length;
      refreshBindings();
    }
    if (previous.manifest !== state.manifest) {
      const options = (state.manifest?.llm_purposes ?? []).map(({ key, label }) => ({ value: key, label }));
      const value = purpose.read();
      setOptions(purpose.input, options, options.some((item) => item.value === value) ? value : options[0]?.value ?? "");
      testModel.disabled = !options.length;
    }
  }
  sync(ui.store.getState());
  logs.poll();
  return {
    root, sync,
    dispose() {
      active = false;
      logs.dispose();
      root.remove();
    },
  };
}

export async function mount(container, { api, store, toast, utils }) {
  await unmount();
  if (utils.signal?.aborted) return;
  const element = node("div", "panel-settings");
  const style = document.querySelector('style[data-panel-style="settings"]') ?? node("style");
  style.dataset.panelStyle = "settings";
  style.textContent = STYLES;
  if (!style.isConnected) document.head.append(style);
  container.append(element);
  const ui = { api, store, toast, utils, settingsLock: Symbol("settings save"), tickLock: Symbol("tick") };
  ui.alive = () => current?.ui === ui && !utils.signal?.aborted;
  const hero = node("header", "panel-card settings-summary");
  const badges = node("div", "settings-actions");
  ui.cruise = node("span", "badge numerals");
  badges.append(ui.cruise);
  ui.recentErrors = node("p", "settings-warning");
  ui.recentErrors.setAttribute("role", "status");
  ui.globalPreview = node("p", "settings-notice", "全局演练已开启，普通推进仅生成预览。");
  const advance = controlButton("推进一次演化");
  const commands = node("div", "settings-actions");
  commands.append(advance);
  hero.append(node("h1", "", "设置中心"), badges, ui.recentErrors, ui.globalPreview, commands);
  bind(ui, advance, ui.tickLock, () => tick(ui, {}));

  const usage = usagePanel();
  const settings = settingsForm(ui);
  const wizard = bindingWizard(ui);
  const snapshots = timeMachine(ui);
  const ops = node("div", "settings-pair");
  ops.append(wizard.section, snapshots.section);
  const loading = card("正在载入设置");
  loading.setAttribute("role", "status");
  loading.append(node("div", "skeleton-line"), node("div", "skeleton-line"));
  const retry = controlButton("重新读取设置");
  retry.hidden = true;
  const retryActions = node("div", "settings-actions");
  retryActions.append(retry);
  loading.append(retryActions);
  settings.form.hidden = true;
  wizard.section.hidden = true;

  let debug;
  let settingsRequest = 0;
  let bindingsRequest = 0;
  async function loadSettings({ preserve = false, bindingsOnly = false } = {}) {
    const bindingVersion = ++bindingsRequest;
    const settingsVersion = bindingsOnly ? settingsRequest : ++settingsRequest;
    const data = await api.apiGet("console/settings");
    if (!ui.alive()) return;
    if (bindingsOnly) {
      if (bindingVersion === bindingsRequest) wizard.refresh(data);
      return;
    }
    if (settingsVersion !== settingsRequest) return;
    settings.load(data, preserve);
    if (bindingVersion === bindingsRequest) wizard.load(data);
    settings.form.hidden = false;
    wizard.section.hidden = false;
    loading.hidden = true;
  }

  ui.reloadSettings = (preserve) => loadSettings({ preserve });
  ui.refreshBindings = () => loadSettings({ bindingsOnly: true });

  function onSettingsError(_error, message) {
    loading.firstElementChild.textContent = "暂时无法读取设置";
    loading.replaceChildren(loading.firstElementChild, node("p", "settings-warning", message), retryActions);
    retry.hidden = false;
  }
  const loadLock = Symbol("settings load");
  bind(ui, retry, loadLock, () => loadSettings(), onSettingsError);
  element.append(hero, usage.section, loading, settings.form, ops);
  const update = (state, previous = {}) => {
    if (!ui.alive()) return;
    updateSummary(ui, state);
    if (state.llm_usage_today !== previous.llm_usage_today || state.manifest !== previous.manifest || !previous.world_state) {
      usage.update(state);
    }
    if (state.manifest !== previous.manifest || state.available_providers !== previous.available_providers
      || state.locations !== previous.locations || state.debugEnabled !== previous.debugEnabled) settings.sync(state, previous);
    wizard.sync(state);
    if (state.debugEnabled === true) {
      if (debug) debug.sync(state, previous);
      else {
        debug = debugTools(ui);
        element.append(debug.root);
      }
    } else if (debug) {
      debug.dispose();
      debug = undefined;
    }
  };

  const unsubscribe = store.subscribe(update);
  const dispose = () => {
    unsubscribe();
    debug?.dispose();
    element.remove();
    style.remove();
    utils.signal?.removeEventListener("abort", dispose);
    if (current?.ui === ui) current = undefined;
  };
  current = { ui, dispose };
  utils.signal?.addEventListener("abort", dispose, { once: true });
  update(store.getState());
  await Promise.all([
    run(ui, loadLock, null, () => loadSettings(), onSettingsError),
    snapshots.init(),
  ]);
}

export async function unmount() {
  current?.dispose();
}
