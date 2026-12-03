/**
 * 内容编译与审批。采集、正式写入和最终字段校验全部经由 Bridge。
 * 面板只保留本次挂载的输入、草案分页和编辑状态。
 */
const route = "console/mod/content_compiler/";
const statuses = { pending: "待审批", committed: "已入库", discarded: "已丢弃" };
const draftTypes = {
  region: { label: "大区", collection: "regions", fields: {
    name: "大区名称", description: "大区描述", theme_accent: "主题主色", theme_secondary: "主题辅色",
    background_image_url: "底图地址", locations: "地点", source_urls: "资料链接", ext: "扩展资料",
  } },
  character: { label: "角色", collection: "characters", fields: {
    name: "角色姓名", title: "称号", personality: "性格与人设", origin_type: "出身类型", origin_world: "原生世界",
    arrival_context: "到来背景", world_knowledge: "世界认知", stage_guidelines: "关系阶段指引",
    cross_world_hooks: "跨世界剧情伏笔", schedule_hints: "日程提示", visual: "视觉档案",
    current_location_id: "当前地点 ID", mood: "心情", mood_score: "心情分值", energy: "精力",
    resonance_stability: "共鸣稳定度", current_activity: "当前活动", inner_monologue: "内心独白",
    short_term_goal: "短期目标", aftermath_hook: "后续伏笔", ext: "扩展资料",
  } },
  story_arc: { label: "暗线", collection: "active_arcs", fields: {
    title: "暗线标题", premise: "剧情前提", status: "暗线状态", progress: "进度", involved_characters: "牵涉角色",
    current_beat: "当前节点", next_foreshadowing: "下步伏笔", ext: "扩展资料",
  } },
};
const sourceKinds = {
  query: ["搜索关键词", "例如：归潮港的地理与历史", "填入希望检索的关键词或问题。"],
  url: ["Wiki 网页链接", "https://…", "填入 HTTP 或 HTTPS 链接，由服务端检查并读取。"],
  text: ["视频文稿", "在此粘贴字幕或剧情文稿", "直接粘贴文本，无需提供视频链接。"],
};
const errors = {
  INVALID_COMPILER_INPUT: "请检查草案类型、资料来源和输入内容。",
  SOURCE_URL_REJECTED: "此链接无法通过采集校验，请检查 HTTP 或 HTTPS 地址。",
  SOURCE_FETCH_FAILED: "读取资料失败，请检查来源是否可访问后重试。",
  COMPILATION_FAILED: "资料未能编译为有效草案，请调整输入后重试。",
  MODULE_DISABLED: "内容编译器已停用，请在设置中心启用。",
  INVALID_REQUEST: "请求参数无效，请检查后重试。",
  INVALID_DRAFT_PAYLOAD: "草案内容格式或取值不符合要求，请检查编辑内容。",
  COMPILER_FIELD_FORBIDDEN: "草案涉及受系统保护的字段，请在角色档案中单独配置。",
  DRAFT_NOT_FOUND: "未找到此草案，当前编辑已保留。",
  DRAFT_NOT_PENDING: "此草案已处理，当前编辑已保留。",
  LOCKED_FIELD_CONFLICT: "人工锁定字段发生冲突，当前编辑已保留。",
};
const operations = { add: "＋ 新增", replace: "↔ 修改", remove: "− 移除" };
const protectedFields = new Set(["channel_bindings", "active_tier"]);
const longFields = new Set(["description", "personality", "arrival_context", "cross_world_hooks",
  "inner_monologue", "premise", "current_beat", "next_foreshadowing"]);
const lockedLabel = "🔒 人工已锁 · 仅建议不覆盖";
let disposePanel;

