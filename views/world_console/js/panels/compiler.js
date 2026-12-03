const base = 'console/mod/content_compiler/';
const types = { region: '大区', character: '角色', story_arc: '故事弧' };
const inputs = { query: '检索关键词', url: 'Wiki 链接', text: '视频文稿' };
const protectedKeys = new Set(['active_tier', 'channel_bindings']);
const pointer = key => '/' + key.replaceAll('~', '~0').replaceAll('/', '~1');
const json = value => JSON.stringify(value, null, 2);
let dispose;

// 外站、模型和用户文本只写入文本节点或表单 value；路径也按普通文本展示。
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function button(text, action) {
  const node = el('button', text);
  node.type = 'button';
  node.onclick = action;
  return node;
}
function label(text, control) {
  const node = el('label', text);
  node.append(control);
  return node;
}
function containsProtected(value) {
  return value && typeof value === 'object' && Object.entries(value).some(([key, child]) => protectedKeys.has(key) || containsProtected(child));
}
// 列表 DTO 不带 diff。按后端顶层合并语义，仅比较草案包含的键；数组视为整体。
function compare(old, payload, locks) {
  const result = [];
  function walk(before, after, path, locked) {
    const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
    if (object(before) && object(after)) {
      for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
        walk(Object.hasOwn(before,key) ? before[key] : undefined, Object.hasOwn(after,key) ? after[key] : undefined, path + pointer(key), locked);
      }
    } else if (json(before) !== json(after)) {
      result.push({ path, before, after, locked, op: before === undefined ? 'add' : after === undefined ? 'remove' : 'replace' });
    }
  }
  for (const [key, value] of Object.entries(payload)) walk(Object.hasOwn(old,key) ? old[key] : undefined, value, pointer(key), locks.has(key));
  return result;
}
export function unmount() { dispose?.(); dispose = null; }
export function mount(host, { api, store, toast }) {
  unmount();
  let live = true, busy = false, selected, page = 1, total = 0, rows = [];
  const cache = new Map(), edits = new Map();
  const root = el('fieldset', undefined, 'compiler-panel');
  const css = el('link');
  css.rel = 'stylesheet'; css.href = new URL('../../styles/compiler.css', import.meta.url).href;
  host.replaceChildren(css, root);
  // Bridge 不接受 AbortSignal；卸载后忽略迟到结果，并随容器释放控件监听器。
  dispose = () => { live = false; host.replaceChildren(); cache.clear(); edits.clear(); };
  async function run(work) {
    if (busy || !live) return;
    busy = root.disabled = true;
    try { await work(); }
    catch (e) { if (live) toast([e.message, e.code].filter(Boolean).join(' · ')); }
    finally { if (live) busy = root.disabled = false; }
  }
  const state = () => store.getState().bootstrap;
  function badge(value) {
    const b = state();
    if (b.badges.pending_drafts !== value) store.setState({ bootstrap: { ...b, badges: { ...b.badges, pending_drafts: value } } });
  }
  const sources = store.getState().manifest.content_sources.filter(s => s.enabled && Object.hasOwn(inputs, s.input_kind));
  const form = el('form', undefined, 'cp-card'), kind = el('select'), source = el('select');
  for (const [value, title] of Object.entries(types)) kind.add(new Option(title, value));
  for (const s of sources) source.add(new Option(s.label, s.source_type));
  const entry = el('div'), notes = el('textarea'), values = new Map();
  let input;
  function setInput() {
    const s = sources.find(x => x.source_type === source.value);
    if (!s) { entry.textContent = '当前没有启用的采集来源'; return; }
    input = el(s.input_kind === 'text' ? 'textarea' : 'input');
    if (s.input_kind === 'url') input.type = 'url';
    input.required = true; input.value = values.get(s.source_type) || '';
    input.oninput = () => values.set(s.source_type, input.value);
    entry.replaceChildren(label(inputs[s.input_kind], input));
  }
  source.onchange = setInput; setInput();
  const generate = el('button', '✦ 生成待审草案', 'cp-primary'); generate.disabled = !sources.length;
  const choices = el('div', undefined, 'cp-columns');
  choices.append(label('采集来源', source), label('草案类型', kind));
  form.append(el('h2','采集资料'), choices, entry, label('补充说明（选填）', notes), generate);
  const list = el('section', undefined, 'cp-card'), review = el('section');
  root.append(el('h1','内容编译器'), form, list, review);
  function showList() {
    list.replaceChildren(el('h2',`待审草案 · ${total}`));
    for (const row of rows) {
      const open = button(`${types[row.draft_type]} · ${row.payload?.name || row.target_id}`, () => { selected = row; showList(); showReview(); });
      open.setAttribute('aria-pressed', String(selected?.id === row.id)); list.append(open);
    }
    if (!rows.length) list.append(el('p','暂无待审草案'));
    const nav = el('div', undefined, 'cp-actions');
    const prev = button('上一页', () => run(() => load(page - 1))), next = button('下一页', () => run(() => load(page + 1)));
    prev.disabled = page <= 1; next.disabled = page * 20 >= total;
    nav.append(prev, el('span',`第 ${page} / ${Math.max(1, Math.ceil(total/20))} 页`), next, button('刷新列表', () => run(() => load(page)))); list.append(nav);
  }
  async function load(n) {
    const data = await api.apiGet(base+'drafts', { status:'pending', page:n, page_size:20 });
    if (!live) return;
    const last = Math.max(1, Math.ceil(data.total/20));
    if (n > last) return load(last);
    page = data.page; total = data.total; rows = data.items; badge(total); showList();
  }
  form.onsubmit = event => {
    event.preventDefault(); run(async () => {
      const text = input?.value.trim(); if (!text) throw Error('请输入采集内容');
      const body = { draft_type:kind.value, source_type:source.value, query_or_url_or_text:text };
      if (notes.value.trim()) body.extra_notes = notes.value.trim();
      const { draft, diff } = await api.apiPost(base+'compile', body);
      if (!live) return;
      selected = draft; cache.set(draft.id, diff); badge(state().badges.pending_drafts + 1);
      showReview(); toast('草案已生成，等待审批'); await load(1);
    });
  };
  function showReview() {
    review.replaceChildren(); if (!selected) return;
    const d = selected, payload = d.payload;
    const table = {region:'regions',character:'characters',story_arc:'active_arcs'}[d.draft_type];
    const old = state()[table]?.find(row => row.id === d.target_id);
    const locks = new Set([...(payload.locked_fields || []), ...(old?.locked_fields || [])]);
    const diff = cache.get(d.id) ?? compare(old || {}, payload, locks);
    const meta = el('div', undefined, 'cp-card');
    meta.append(el('h2',`${types[d.draft_type]}草案 · ${d.target_id}`), el('p',d.source_summary));
    for (const warning of d.warnings || []) meta.append(el('p',warning));
    if (d.draft_type === 'character') meta.append(el('p','编译器不能修改通道绑定或活跃层级，请到角色档案调整'));
    const columns = el('div', undefined, 'cp-columns'), fields = el('section', undefined, 'cp-card'), changes = el('section', undefined, 'cp-card');
    fields.append(el('h3','草案字段')); changes.append(el('h3','字段差异'));
    if (!cache.has(d.id)) changes.append(el('p',old ? '对照当前控制台快照' : '控制台快照未收录此目标，以下为草案候选值'));
    if (!diff.length) changes.append(el('p','没有字段差异'));
    for (const item of diff) {
      const row = el('div', undefined, 'cp-diff');
      row.append(el('strong',`${{add:'新增',replace:'替换',remove:'移除'}[item.op]} · ${item.path}`));
      if (item.locked) row.append(el('p','已锁定 · 仅供参考'));
      if (item.op !== 'add') row.append(el('pre','原值  ' + json(item.before)));
      if (item.op !== 'remove') row.append(el('pre','建议  ' + json(item.after)));
      changes.append(row);
    }
    const draftEdits = edits.get(d.id) || new Map(); edits.set(d.id, draftEdits);
    for (const [key, value] of Object.entries(payload)) {
      if (protectedKeys.has(key) || containsProtected(value)) continue;
      // 后端以顶层键替换对象/数组。含受锁子项时整组只读，避免经父级 JSON 编辑绕过锁。
      const p = pointer(key), locked = locks.has(key) || diff.some(x => x.locked && (x.path === p || x.path.startsWith(p+'/'))) || (key === 'locations' && [...(value || []), ...(old?.locations || [])].some(n => n.locked_fields?.length));
      if (locked || key === 'id' || key === 'locked_fields') {
        fields.append(el('div',`${key} · ${locked ? '已锁定' : '只读'}`), el('pre',json(value))); continue;
      }
      const control = el('textarea'), initial = typeof value === 'string' ? value : json(value);
      control.value = draftEdits.get(key) ?? initial;
      control.oninput = () => control.value === initial ? draftEdits.delete(key) : draftEdits.set(key, control.value);
      fields.append(label(key + (typeof value === 'string' ? '' : '（JSON）'), control));
    }
    async function decide(action) {
      const body = {draft_id:d.id};
      if (action === 'commit' && draftEdits.size) {
        const patch = Object.create(null);
        for (const [key, text] of draftEdits) {
          try { patch[key] = typeof payload[key] === 'string' ? text : JSON.parse(text); }
          catch { throw Error(`${key} 的 JSON 格式无效`); }
        }
        if (containsProtected(patch)) throw Error('补丁包含受保护字段');
        body.patched_payload = patch;
      }
      // 失败不重绘表单或移动选中项。只有写接口确认后才清理暂存，刷新失败可单独重试读取。
      const result = await api.apiPost(base+action, body);
      if (live) {
        edits.delete(d.id); cache.delete(d.id); selected = null; rows = rows.filter(r => r.id !== d.id);
        badge(Math.max(0,state().badges.pending_drafts - 1)); total = Math.max(0,total-1); showList(); showReview();
        toast(action === 'commit' ? `已批准写入 · ${result.target_id}` : `已丢弃草案 · ${result.discarded_id}`);
      }
      if (action === 'commit') {
        const previous = state();
        try {
          const bootstrap = await api.apiGet('console/bootstrap');
          if (state() === previous) store.setState({bootstrap});
        } catch {
          if (live) toast('草案已批准，世界数据读取失败，请重新打开控制台');
        }
      }
      if (live) await load(page);
    }
    const actions = el('div', undefined, 'cp-actions'), approve = button('✦ 批准写入', () => run(() => decide('commit')));
    approve.className = 'cp-primary'; actions.append(approve, button('丢弃草案', () => run(() => decide('discard'))));
    columns.append(fields, changes); review.append(meta, columns, actions);
  }
  list.append(el('p','正在读取待审草案…'), button('重新读取', () => run(() => load(1))));
  void run(() => load(1));
}
