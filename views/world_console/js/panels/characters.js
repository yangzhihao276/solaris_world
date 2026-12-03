const tiers = { main: '可私聊主角色', resident: '常驻', cameo: '偶遇', dormant: '暂离休眠' };
const stages = { stranger: '陌生', acquaintance: '相识', trusted: '信赖', close: '亲近', bonded: '羁绊' };
const statuses = { pending: '待完成', completed: '已完成', cancelled: '已取消' };
const tabs = ['档案', '关系', '待办'];
const base = 'console/mod/';
let dispose;

function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function button(text, fn) {
  const el = node('button', text);
  el.type = 'button';
  el.onclick = fn;
  return el;
}
function input(value = '', type = 'text') {
  const el = node('input');
  el.type = type;
  el.value = value ?? '';
  return el;
}
function select(values, current) {
  const el = node('select');
  for (const [value, label] of Object.entries(values)) el.add(new Option(label, value));
  el.value = current;
  return el;
}
function field(text, control) {
  const el = node('label', text);
  el.append(control);
  return el;
}
function meter(label, value) {
  const el = node('label', `${label}　${value ?? '—'}`, 'cp-meter');
  const bar = node('progress');
  bar.max = 100;
  if (value != null) bar.value = value;
  el.append(bar);
  return el;
}
function card(title) {
  const el = node('section', null, 'cp-card');
  el.append(node('h3', title));
  return el;
}
export function unmount() { dispose?.(); dispose = undefined; }
export function mount(host, {api, store, toast}) {
  unmount();
  const root = node('div', null, 'cp-root');
  const css = node('link');
  css.rel = 'stylesheet';
  css.href = new URL('../../styles/characters.css', import.meta.url).href;
  host.replaceChildren(css, root);
  const data = () => store.getState().bootstrap;
  let id, tab = '档案', filter = '', generation = 0, releases = [], drawer, ownChange = false;
  const post = (path, body) => api.apiPost(base + path, body);
  function patch(values) {
    ownChange = true;
    try { store.setState({bootstrap: {...data(), ...values}}); } finally { ownChange = false; }
  }
  function clear() {
    generation++;
    releases.splice(0).forEach(fn => fn());
    drawer?.close();
    drawer?.remove();
    drawer = null;
  }
  // 写回按响应实体的 ID 合并。请求完成时即使换了角色，也不会把上一位的档案覆盖到当前角色。
  async function saveCharacter(characterId, values) {
    const {character} = await post('world_packs/character/save', {id: characterId, ...values});
    patch({characters: data().characters.map(c => c.id === character.id ? character : c)});
  }
  function action(label, fn, refresh = true) {
    const epoch = generation;
    const el = button(label, async () => {
      if (el.disabled) return;
      el.disabled = true;
      try {
        const result = await fn();
        if (epoch === generation && refresh && result !== false) render();
      } catch (err) { if (epoch === generation) toast(err.message); }
      finally { el.disabled = false; }
    });
    return el;
  }
  function portrait(c) {
    const box = node('span', c.name?.slice(0, 1), 'cp-portrait');
    if (c.visual?.avatar_url) {
      const img = node('img'); img.alt = ''; box.append(img);
      releases.push(api.bindAsset(img, c.visual.avatar_url));
    }
    // 状态分过低或相邻两次心情分出现大幅变化时显现；只依赖视觉配置和角色自己的状态。
    if (c.visual?.halo_mode === 'subtle_reactive' && (c.resonance_stability < 70 || turbulent.has(c.id))) box.classList.add('cp-halo');
    return box;
  }
  function profile(c, panel) {
    const status = card('当前状态');
    status.append(meter('心情', c.mood_score), meter('精力', c.energy), meter('共鸣稳定度', c.resonance_stability));
    for (const text of [c.mood, c.current_activity, c.personality]) if (text) status.append(node('p', text));
    const dossier = card('档案与衣橱'), visual = c.visual || {};
    const tier = select(tiers, c.active_tier), goal = input(c.short_term_goal), hook = input(c.aftermath_hook);
    const clothes = [visual.default_outfit, visual.current_outfit, ...Object.values(visual.wardrobe || {})].filter(Boolean);
    const outfit = select(Object.fromEntries(clothes.map(v => [v,v])), visual.current_outfit || visual.default_outfit);
    dossier.append(field('活跃层级', tier), field('当前穿搭', outfit), field('短期目标', goal), field('上轮余波', hook));
    dossier.append(action('保存档案', async () => {
      const changes = {};
      if (tier.value !== (c.active_tier || '')) changes.active_tier = tier.value;
      if (goal.value !== (c.short_term_goal || '')) changes.short_term_goal = goal.value;
      if (hook.value !== (c.aftermath_hook || '')) changes.aftermath_hook = hook.value;
      if (outfit.value !== (visual.current_outfit || visual.default_outfit || '')) changes.visual = {current_outfit: outfit.value};
      if (Object.keys(changes).length) await saveCharacter(c.id, changes);
    }));
    const file = input('', 'file'); file.accept = 'image/png,image/jpeg,image/webp';
    const upload = field('选择或拖入头像', file); upload.className = 'cp-upload';
    const epoch = generation;
    async function send(f) {
      if (!f || file.disabled) return;
      file.disabled = true;
      try {
        const ext = /\.(jpe?g|png|webp)$/i.exec(f.name)?.[1].toLowerCase();
        if (f.size > 5 * 1024 * 1024 || !ext || f.type !== `image/${ext === 'jpg' ? 'jpeg' : ext}`) throw Error('请选择 5 MB 以内的 PNG、JPEG 或 WebP 图片');
        const encoded = await new Promise((resolve,reject) => { const reader = new FileReader(); reader.onload = () => resolve(reader.result.split(',')[1]); reader.onerror = () => reject(Error('无法读取头像')); reader.readAsDataURL(f); });
        const asset = await api.apiPost('console/assets/upload', {filename:`avatar.${ext}`, mime_type:f.type, data_base64:encoded});
        await saveCharacter(c.id, {visual:{avatar_url:asset.asset_url}});
        if (generation === epoch) render();
      } catch (err) { if (generation === epoch) toast(err.message); } finally { file.disabled = false; file.value = ''; }
    }
    file.onchange = () => send(file.files[0]); upload.ondragover = e => e.preventDefault(); upload.ondrop = e => {e.preventDefault(); send(e.dataTransfer.files[0]);};
    dossier.append(upload);
    panel.append(status, dossier);
    if (c.origin_type === 'visitor' || c.world_knowledge?.length) {
      const wall = card('跨世界认知'); wall.append(node('p', c.arrival_context || c.origin_world));
      for (const word of c.world_knowledge || []) wall.append(node('span',word,'cp-chip'));
      panel.append(wall);
    }
    const bindings = card('会话绑定'), rows = [];
    function add(binding) {
      const row = node('fieldset'), session = input(binding.bound_session_umo), enabled = input('', 'checkbox'), primary = input('', 'checkbox');
      enabled.checked = binding.enabled !== false; primary.checked = !!binding.is_primary;
      const channel = input(binding.channel_type || 'vocechat_dm');
      row.append(field('通道类型',channel),field('会话标识',session),field('启用',enabled),field('主绑定',primary));
      bindings.insertBefore(row, addButton);
      rows.push(() => ({...binding, channel_type:channel.value, bound_session_umo:session.value.trim(), enabled:enabled.checked,is_primary:primary.checked}));
    }
    const addButton = button('添加绑定', () => add({})); bindings.append(addButton);
    (c.channel_bindings || []).forEach(add);
    bindings.append(action('保存绑定', async () => {
      const channel_bindings = rows.map(read => read());
      if (channel_bindings.filter(b => b.enabled && b.is_primary).length > 1) throw Error('每个角色只能有一个启用的主绑定');
      await saveCharacter(c.id, {channel_bindings});
    })); panel.append(bindings);
  }
  function relations(c, panel) {
    // 入边、出边各自保留原端点；同一对角色的双向评价独立保存。缺少玩家边时允许首次赋值。
    const edges = (data().relations || []).filter(r => r.source_id === c.id || r.target_id === c.id);
    if (!edges.some(r => r.source_id === c.id && r.target_id === 'player')) edges.unshift({source_id:c.id,target_id:'player'});
    const name = key => key === 'player' ? data().player_profile?.name || '玩家' : data().characters.find(x=>x.id===key)?.name || key;
    for (const r of edges) {
      const el = card(`${name(r.source_id)} → ${name(r.target_id)}`);
      const stage = select(stages,r.stage || 'stranger'), affection = input(r.affection ?? 0,'number'), trust = input(r.trust ?? 0,'number'), impression = input(r.latest_impression);
      for (const n of [affection,trust]) {n.min = 0; n.max = 100;}
      el.append(node('span',stages[r.stage] || '尚无评价','cp-chip'),meter('好感',r.affection),meter('信任',r.trust),node('p',r.latest_impression));
      const edit = node('details'); edit.append(node('summary','微调关系'), field('关系阶段',stage), field('好感值',affection),field('信任值',trust),field('最新印象',impression));
      edit.append(action('保存关系', async () => {
        const changes = {};
        for (const n of [affection,trust]) if (!n.value || !n.reportValidity()) return false;
        if (+affection.value !== r.affection) changes.affinity = +affection.value;
        if (+trust.value !== r.trust) changes.trust = +trust.value;
        if (stage.value !== r.stage) changes.stage = stage.value;
        if (impression.value !== (r.latest_impression || '')) changes.impression = impression.value;
        if (!Object.keys(changes).length) return false;
        const {relation} = await post('world_packs/relation/save',{source_id:r.source_id,target_id:r.target_id,...changes});
        const updated = [...(data().relations || [])];
        const index = updated.findIndex(edge => edge.source_id === relation.source_id && edge.target_id === relation.target_id);
        if (index < 0) updated.push(relation);
        else updated[index] = relation;
        patch({relations: updated});
      })); el.append(edit); panel.append(el);
    }
  }
  async function todos(c, panel) {
    const epoch = generation, el = card('约定待办'), list = node('div'), picker = select({'':'全部状态',...statuses},filter);
    picker.onchange = () => {filter = picker.value; render();};
    el.append(field('筛选状态',picker)); panel.append(el);
    let items = [], revision = 0;
    async function write(body) {
      if (!window.confirm(`确认${{create:'新增',update:'修改',complete:'完成',cancel:'取消'}[body.action]}这项约定？`)) return false;
      const {todo} = await post('chat_bridge/todo/save',body);
      const pending = (data().pending_todos || []).filter(t=>t.id!==todo.id);
      if (todo.status === 'pending') pending.unshift(todo);
      patch({pending_todos:pending,badges:{...data().badges,pending_todos:pending.length}});
      if (generation === epoch && todo.character_id === c.id) {
        revision++; items = [todo,...items.filter(t=>t.id!==todo.id)]; draw();
      }
      return true;
    }
    function editor(t) {
      const box = node('details'), content = input(t?.content), hint = input(t?.due_hint), due = input(t?.due_time_iso);
      box.append(node('summary',t ? '修改约定' : '新增约定'),field('约定内容',content),field('期限描述',hint),field('截止时间（含时区 ISO）',due));
      box.append(action('保存约定',async () => {
        if (!content.value.trim()) throw Error('请填写约定内容');
        const changes = {};
        if (content.value.trim() !== (t?.content || '')) changes.content = content.value.trim();
        if (hint.value !== (t?.due_hint || '')) changes.due_hint = hint.value;
        if (due.value !== (t?.due_time_iso || '')) changes.due_time_iso = due.value || null;
        if (!Object.keys(changes).length) return;
        if (await write(t ? {action:'update',id:t.id,...changes} : {action:'create',character_id:c.id,...changes})) {
          box.open = false; if (!t) content.value = hint.value = due.value = '';
        }
      },false)); return box;
    }
    function draw() {
      const visible = items.filter(t=>t.character_id===c.id && (!filter || t.status===filter));
      list.replaceChildren();
      if (!visible.length) list.append(node('p','当前筛选下暂无约定'));
      for (const t of visible) {
        const row = card(t.content); row.append(node('span',statuses[t.status],'cp-chip'),node('p',[t.due_hint,t.due_time_iso].filter(Boolean).join(' · ')),editor(t));
        if (t.status === 'pending') for (const [op,label] of [['complete','完成约定'],['cancel','取消约定']]) row.append(action(label,()=>write({action:op,id:t.id}),false));
        list.append(row);
      }
    }
    list.textContent = '正在读取约定…'; el.append(list);
    try {
      const result = await api.apiGet(base+'chat_bridge/todos',{character_id:c.id,...(filter ? {status:filter} : {})});
      if (generation === epoch && !revision) { items = result.items; draw(); el.insertBefore(editor(),list); }
    } catch (err) { if (generation === epoch) list.replaceChildren(node('p',err.message),button('重新读取',render)); }
  }
  function diary(c) {
    const dialog = node('dialog',null,'cp-diary'), body = node('article'); drawer = dialog;
    let ticket = 0;
    dialog.setAttribute('aria-label',`${c.name}的私密日记`);
    dialog.append(button('关闭日记',()=>dialog.close()),node('h2',`${c.name}的私密日记`),body);
    root.append(dialog); dialog.onclose = () => { ticket++; dialog.remove(); if (drawer === dialog) drawer = null; };
    dialog.showModal();
    async function load(page) {
      // 每次翻页独立编号，关闭、切换角色和卸载都会使旧抽屉失效。响应再次核对作者。
      const request = ++ticket;
      body.textContent = '正在翻阅…';
      try {
        const result = await api.apiGet(base+'director/diaries',{character_id:c.id,page,page_size:1});
        if (!dialog.open || request !== ticket) return;
        body.replaceChildren();
        const entry = result.items.find(d=>d.character_id===c.id);
        if (entry) body.append(node('small',entry.world_date),node('h3',entry.title),node('p',entry.content),node('em',entry.hidden_emotion));
        else body.append(node('p','尚无日记'));
        if (result.total) {
          const pages = Math.ceil(result.total/result.page_size), prev = button('上一页',()=>load(result.page-1)), next = button('下一页',()=>load(result.page+1));
          prev.disabled = result.page <= 1; next.disabled = result.page >= pages;
          body.append(prev,node('span',` ${result.page} / ${pages} `),next);
        }
      } catch (err) { if (dialog.open && request === ticket) body.replaceChildren(node('p',err.message),button('重试',()=>load(page))); }
    }
    load(1);
  }
  function render() {
    clear(); root.replaceChildren();
    const chars = data()?.characters || [], c = chars.find(x=>x.id===id) || chars[0];
    root.append(node('h1','角色档案'));
    if (!c) {root.append(node('p','暂无角色档案')); return;}
    id = c.id;
    const roster = node('div',null,'cp-roster'); roster.setAttribute('role','group'); roster.setAttribute('aria-label','角色列表');
    for (const ch of chars) {
      const btn = button('',()=>{if (id!==ch.id) {id=ch.id; filter=''; render(); root.querySelector('.cp-roster [aria-pressed="true"]').focus();}});
      btn.setAttribute('aria-pressed',String(ch.id===id)); btn.append(portrait(ch),node('strong',ch.name),node('small',tiers[ch.active_tier] || '')); roster.append(btn);
    }
    const header = node('header',null,'cp-header'); header.append(node('h2',c.name),node('p',[c.title,c.origin_world].filter(Boolean).join(' · ')),button('偷看私密日记',()=>diary(c)));
    const nav = node('div',null,'cp-tabs'), panel = node('div',null,'cp-panels');
    for (const name of tabs) {const btn = button(name,()=>{tab=name; render(); root.querySelector('.cp-tabs [aria-pressed="true"]').focus();}); btn.setAttribute('aria-pressed',String(tab===name)); nav.append(btn);}
    root.append(roster,header,nav,panel);
    if (tab === '档案') profile(c,panel); else if (tab === '关系') relations(c,panel); else todos(c,panel);
  }
  const turbulent = new Set();
  const unsub = store.subscribe((s,p) => {
    if (ownChange || s.bootstrap === p.bootstrap) return;
    for (const c of s.bootstrap?.characters || []) {
      const prev = p.bootstrap?.characters?.find(x=>x.id===c.id);
      if (prev && c.mood_score !== prev.mood_score) {
        if (Math.abs(c.mood_score-prev.mood_score)>=30) turbulent.add(c.id); else turbulent.delete(c.id);
      }
    }
    render();
  });
  dispose = () => {unsub(); clear(); root.remove(); css.remove();}; render();
}