const styles = `
.panel-compiler { display: grid; gap: var(--space-2); }
.panel-compiler .compiler-title { font-size: clamp(26px, 3vw, 40px); line-height: 1.25; }
.panel-compiler .compiler-heading { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: var(--space-1); }
.panel-compiler .compiler-heading h2 { font-size: 20px; }
.panel-compiler .compiler-top, .panel-compiler .compiler-review-grid {
  display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  align-items: start; gap: var(--space-2);
}
.panel-compiler .compiler-card { background: var(--surface-solid); padding: var(--space-2); display: grid; gap: var(--space-2); }
.panel-compiler .compiler-toolbar, .panel-compiler .compiler-actions, .panel-compiler .compiler-draft-meta {
  display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1);
}
.panel-compiler .compiler-actions { justify-content: flex-end; }
.panel-compiler .compiler-actions .control { min-height: 44px; }
.panel-compiler .compiler-source-form, .panel-compiler .compiler-fields, .panel-compiler .compiler-field {
  display: grid; gap: var(--space-1);
}
.panel-compiler .compiler-choices { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-1); }
.panel-compiler .compiler-field label, .panel-compiler label.compiler-field > span:first-child { font-weight: 650; }
.panel-compiler .compiler-field .control { width: 100%; border-radius: var(--radius-sm); }
.panel-compiler .compiler-field textarea {
  resize: vertical; display: block; padding: var(--space-1); overflow-wrap: anywhere;
}
.panel-compiler .compiler-field textarea::placeholder { color: var(--text-muted); opacity: 1; }
.panel-compiler .compiler-field .compiler-json, .panel-compiler code, .panel-compiler pre {
  font-family: ui-monospace, Consolas, monospace; font-size: 13px;
}
.panel-compiler .compiler-list {
  list-style: none; margin: 0; padding: 4px; max-height: 276px; overflow: auto;
  display: grid; gap: var(--space-1);
}
.panel-compiler .compiler-draft {
  width: 100%; display: grid; gap: 2px; text-align: start; white-space: normal;
  padding: var(--space-1); border-radius: var(--radius-sm);
}
.panel-compiler .compiler-draft[aria-current="true"] {
  background: var(--selected-bg); color: var(--selected-text); border-color: var(--inset-line);
}
.panel-compiler .compiler-draft[aria-current="true"] .muted { color: inherit; }
.panel-compiler .compiler-draft-meta { font-size: 12px; }
.panel-compiler .compiler-badge { white-space: normal; }
.panel-compiler .compiler-lock { background: var(--selected-bg); color: var(--selected-text); }
.panel-compiler .compiler-rule {
  padding: var(--space-1); border-inline-start: 2px solid var(--inset-line); background: var(--control-bg);
}
.panel-compiler .compiler-text { white-space: pre-wrap; overflow-wrap: anywhere; }
.panel-compiler .compiler-diff { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-1); }
.panel-compiler .compiler-diff-row {
  display: grid; gap: var(--space-1); padding: var(--space-1);
  border: var(--hairline) solid var(--line-subtle); border-radius: var(--radius-sm); background: var(--surface-solid);
}
.panel-compiler .compiler-values { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-1); }
.panel-compiler .compiler-value { padding: var(--space-1); border-radius: var(--radius-sm); background: var(--control-bg); }
.panel-compiler pre { margin: 4px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.panel-compiler details > summary { cursor: pointer; }
.panel-compiler details > .compiler-fields { margin-block-start: var(--space-1); }
.panel-compiler .compiler-error { color: var(--danger); }
.panel-compiler .compiler-note-list { margin: 0; padding-inline-start: var(--space-3); }
@media (max-width: 880px) {
  .panel-compiler .compiler-top, .panel-compiler .compiler-review-grid { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 440px) {
  .panel-compiler .compiler-choices { grid-template-columns: minmax(0, 1fr); }
  .panel-compiler .compiler-card { padding: var(--space-1); }
}
`;

function element(tag, className = "", value = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = value;
  return node;
}

function button(label, primary = false) {
  const node = element("button", primary ? "control primary-button" : "control", label);
  node.type = "button";
  return node;
}

function own(object, key) {
  return object != null && Object.hasOwn(object, key) ? object[key] : undefined;
}

function jsonObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function equalJson(a, b) {
  if (a === b) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length
    && keys.every((key) => Object.hasOwn(b, key) && equalJson(a[key], b[key]));
}

