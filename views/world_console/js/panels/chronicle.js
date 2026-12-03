// 编年史只持有本次挂载的节点与订阅。样式随宿主移除，颜色继承壳的双主题令牌。
const styles = `
.chronicle {display:grid;gap:16px;font-variant-numeric:tabular-nums;color:var(--ink)}
.chronicle :is(h1,h2,h3,p,pre){margin:0}
.chronicle h1,.chronicle .chr-tick,.chronicle time{font-family:var(--serif)}
.chronicle h1{font-size:clamp(24px,3vw,40px)}
.chronicle :is(button,select,input){max-width:100%;font:inherit;color:inherit}
.chronicle :is(select,input:not([type=checkbox])){background:var(--surface);border:1px solid var(--line);border-radius:6px;padding:6px 8px}
.chronicle :is(.chr-row,.chr-filters){display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px}
.chronicle .chr-heading{justify-content:space-between}
.chronicle .chr-glass{background:var(--glass);border:1px solid var(--line);outline:1px solid color-mix(in srgb,var(--line) 28%,transparent);outline-offset:-5px;border-radius:8px;padding:16px}
.chronicle :is(.chr-stack,.chr-list){display:grid;gap:12px}
.chronicle .chr-list{border-inline-start:1px solid var(--line);margin-inline-start:8px;padding-inline-start:16px}
.chronicle article{position:relative}
.chronicle .chr-list>article:before{content:'';position:absolute;left:-20px;top:24px;width:6px;height:6px;transform:rotate(45deg);background:var(--gold)}
.chronicle .chr-tick{color:var(--gold);font-size:24px}
.chronicle :is(small,time,label){color:var(--quiet)}
.chronicle label{display:inline-flex;align-items:center;gap:8px}
.chronicle input[type=text]{width:9em}
.chronicle summary{cursor:pointer;font-weight:600}
.chronicle details[open]>summary{margin-bottom:12px;color:var(--gold)}
.chronicle [aria-pressed=true]{border-color:var(--gold);color:var(--gold);box-shadow:inset 0 -2px var(--gold)}
.chronicle .chr-bubble{background:var(--surface);border-inline-start:2px solid var(--aqua);padding:8px 16px;margin:8px 0}
.chronicle em{color:var(--quiet);margin-inline-start:8px}
.chronicle progress{accent-color:var(--gold);max-width:100%}
.chronicle :is(pre,p){white-space:pre-wrap;overflow-wrap:anywhere}
.chronicle pre{font-size:.88em}
`;
const statusNames = { sent: '已送达', skipped: '已跳过', dry_run: '演练', failed: '失败' };
const endpoints = { timeline: 'director/events', contact: 'proactive/logs', image: 'visual_nai/logs' };
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function button(label, click) {
  const node = el('button', label);
  node.type = 'button';
  node.onclick = click;
  return node;
}
function fold(title) {
  const node = el('details');
  node.append(el('summary', title));
  return node;
}
function stamp(iso) {
  return iso ? iso.replace('T', ' ') : '—';
}
let dispose;
export function unmount() { dispose?.(); dispose = undefined; }
export function mount(root, { api, store, toast }) {
  unmount();
  let alive = true, sequence = 0, quotaSequence = 0, tab = 'timeline', ticking = false;
  let bootstrap = store.getState().bootstrap;
  const queries = Object.fromEntries(Object.keys(endpoints).map(key => [key, {page:1, page_size:20}]));
  queries.timeline.milestone_only = false;
  const main = el('div', null, 'chronicle');
  const heading = el('div', null, 'chr-heading chr-row');
  const arcs = fold('暗线进度');
  arcs.className = 'chr-glass';
  arcs.open = true;
  const arcBody = el('div', null, 'chr-stack');
  arcs.append(arcBody);
  const tabs = el('div', null, 'chr-row');
  const filters = el('div', null, 'chr-filters');
  const quota = el('div');
  const results = el('div', null, 'chr-stack');
  results.setAttribute('aria-live','polite');
  const tick = button('推进一次演化', async () => {
    if (ticking) return;
    ticking = tick.disabled = true;
    try {
      const result = await api.apiPost('console/mod/director/tick', {});
      if (!alive) return;
      if (result.preview_only || result.dry_run) toast('演练预览完成');
      else {
        toast('世界演化已完成');
        const previous = bootstrap;
        try {
          const fresh = await api.apiGet('console/bootstrap');
          if (alive && bootstrap === previous) store.setState({bootstrap:fresh, status:null});
        } catch (error) {
          if (alive) { toast(`演化已完成，世界状态刷新失败：${error.message}`); load(); }
        }
      }
    } catch (error) { if (alive) toast(`推进失败：${error.message}`); }
    finally { ticking = false; if (alive) tick.disabled = false; }
  });
  heading.append(el('h1','世界编年史'), tick);
  main.append(el('style',styles), heading, arcs, tabs, filters, quota, results);
  root.replaceChildren(main);
  const name = id => bootstrap.characters.find(c => c.id === id)?.name || id || '—';
  const debug = state => Boolean(state.status?.debug_mode ?? state.bootstrap.world_state.debug_mode);
  function drawArcs() {
    const preview = debug(store.getState()) && bootstrap.world_state.dry_run_mode;
    tick.textContent = preview ? '推进一次演化（仅预览）' : '推进一次演化';
    tick.title = preview ? '本次仅预览，可能消耗模型额度' : '';
    arcBody.replaceChildren();
    arcs.firstChild.textContent = `暗线进度 · ${bootstrap.active_arcs.length}`;
    for (const arc of bootstrap.active_arcs) {
      const card = el('article');
      const bar = el('progress');
      bar.max = 100; bar.value = arc.progress; bar.setAttribute('aria-label', arc.title);
      card.append(el('h3',`${arc.title} · ${arc.progress}%`), bar,
        el('p',`牵涉角色 · ${arc.involved_characters.map(name).join('、') || '暂无'}`),
        el('p',`当前节点 · ${arc.current_beat || '暂无'}`), el('p',`下一伏笔 · ${arc.next_foreshadowing || '暂无'}`));
      arcBody.append(card);
    }
    if (!arcBody.childElementCount) arcBody.append(el('p','暂无活跃暗线'));
  }
  function drawFilters() {
    filters.replaceChildren();
    const q = queries[tab];
    function field(label, key, input) {
      const wrap = el('label',label);
      wrap.append(input); filters.append(wrap);
      input.onchange = () => {
        const value = input.type === 'checkbox' ? input.checked : input.value.trim();
        if (value === '') delete q[key]; else q[key] = value;
        q.page = 1; load();
      };
    }
    function select(label,key,rows) {
      const input = el('select'); input.add(new Option('全部',''));
      for (const [id,title] of rows) input.add(new Option(title,id));
      input.value = q[key] || ''; field(label,key,input);
    }
    function input(label,key,type) {
      const node = el('input'); node.type = type;
      if (type === 'checkbox') node.checked = q[key]; else node.value = q[key] || '';
      field(label,key,node);
    }
    if (tab === 'timeline') select('大区','region_id',bootstrap.regions.map(r => [r.id,r.name]));
    select('角色','character_id',bootstrap.characters.map(c => [c.id,c.name]));
    if (tab === 'timeline') {
      input('分类','category','text'); input('仅看里程碑','milestone_only','checkbox');
    } else {
      select('结果','status',Object.entries(statusNames)); input('现实日期（+08:00）','wall_date','date');
    }
  }
  function eventCard(e) {
    const card = el('article',null,'chr-glass chr-stack');
    const meta = el('div',null,'chr-row');
    meta.append(el('span',`Tick ${e.tick_id}`,'chr-tick'), el('time',`世界时间 ${stamp(e.world_time_iso)}`));
    if (e.is_milestone) meta.append(el('strong','里程碑'));
    if (e.scene_mode === 'remote') meta.append(el('strong','✦ 终端远程连线'));
    card.append(meta, el('h2',e.title), el('small',[bootstrap.regions.find(r=>r.id===e.region_id)?.name || e.region_id,e.category,...e.participants.map(name)].filter(Boolean).join(' · ')), el('p',e.summary));
    if (e.dialogues.length) {
      const scene = fold(`微型剧场回放 · ${e.dialogues.length} 轮`);
      scene.name = 'chronicle-scene';
      for (const line of e.dialogues) {
        const bubble = el('div',null,'chr-bubble');
        bubble.append(el('strong',line.speaker_name || name(line.speaker_id)),el('em',line.action),el('p',line.dialogue));
        scene.append(bubble);
      }
      card.append(scene);
    }
    // 后端负责按权限裁剪。即使旧服务返回 trace，纯净态也不读取或缓存它。
    if (debug(store.getState()) && e.trace) {
      const details = fold('调试 Trace'); details.append(el('pre',JSON.stringify(e.trace,null,2))); card.append(details);
    }
    return card;
  }
  function logCard(row) {
    const card = el('article',null,'chr-glass chr-stack');
    const delivered = row.status === 'sent' && !row.is_dry_run;
    card.append(el('h3',`${name(row.character_id)} · ${row.kind === 'image' ? '图片' : '文字'} · ${statusNames[row.status] || row.status}`),
      el('time',`${delivered ? '送达时间' : '尝试时间'} ${stamp(row.sent_at_iso)}`),el('p',row.summary),el('p',row.reason));
    if (tab === 'image' && row.scene_hint_preview) card.append(el('p',`场景摘要 · ${row.scene_hint_preview}`));
    if (tab === 'image' && row.fallback_reason) card.append(el('p',`降级原因 · ${row.fallback_reason}`));
    return card;
  }
  function failure(host,label,error,retry) {
    const message = `${label}加载失败：${error.message || '请稍后重试'}`;
    host.replaceChildren(el('p',message),button('重试',retry)); toast(message);
  }
  // 配额单独加载与重试，按东八区现实日结算。时间轴只展示后端世界时钟。
  async function loadQuota() {
    const version = ++quotaSequence;
    quota.replaceChildren();
    if (tab === 'timeline') return;
    quota.append(el('p','正在读取今日配额…'));
    try {
      const q = await api.apiGet('console/mod/proactive/quota');
      if (!alive || version !== quotaSequence) return;
      const box = el('section',null,'chr-glass chr-stack');
      box.append(el('h2','今日配额'),el('small',`现实自然日 +08:00 · 勿扰${q.quiet_hours_active ? '中' : '未开启'}`));
      for (const [label,used,limit] of [['文字',q.text_used,q.text_limit],['图片',q.image_used,q.image_limit]])
        box.append(el('p',`${label} · 已用 ${used} / ${limit} · 剩余 ${Math.max(0,limit-used)}`));
      for (const c of q.characters) box.append(el('p',`${name(c.character_id)} · 连续未回复 ${c.consecutive_unreplied} / ${c.unreplied_limit} · 冷却 ${c.cooldown_remaining_minutes} 分钟 · ${c.next_allowed_at_iso == null ? '需等待玩家回复' : '预估最早 '+stamp(c.next_allowed_at_iso)}`));
      quota.replaceChildren(box);
    } catch (error) { if (alive && version === quotaSequence) failure(quota,'配额',error,loadQuota); }
  }
  async function load() {
    // 每次筛选、翻页、调试切换都替换加载代次，并立即清空旧 DOM（包括 Trace）。
    // Bridge 不提供取消句柄；只允许当前挂载、当前代次的成功或失败回填。
    const version = ++sequence, q = queries[tab];
    results.replaceChildren(el('p','正在读取记录…','skeleton'));
    try {
      const data = await api.apiGet('console/mod/'+endpoints[tab],{...q});
      if (!alive || version !== sequence) return;
      if (tab === 'timeline') { q.page = data.page; q.page_size = data.page_size; }
      const pages = Math.max(1,Math.ceil(data.total/q.page_size));
      if (q.page > pages) { q.page = pages; return load(); }
      const list = el('div',null,'chr-list chr-stack');
      for (const item of data.items) list.append(tab === 'timeline' ? eventCard(item) : logCard(item));
      if (!data.items.length) list.append(el('p','当前条件下暂无记录'));
      const nav = el('div',null,'chr-row');
      const prev = button('上一页',()=>{ q.page--; load(); }); prev.disabled = q.page <= 1;
      const next = button('下一页',()=>{ q.page++; load(); }); next.disabled = q.page >= pages;
      nav.append(prev,el('span',`第 ${q.page} / ${pages} 页 · 共 ${data.total} 条`),next);
      results.replaceChildren(list,nav);
    } catch (error) { if (alive && version === sequence) failure(results,'记录',error,load); }
  }
  function switchTab(key) {
    tab = key;
    for (const btn of tabs.children) btn.setAttribute('aria-pressed',String(btn.dataset.tab === key));
    drawFilters(); loadQuota(); load();
  }
  for (const [key,label] of Object.entries({timeline:'编年史时间轴',contact:'主动联系',image:'生图记录'})) {
    const btn = button(label,()=>switchTab(key)); btn.dataset.tab = key; tabs.append(btn);
  }
  const unsubscribe = store.subscribe((state,prev) => {
    if (state.bootstrap !== bootstrap) {
      bootstrap = state.bootstrap; drawArcs(); drawFilters(); loadQuota(); load();
    } else if (debug(state) !== debug(prev)) {
      drawArcs(); load();
    } else if (tab === 'timeline' && state.status?.latest_event_id !== prev.status?.latest_event_id) load();
  });
  dispose = () => { alive = false; unsubscribe(); main.remove(); };
  drawArcs(); switchTab(tab);
}