function pointerSegment(segment) {
  return segment.replace(/~/g, "~0").replace(/\//g, "~1");
}

function rootField(path) {
  return path.split("/")[1]?.replace(/~1/g, "/").replace(/~0/g, "~");
}

function addDiff(rows, path, before, after, locked) {
  if (equalJson(before, after)) return;
  if (jsonObject(before) && jsonObject(after)) {
    const keys = new Set([...Object.keys(after), ...Object.keys(before)]);
    for (const key of keys) {
      addDiff(rows, path + "/" + pointerSegment(key), own(before, key), own(after, key), locked);
    }
    return;
  }
  // 数组按 DTO 整体替换。undefined 仅代表路径不存在，JSON null 仍是一个值。
  const op = before === undefined ? "add" : after === undefined ? "remove" : "replace";
  rows.push({ path, op, before: before ?? null, after: after ?? null, locked });
}

function hasProtectedField(value) {
  return value !== null && typeof value === "object"
    && Object.entries(value).some(([key, item]) => protectedFields.has(key) || hasProtectedField(item));
}

function formatField(value) {
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function parseField(raw, original) {
  if (typeof original === "string") return raw;
  const value = JSON.parse(raw);
  if (original === null || (Array.isArray(original) ? Array.isArray(value)
    : jsonObject(original) ? jsonObject(value)
    : typeof value === typeof original && (typeof value !== "number" || Number.isFinite(value)))) return value;
  throw new Error("请保留原字段的数据类型。");
}

function diffValue(label, value, absent) {
  const cell = element("div", "compiler-value");
  cell.append(element("div", "muted", label));
  if (absent) {
    cell.append(element("p", "muted", "无此字段"));
    return cell;
  }
  const text = JSON.stringify(value, null, 2) ?? "null";
  const content = element("pre", "", text);
  if (text.length > 320 || text.split("\n").length > 10) {
    const details = element("details");
    details.append(element("summary", "", "展开长内容"), content);
    cell.append(details);
  } else {
    cell.append(content);
  }
  return cell;
}

/** 每次挂载独立持有 DOM、订阅和请求序号，卸载后忽略迟到的响应。 */
export async function mount(container, { api, store, toast, utils }) {
  clearMount();
  if (utils.signal?.aborted) return;
  const controller = new AbortController();
  const { signal } = controller;
  const panel = element("section", "panel-compiler");
  const style = element("style", "", styles);
  style.dataset.panelStyle = "compiler";
  document.head.append(style);
  // 模板只含固定文案。所有 DTO、外部资料、错误和用户输入均用文本节点或控件值更新。
  panel.innerHTML = `
    <h1 class="compiler-title">内容编译器</h1>
    <div class="compiler-top">
      <section class="panel-card compiler-card" aria-labelledby="compiler-source-title">
        <div class="compiler-heading"><h2 id="compiler-source-title">采集资料</h2></div>
        <form class="compiler-source-form" novalidate>
          <div class="compiler-choices">
            <label class="compiler-field"><span>资料来源</span><select class="control" name="source_type"></select></label>
            <label class="compiler-field"><span>草案类型</span><select class="control" name="draft_type"></select></label>
          </div>
          <div class="compiler-field">
            <label for="compiler-source-input" data-ref="input-label"></label>
            <div data-ref="input-slot"></div>
            <p id="compiler-source-help" class="muted"></p>
          </div>
          <label class="compiler-field"><span>补充说明（可选）</span><textarea class="control" name="extra_notes" rows="2"
            placeholder="例如：保留既有地名，补充港口的历史"></textarea></label>
          <div class="compiler-actions"><button class="control primary-button" type="submit">✦ 编译草案</button></div>
        </form>
      </section>
      <section class="panel-card compiler-card" aria-labelledby="compiler-list-title">
        <div class="compiler-heading">
          <h2 id="compiler-list-title">草案列表</h2>
          <button class="control" type="button" data-ref="reload">刷新</button>
        </div>
        <div class="compiler-toolbar">
          <label>状态 <select class="control" data-ref="filter" aria-label="草案状态">
            <option value="pending">待审批</option><option value="">全部</option>
            <option value="committed">已入库</option><option value="discarded">已丢弃</option>
          </select></label>
          <label>每页 <select class="control" data-ref="size" aria-label="每页条数">
            <option value="5">5</option><option value="20" selected>20</option><option value="50">50</option>
          </select></label>
        </div>
        <p class="muted" data-ref="list-message" role="status"></p>
        <ul class="compiler-list" data-ref="list" aria-label="草案"></ul>
        <div class="compiler-toolbar">
          <button class="control" type="button" data-ref="prev">上一页</button>
          <span class="numerals" data-ref="page" aria-live="polite"></span>
          <button class="control" type="button" data-ref="next">下一页</button>
        </div>
      </section>
    </div>
    <section class="panel-card compiler-card" data-ref="review" aria-label="草案审批"></section>
  `;
  container.append(panel);

  const refs = Object.fromEntries([...panel.querySelectorAll("[data-ref]")].map((node) => [node.dataset.ref, node]));
  const form = panel.querySelector("form");
  const sourceSelect = form.elements.namedItem("source_type");
  const typeSelect = form.elements.namedItem("draft_type");
  const notes = form.elements.namedItem("extra_notes");
  const compileButton = form.querySelector("button");
  const help = panel.querySelector("#compiler-source-help");
  for (const [id, type] of Object.entries(draftTypes)) typeSelect.add(new Option(type.label, id));

  const operationLock = Symbol("compiler");
  const sourceInput = new Map();
  const sourceDiffs = new Map();
  const edits = new Map();
  let sources = [];
  let sourceControl;
  let selectedSource = "";
  let selected;
  let review;
  let list = { items: [], total: 0, page: 1, page_size: 20 };
  let listRequest = 0;
  let listLoading = false;
  let listFailed = false;
  let action = "";
  let diffFrame = 0;

  function listen(node, event, handler) {
    node.addEventListener(event, handler, { signal });
  }

  function moduleDisabled(state = store.getState()) {
    return state.manifest?.modules?.some((mod) => mod.route_namespace === "content_compiler" && mod.enabled === false) ?? false;
  }

  function updateCompileControls() {
    const available = sources.some((source) => source.enabled);
    sourceSelect.disabled = Boolean(action) || !sources.length;
    sourceControl.disabled = moduleDisabled() || Boolean(action) || !available;
    typeSelect.disabled = notes.disabled = sourceControl.disabled;
    compileButton.disabled = sourceControl.disabled;
    compileButton.textContent = action === "compile" ? "正在编译…" : "✦ 编译草案";
    compileButton.setAttribute("aria-busy", String(action === "compile"));
  }

  function renderSourceInput() {
    const source = sources.find(({ source_type }) => source_type === sourceSelect.value);
    selectedSource = source?.source_type ?? "";
    const [label, placeholder, instruction] = own(sourceKinds, source?.input_kind)
      ?? ["资料内容", "输入要编译的资料", ""];
    sourceControl = element(source?.input_kind === "text" ? "textarea" : "input", "control");
    sourceControl.id = "compiler-source-input";
    sourceControl.name = "query_or_url_or_text";
    sourceControl.placeholder = placeholder;
    if (sourceControl.tagName === "TEXTAREA") sourceControl.rows = 4;
    if (source?.input_kind === "url") sourceControl.inputMode = "url";
    sourceControl.value = sourceInput.get(selectedSource) ?? "";
    sourceControl.setAttribute("aria-describedby", help.id);
    refs["input-slot"].replaceChildren(sourceControl);
    refs["input-label"].textContent = label;
    help.textContent = moduleDisabled() ? errors.MODULE_DISABLED
      : source?.enabled ? [source.desc, instruction].filter(Boolean).join(" ") : "当前没有已启用的采集来源。";
    updateCompileControls();
  }

  function renderSources(state) {
    sources = state.manifest?.content_sources ?? [];
    sourceSelect.replaceChildren(...sources.map((source) => {
      const option = new Option(source.label + (source.enabled ? "" : "（已停用）"), source.source_type);
      option.disabled = !source.enabled;
      return option;
    }));
    if (!sources.some((source) => source.enabled)) {
      sourceSelect.prepend(new Option("暂无可用来源", ""));
    }
    sourceSelect.value = sources.some((source) => source.enabled && source.source_type === selectedSource)
      ? selectedSource : sources.find((source) => source.enabled)?.source_type ?? "";
    renderSourceInput();
  }

  function currentEntity(draft, state = store.getState()) {
    return (state[draftTypes[draft.draft_type]?.collection] ?? []).find(({ id }) => id === draft.target_id);
  }

  function draftName(draft) {
    return draft.payload?.name || draft.payload?.title || draft.target_id;
  }

  function renderListControls() {
    const busy = listLoading || Boolean(action);
    const lastPage = Math.max(1, Math.ceil(list.total / list.page_size));
    refs.prev.disabled = busy || listFailed || list.page <= 1;
    refs.next.disabled = busy || listFailed || list.page >= lastPage;
    refs.reload.disabled = busy;
    refs.filter.disabled = refs.size.disabled = Boolean(action);
    refs.page.textContent = "第 " + list.page + " / " + lastPage + " 页";
    refs.list.setAttribute("aria-busy", String(listLoading));
  }

  function renderList() {
    const focused = document.activeElement?.closest(".compiler-draft")?.dataset.draftId;
    refs.list.replaceChildren(...list.items.map((draft) => {
      const item = element("li");
      const choice = element("button", "control compiler-draft");
      choice.type = "button";
      choice.dataset.draftId = draft.id;
      const meta = element("span", "compiler-draft-meta muted");
      const time = element("time", "numerals", draft.created_at_iso?.replace("T", " ").slice(0, 16));
      time.dateTime = draft.created_at_iso ?? "";
      meta.append(element("span", "", draftTypes[draft.draft_type]?.label ?? draft.draft_type),
        element("span", "badge compiler-badge", statuses[draft.status] ?? draft.status), time);
      choice.append(element("strong", "", draftName(draft)), meta);
      item.append(choice);
      return item;
    }));
    refs.list.hidden = !list.items.length;
    refs["list-message"].textContent = listFailed ? "草案列表读取失败，可刷新重试。"
      : listLoading ? "正在读取草案…" : list.total ? "共 " + list.total + " 份草案" : "此状态下暂无草案。";
    updateListSelection();
    if (focused) [...refs.list.querySelectorAll("button")].find(({ dataset }) => dataset.draftId === focused)?.focus();
    renderListControls();
  }

  function updateListSelection() {
    for (const choice of refs.list.querySelectorAll("button")) {
      choice.setAttribute("aria-current", String(choice.dataset.draftId === selected?.id));
      choice.disabled = Boolean(action);
    }
  }

  function selectDraft(draft) {
    if (selected === draft) return;
    selected = draft;
    updateListSelection();
    renderReview();
  }

  function report(error) {
    return api.normalizeBridgeError(error).then(({ code, message }) => {
      if (!signal.aborted) toast.error(own(errors, code) ?? message);
    });
  }

  async function loadDrafts(page, keepSelection = false) {
    const request = ++listRequest;
    const status = refs.filter.value;
    const pageSize = Number(refs.size.value);
    listLoading = true;
    listFailed = false;
    renderList();
    try {
      // “全部”用省略 status 表达。空字符串不是 API 的 DraftStatus 枚举。
      const params = { page, page_size: pageSize, ...(status ? { status } : {}) };
      const data = await api.apiGet(route + "drafts", params);
      if (signal.aborted || request !== listRequest) return;
      if (!Array.isArray(data?.items) || !Number.isInteger(data.total) || data.total < 0
        || !Number.isInteger(data.page) || data.page < 1 || !Number.isInteger(data.page_size) || data.page_size < 1) {
        throw { code: "INVALID_DRAFT_LIST", message: "服务返回的草案分页格式有误。" };
      }
      const lastPage = Math.max(1, Math.ceil(data.total / data.page_size));
      if (data.page > lastPage) {
        await loadDrafts(lastPage, keepSelection);
        return;
      }
      list = data;
      refs.size.value = String(data.page_size);
      if (!refs.size.value) {
        refs.size.add(new Option(String(data.page_size), String(data.page_size), false, true));
      }
      const matching = list.items.find(({ id }) => id === selected?.id);
      if (matching && matching.updated_at_iso !== selected.updated_at_iso) selectDraft(matching);
      else if (!matching && (!keepSelection || !selected)) selectDraft(list.items[0]);
    } catch (error) {
      if (signal.aborted || request !== listRequest) return;
      listFailed = true;
      await report(error);
    } finally {
      if (!signal.aborted && request === listRequest) {
        listLoading = false;
        renderList();
      }
    }
  }

  function isProtected(draft, key) {
    return draft.draft_type === "character" && protectedFields.has(key);
  }

  function lockedFields(draft, baseline) {
    const fields = new Set();
    // 补丁按顶层键替换。即使服务端只锁某个子路径，也不能提交整个父字段。
    for (const item of sourceDiffs.get(draft.id)?.rows ?? []) {
      if (item.locked !== true) continue;
      if (item.path === "") {
        Object.keys(own(draftTypes, draft.draft_type)?.fields ?? {}).forEach((key) => fields.add(key));
      } else {
        fields.add(rootField(item.path));
      }
    }
    for (const field of baseline?.locked_fields ?? []) {
      if (typeof field === "string") {
        fields.add(field.startsWith("/") ? rootField(field) : field.split(".")[0]);
      }
    }
    if (baseline?.locations?.some((location) => location.locked_fields?.length)) fields.add("locations");
    return fields;
  }

  function editProblem(draft, key, raw, original) {
    try {
      const value = parseField(raw, original);
      if (draft.draft_type === "character" && hasProtectedField(value)) return errors.COMPILER_FIELD_FORBIDDEN;
      if (draft.draft_type === "region" && key === "locations" && Array.isArray(value)) {
        for (const item of value) {
          if (!jsonObject(item)) return "地点列表中的每一项都须为 JSON 对象。";
          if (Object.hasOwn(item, "locked_fields")) {
            const previous = original.find((location) => location.id === item.id);
            if (!equalJson(item.locked_fields, previous?.locked_fields)) return "请在世界地图中管理地点的人工锁。";
          }
        }
      }
      return "";
    } catch {
      return "请输入有效的 JSON，并保持原字段的数据类型。";
    }
  }

  function renderDiff() {
    if (!selected || !review) return;
    const draft = selected;
    const { baseline, locks, diffTitle, differences } = review;
    const source = sourceDiffs.get(draft.id);
    const authoritative = source && equalJson(source.baseline, baseline);
    const changes = edits.get(draft.id);
    const validEdits = new Set([...(changes?.keys() ?? [])].filter((key) => {
      const field = review.fields.get(key);
      return field && !field.error.textContent && !locks.has(key);
    }));
    const rows = [];
    const fields = own(draftTypes, draft.draft_type)?.fields ?? {};
    if (authoritative) {
      for (const row of source.rows) {
        const field = rootField(row.path);
        if (!isProtected(draft, field) && field !== "locked_fields"
          && (field !== undefined || draft.draft_type !== "character")
          && (!baseline || !validEdits.has(field))) {
          rows.push({ ...row, locked: row.locked === true || locks.has(field) });
        }
      }
    }
    const recorded = new Set(rows.map(({ path }) => rootField(path)));
    for (const key of Object.keys(fields)) {
      const edited = validEdits.has(key);
      const before = own(baseline, key);
      const candidate = own(draft.payload, key);
      if (authoritative && !edited && (recorded.has(key) || !locks.has(key))) continue;
      if (authoritative && !baseline && !edited) continue;
      const after = edited ? parseField(changes.get(key), candidate) : candidate;
      if (authoritative && !baseline) {
        const extra = [];
        addDiff(extra, "/" + pointerSegment(key), candidate, after, false);
        rows.push(...extra.map((row) => ({ ...row, edited: true })));
      } else {
        addDiff(rows, "/" + pointerSegment(key), before, after, locks.has(key));
      }
    }
    diffTitle.textContent = authoritative && !baseline ? "编译返回的差异" : baseline ? "与当前正式内容比较"
      : "当前世界数据中暂无对应实体，按草案内容预览。";
    differences.replaceChildren(...rows.map((row) => {
      const item = element("li", "compiler-diff-row");
      const heading = element("div", "compiler-toolbar");
      heading.append(element("span", "badge compiler-badge", operations[row.op]),
        element("code", "", row.path || "（根路径）"));
      if (row.locked) heading.append(element("span", "badge compiler-badge compiler-lock", lockedLabel));
      if (row.edited) heading.append(element("span", "badge compiler-badge", "本次编辑"));
      const pair = element("div", "compiler-values");
      pair.append(diffValue("变更前", row.before, row.op === "add"), diffValue("变更后", row.after, row.op === "remove"));
      item.append(heading, pair);
      return item;
    }));
    if (!rows.length) differences.append(element("li", "muted", "当前没有字段差异。"));
  }

  function updateReviewControls() {
    if (!review) return;
    const pending = selected.status === "pending";
    const disabled = !pending || Boolean(action) || moduleDisabled();
    for (const { editor, readOnly } of review.fields.values()) editor.disabled = disabled || readOnly;
    review.commit.disabled = disabled;
    review.discard.disabled = disabled;
    review.reset.disabled = disabled;
    review.reset.hidden = !pending || !edits.get(selected.id)?.size;
    review.commit.textContent = action === "commit" ? "正在审批…" : "✦ 审批入库";
    review.discard.textContent = action === "discard" ? "丢弃处理中…" : "丢弃草案";
    review.commit.setAttribute("aria-busy", String(action === "commit"));
    review.discard.setAttribute("aria-busy", String(action === "discard"));
  }

  function renderReview() {
    const draft = selected;
    review = undefined;
    refs.review.replaceChildren();
    if (!draft) {
      refs.review.append(element("p", "muted", "选择或编译一份草案后，即可查看差异并审批。"));
      return;
    }
    const baseline = currentEntity(draft);
    const locks = lockedFields(draft, baseline);
    const heading = element("div", "compiler-heading");
    const title = element("h2", "", draftName(draft));
    const meta = element("p", "compiler-draft-meta muted",
      (draftTypes[draft.draft_type]?.label ?? draft.draft_type) + " · " + draft.target_id);
    meta.append(element("span", "badge compiler-badge", statuses[draft.status] ?? draft.status));
    heading.append(title, meta);
    refs.review.append(heading);
    if (draft.source_summary) refs.review.append(element("p", "compiler-text", draft.source_summary));
    if (draft.warnings?.length) {
      const warnings = element("ul", "compiler-note-list compiler-text");
      warnings.setAttribute("aria-label", "编译提示");
      warnings.append(...draft.warnings.map((warning) => element("li", "", warning)));
      refs.review.append(warnings);
    }

    const grid = element("div", "compiler-review-grid");
    const editorCard = element("section", "panel-card compiler-card");
    const other = element("details");
    const otherFields = element("div", "compiler-fields");
    other.append(element("summary", "", "查看其余草案字段"), otherFields);
    const changedFields = element("div", "compiler-fields");
    editorCard.append(element("h3", "", "草案字段"));
    if (draft.draft_type === "character") editorCard.append(element("p", "compiler-rule",
      "通道绑定与活跃层级受系统保护，请在「角色档案」面板单独配置。"));
    const diffCard = element("section", "panel-card compiler-card");
    const diffTitle = element("p", "muted");
    const differences = element("ul", "compiler-diff");
    diffCard.append(element("h3", "", "字段差异"), diffTitle, differences);
    grid.append(editorCard, diffCard);
    refs.review.append(grid);

    const footer = element("div", "compiler-actions");
    const reset = button("还原本次编辑");
    const discard = button("丢弃草案");
    const commit = button("✦ 审批入库", true);
    footer.append(reset, discard, commit);
    refs.review.append(footer);

    const fields = new Map();
    review = { baseline, locks, diffTitle, differences, fields, commit, discard, reset };
    const changes = edits.get(draft.id);
    const serverFields = new Set(sourceDiffs.get(draft.id)?.rows.map(({ path }) => rootField(path)));
    for (const [key, label] of Object.entries(own(draftTypes, draft.draft_type)?.fields ?? {})) {
      const original = own(draft.payload, key);
      if (original === undefined || isProtected(draft, key)) continue;
      const field = element("div", "compiler-field");
      const fieldLabel = element("label", "", label);
      fieldLabel.htmlFor = "compiler-edit-" + key;
      field.append(fieldLabel);
      if (draft.draft_type === "character" && hasProtectedField(original)) {
        field.append(element("p", "compiler-rule", "此字段含受系统保护的内容，无法在这里编辑。"));
      } else {
        const structured = typeof original === "object";
        const editor = element("textarea", structured ? "control compiler-json" : "control");
        editor.id = fieldLabel.htmlFor;
        editor.name = key;
        editor.rows = structured || longFields.has(key) ? 3 : 1;
        if (typeof original === "number") editor.inputMode = "decimal";
        editor.value = changes?.get(key) ?? formatField(original);
        const error = element("p", "compiler-error");
        error.hidden = true;
        error.id = editor.id + "-message";
        editor.setAttribute("aria-describedby", error.id);
        const entry = { editor, error, original, readOnly: locks.has(key) };
        fields.set(key, entry);
        field.append(editor, error);
        if (entry.readOnly) field.append(element("span", "badge compiler-badge compiler-lock", lockedLabel));
        if (changes?.has(key)) updateFieldError(draft, key, entry, editor.value);
      }
      const visible = locks.has(key) || changes?.has(key) || serverFields.has(key)
        || (!sourceDiffs.has(draft.id) && !equalJson(original, own(baseline, key)));
      (visible ? changedFields : otherFields).append(field);
    }
    if (changedFields.childElementCount) editorCard.append(changedFields);
    if (otherFields.childElementCount) editorCard.append(other);
    updateReviewControls();
    renderDiff();
  }

  function updateFieldError(draft, key, entry, raw) {
    const dirty = raw !== formatField(entry.original);
    const error = dirty && entry.readOnly ? errors.LOCKED_FIELD_CONFLICT : editProblem(draft, key, raw, entry.original);
    entry.error.textContent = error;
    entry.error.hidden = !error;
    entry.editor.setAttribute("aria-invalid", String(Boolean(error)));
    return error;
  }

  function buildPatch(draft) {
    const fields = own(draftTypes, draft.draft_type)?.fields ?? {};
    const locks = lockedFields(draft, currentEntity(draft));
    const patch = {};
    for (const [key, raw] of edits.get(draft.id) ?? []) {
      // 正式提交再次核对允许字段与最新锁。id 和 locked_fields 从未进入白名单。
      if (!Object.hasOwn(fields, key) || isProtected(draft, key)) continue;
      const original = own(draft.payload, key);
      if (raw === formatField(original)) continue;
      const issue = editProblem(draft, key, raw, original);
      if (issue) {
        review.fields.get(key)?.editor.focus();
        toast.error(issue);
        return null;
      }
      const value = parseField(raw, original);
      if (equalJson(original, value)) continue;
      if (locks.has(key)) {
        toast.error(errors.LOCKED_FIELD_CONFLICT);
        return null;
      }
      patch[key] = value;
    }
    return patch;
  }

  function updateActionControls() {
    updateCompileControls();
    updateListSelection();
    renderListControls();
    updateReviewControls();
  }

  async function syncWorld() {
    try {
      const before = store.getState().regions;
      const snapshot = await store.bootstrap();
      // 状态轮询可能先于聚合完成，store 会丢掉这次过期聚合，此时重新获取。
      if (snapshot?.regions === before) await store.bootstrap();
    } catch {
      if (!signal.aborted) toast.warning("操作已完成，世界数据暂未刷新。");
    }
  }

  function runAction(kind, perform) {
    if (action || signal.aborted) return;
    action = kind;
    updateActionControls();
    void utils.withLock(operationLock, async () => {
      if (signal.aborted) return;
      await perform();
    }).catch(report).finally(() => {
      action = "";
      if (!signal.aborted) updateActionControls();
    });
  }

  listen(sourceSelect, "change", () => {
    sourceInput.set(selectedSource, sourceControl.value);
    renderSourceInput();
  });
  listen(form, "submit", (event) => {
    event.preventDefault();
    if (compileButton.disabled || signal.aborted) return;
    const input = sourceControl.value;
    if (!input.trim()) {
      toast.error("请先填写资料内容。");
      sourceControl.focus();
      return;
    }
    const body = {
      draft_type: typeSelect.value, source_type: sourceSelect.value, query_or_url_or_text: input, extra_notes: notes.value,
    };
    runAction("compile", async () => {
      const { draft, diff } = await api.apiPost(route + "compile", body);
      if (!signal.aborted) {
        sourceDiffs.set(draft.id, { rows: diff, baseline: currentEntity(draft) });
        if (refs.filter.value && refs.filter.value !== "pending") refs.filter.value = "pending";
        selectDraft(draft);
        toast.success("草案已编译，等待审批。");
        await Promise.all([loadDrafts(1, true), syncWorld()]);
      } else {
        await syncWorld();
      }
    });
  });

  listen(refs.list, "click", (event) => {
    const choice = event.target.closest(".compiler-draft");
    if (!choice || action) return;
    selectDraft(list.items.find(({ id }) => id === choice.dataset.draftId));
  });
  listen(refs.filter, "change", () => { void loadDrafts(1); });
  listen(refs.size, "change", () => { void loadDrafts(1); });
  listen(refs.prev, "click", () => { void loadDrafts(list.page - 1); });
  listen(refs.next, "click", () => { void loadDrafts(list.page + 1); });
  listen(refs.reload, "click", () => {
    if (listFailed) void loadDrafts(1, true);
    else void loadDrafts(list.page, true);
  });
  listen(refs.review, "input", (event) => {
    if (!selected || !review || action) return;
    const key = event.target.name;
    const entry = review.fields.get(key);
    if (entry?.editor !== event.target || entry.editor.disabled) return;
    const raw = entry.editor.value;
    const draftEdits = edits.get(selected.id) ?? new Map();
    if (raw === formatField(entry.original)) draftEdits.delete(key);
    else draftEdits.set(key, raw);
    if (draftEdits.size) edits.set(selected.id, draftEdits);
    else edits.delete(selected.id);
    updateFieldError(selected, key, entry, raw);
    review.reset.hidden = !draftEdits.size;
    cancelAnimationFrame(diffFrame);
    diffFrame = requestAnimationFrame(renderDiff);
  });
  listen(refs.review, "click", (event) => {
    if (!selected || !review || selected.status !== "pending" || action || moduleDisabled()) return;
    const draft = selected;
    if (event.target === review.reset) {
      edits.delete(draft.id);
      renderReview();
      review.commit.focus();
      return;
    }
    const kind = event.target === review.commit ? "commit" : event.target === review.discard ? "discard" : "";
    if (!kind) return;
    const body = { draft_id: draft.id };
    if (kind === "commit") {
      const patch = buildPatch(draft);
      if (patch === null) return;
      body.patched_payload = patch;
    }
    runAction(kind, async () => {
      if (kind === "discard") {
        const confirmed = await utils.confirmAction("确定丢弃这份草案？已编辑的内容也会随之丢弃。",
          { title: "丢弃草案", confirmLabel: "确认丢弃" });
        if (!confirmed || signal.aborted) return;
      }
      await api.apiPost(route + kind, body);
      if (!signal.aborted) {
        edits.delete(draft.id);
        sourceDiffs.delete(draft.id);
        selectDraft({ ...draft, status: kind === "commit" ? "committed" : "discarded",
          payload: { ...draft.payload, ...body.patched_payload } });
        toast.success(kind === "commit" ? "草案已审批入库。" : "草案已丢弃。");
        await Promise.all([loadDrafts(list.page, true), syncWorld()]);
      } else {
        await syncWorld();
      }
    });
  });

  const unsubscribe = store.subscribe((state, previous) => {
    if (signal.aborted) return;
    if (!equalJson(state.manifest?.content_sources, previous?.manifest?.content_sources)
      || moduleDisabled(state) !== moduleDisabled(previous)) {
      sourceInput.set(selectedSource, sourceControl.value);
      renderSources(state);
      updateReviewControls();
    }
    if (selected && !equalJson(currentEntity(selected, state), currentEntity(selected, previous))) {
      const active = document.activeElement;
      const field = active?.name;
      const start = active?.selectionStart;
      const end = active?.selectionEnd;
      const wasEditing = review?.fields.get(field)?.editor === active;
      renderReview();
      if (wasEditing) {
        const editor = review.fields.get(field)?.editor;
        if (editor && !editor.disabled) {
          editor.focus();
          if (typeof start === "number") editor.setSelectionRange(start, end);
        }
      }
    }
  });

  const cleanup = () => {
    if (signal.aborted) return;
    controller.abort();
    utils.signal?.removeEventListener("abort", cleanup);
    unsubscribe();
    cancelAnimationFrame(diffFrame);
    style.remove();
    panel.remove();
  };
  disposePanel = cleanup;
  utils.signal?.addEventListener("abort", cleanup, { once: true });
  renderSources(store.getState());
  renderReview();
  void loadDrafts(1);
}

function clearMount() {
  disposePanel?.();
  disposePanel = undefined;
}

/** 外壳可先中止信号，再重复调用卸载；清理保持幂等。 */
export async function unmount() {
  clearMount();
}
