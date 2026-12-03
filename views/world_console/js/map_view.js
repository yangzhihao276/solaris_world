// 原生 ES 模块，由 manifest 白名单入口加载。每个宿主 store 独立保留排版历史。
const histories = new WeakMap();
const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));
const locationRoute = "console/mod/world_packs/location/save";
let dispose;
export function unmount() {
  dispose?.();
  dispose = null;
}
function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}
function button(text, click, title = text) {
  const b = el("button", "", text);
  b.type = "button";
  b.title = title;
  b.setAttribute("aria-label", title);
  b.onclick = click;
  return b;
}
function spread(nodes, aspect) {
  // 按原先的纵横顺序分行，末行居中；可用格宽随画布比例和节点数调整。
  const cols = clamp(Math.round(Math.sqrt(nodes.length * aspect)), 1, nodes.length);
  const rows = Math.ceil(nodes.length / cols),
    result = [];
  const ordered = [...nodes].sort((a, b) => a.y - b.y || a.x - b.x);
  for (let row = 0; row < rows; row++) {
    const group = ordered.slice(row * cols, (row + 1) * cols).sort((a, b) => a.x - b.x);
    group.forEach(({ id }, i) =>
      result.push({
        id,
        x: clamp(50 + ((i - (group.length - 1) / 2) * 80) / Math.max(1, cols - 1), 8, 92),
        y: rows === 1 ? 50 : clamp(18 + (row * 64) / (rows - 1), 8, 92),
      })
    );
  }
  return result;
}
export function mount(host, { api, store, toast }) {
  unmount();
  const root = el("div", "sol-map");
  const bar = el("div", "sm-bar"),
    selector = el("select");
  selector.setAttribute("aria-label", "大区");
  const layout = el("div", "sm-layout"),
    stage = el("div", "sm-stage"),
    atmosphere = el("div", "sm-atmosphere");
  const plane = el("div", "sm-plane"),
    links = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  links.setAttribute("aria-hidden", "true");
  const pins = el("div", "sm-pins"),
    faces = el("div", "sm-faces"),
    detail = el("aside", "sm-detail");
  const heading = el("div", "sm-heading"),
    title = el("h2"),
    subtitle = el("p");
  heading.append(title, subtitle);
  const controls = el("div", "sm-controls"),
    tools = el("div", "sm-tools"),
    input = el("input");
  input.type = "file";
  input.accept = "image/png,image/jpeg,image/webp";
  input.hidden = true;
  bar.append(el("h1", "", "交互地图"), selector);
  plane.append(links, pins, faces);
  stage.append(atmosphere, plane, heading, controls);
  layout.append(stage, detail);
  root.append(bar, layout, tools, input);
  host.replaceChildren(root);
  const state = () => store.getState(),
    data = () => state().bootstrap;
  const region = () => data().regions.find((r) => r.id === state().regionId) || data().regions[0];
  const nodes = () => data().locations.filter((l) => l.region_id === region()?.id);
  const active = () => nodes().find((l) => l.id === selected);
  if (!histories.has(store)) histories.set(store, new Map());
  const history = histories.get(store),
    key = () => JSON.stringify([data().world_state.world_id ?? location.pathname, region()?.id]);
  const avatars = new Map(),
    pointers = new Map();
  let alive = true,
    busy = false,
    editing = false,
    selected,
    regionId,
    frame = 0,
    gesture,
    draft;
  let zoom = 1,
    panX = 0,
    panY = 0,
    imageRef,
    imageToken = 0,
    eventsToken = 0,
    recent = [],
    eventsNote = "";
  let presentOverride,
    formMode,
    sheetOpen = false;
  const charsAt = (id) =>
    presentOverride?.id === id
      ? presentOverride.people
      : data().characters.filter(
          (c) => c.current_location_id === id && c.active_tier !== "dormant"
        );
  function bootstrap(patch) {
    if (alive) store.setState({ bootstrap: { ...data(), ...patch } });
  }
  async function action(fn) {
    if (busy || !alive) return;
    busy = true;
    locks();
    try {
      await fn();
    } catch (e) {
      if (alive) toast(e?.message || "地图操作失败，请重试");
    } finally {
      if (alive) {
        busy = false;
        locks();
      }
    }
  }
  function locks() {
    for (const b of root.querySelectorAll("[data-write]")) b.disabled = busy || !region();
    auto.disabled ||= !nodes().length;
    undo.disabled ||= !history.has(key());
    selector.disabled = busy;
  }
  function writeBtn(text, fn) {
    const b = button(text, () => action(fn));
    b.dataset.write = "";
    return b;
  }
  async function save(payload, onSuccess) {
    const res = await api.apiPost(locationRoute, payload);
    if (!alive) return;
    // 单条和批量都以服务端返回的完整 LocationNode 为准，同时同步扁平表和地区嵌套表。
    const byId = new Map(res.locations.map((l) => [l.id, l]));
    const merge = (list) => list.map((l) => byId.get(l.id) || l);
    onSuccess?.();
    bootstrap({
      locations: merge(data().locations),
      regions: data().regions.map((r) => ({ ...r, locations: merge(r.locations) })),
    });
  }
  const edit = button("拖拽编辑节点", () => {
    editing = !editing;
    edit.setAttribute("aria-pressed", String(editing));
  });
  edit.setAttribute("aria-pressed", "false");
  const auto = writeBtn("✨ 一键自动舒展排版", async () => {
    const list = nodes(),
      snapshot = list.map(({ id, x, y }) => ({ id, x, y })),
      k = key();
    await save(
      { locations: spread(list, stage.clientWidth / Math.max(stage.clientHeight, 1)) },
      () => history.set(k, snapshot)
    );
  });
  auto.classList.add("primary");
  const undo = writeBtn("撤销上次排版", async () => {
    const k = key();
    await save({ locations: history.get(k) }, () => history.delete(k));
  });
  async function saveImage(id, url) {
    const { region: updated } = await api.apiPost("console/mod/world_packs/region/save", {
      id,
      background_image_url: url,
    });
    if (alive) bootstrap({ regions: data().regions.map((r) => (r.id === id ? updated : r)) });
  }
  async function upload(file) {
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) throw Error("图片超过 5 MB，请缩小后重试");
    const ext = /\.(jpe?g|png|webp)$/i.exec(file.name)?.[1].toLowerCase();
    if (!ext || file.type !== `image/${ext === "jpg" ? "jpeg" : ext}`)
      throw Error("请选择 PNG、JPEG 或 WebP 图片");
    const id = region().id,
      dataURL = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(Error("图片读取失败"));
        reader.readAsDataURL(file);
      });
    if (!alive) return;
    const { asset_url } = await api.apiPost("console/assets/upload", {
      filename: `background.${ext}`,
      mime_type: file.type,
      data_base64: dataURL.split(",")[1],
    });
    if (alive) await saveImage(id, asset_url);
  }
  const replace = button("更换底图", () => input.click());
  replace.dataset.write = "";
  tools.append(
    edit,
    auto,
    undo,
    replace,
    writeBtn("清空底图", () => saveImage(region().id, ""))
  );
  input.onchange = () => {
    const file = input.files[0];
    input.value = "";
    action(() => upload(file));
  };
  stage.ondragover = (e) => e.preventDefault();
  stage.ondrop = (e) => {
    e.preventDefault();
    action(() => upload(e.dataTransfer.files[0]));
  };
  async function background(ref) {
    if (ref === imageRef) return;
    const token = ++imageToken;
    if (imageRef?.startsWith("asset://")) api.releaseAssetUrl(imageRef);
    imageRef = ref;
    atmosphere.replaceChildren();
    try {
      const local = ref?.startsWith("asset://");
      if (!local && !/^https?:\/\//i.test(ref)) return;
      const url = local ? await api.resolveAssetUrl(ref) : ref;
      if (!alive || token !== imageToken || (local && !url.startsWith("blob:"))) return;
      const img = new Image();
      img.alt = "";
      img.src = url;
      await img.decode();
      if (alive && token === imageToken) atmosphere.replaceChildren(img);
    } catch {
      /* 无图与解码失败共享同一等高线底层。 */
    }
  }
  async function events() {
    const token = ++eventsToken,
      id = region()?.id;
    recent = [];
    eventsNote = "正在读取…";
    if (!id) return;
    try {
      const page = await api.apiGet("console/mod/director/events", {
        region_id: id,
        page: 1,
        page_size: 50,
      });
      if (!alive || token !== eventsToken) return;
      recent = page.items;
      eventsNote = "";
    } catch (e) {
      if (!alive || token !== eventsToken) return;
      eventsNote = e.message || "事件读取失败";
    }
    renderEvents();
  }
  function renderEvents() {
    const list = detail.querySelector(".sm-events");
    if (!list) return;
    const items = recent.filter((e) => e.location_id === selected).slice(0, 4);
    list.replaceChildren(
      ...items.map((e) => el("p", "", e.title + (e.summary ? " · " + e.summary : "")))
    );
    if (!items.length) list.textContent = eventsNote || "暂无近期事件";
  }
  function select(id, open = true) {
    selected = id;
    formMode = null;
    sheetOpen = open;
    renderDetail();
    for (const pin of pins.children)
      pin.setAttribute("aria-pressed", String(pin.dataset.id === id));
  }
  function renderDetail() {
    const l = active();
    detail.replaceChildren();
    detail.classList.toggle("sm-open", sheetOpen);
    if (!l) {
      detail.append(el("p", "", "本区暂无地点"));
      return;
    }
    const close = button("收起", () => {
      sheetOpen = false;
      renderDetail();
      pins.querySelector('[aria-pressed="true"]')?.focus();
    });
    close.className = "sm-close";
    const people = charsAt(l.id),
      here = data().world_state.player_location_id === l.id;
    const weather =
      l.current_weather || state().status?.global_weather || data().world_state.global_weather;
    const weatherName = {
      clear: "晴",
      rain: "雨",
      fog: "雾",
      cloudy: "多云",
      retroact_rain: "溯洄雨",
      tacet_storm: "无音区风暴",
    };
    detail.append(
      close,
      el(
        "small",
        "",
        `${weatherName[weather] || weather || "天气未知"} · 危险等级 ${l.danger_level ?? 0}`
      ),
      el("h2", "", l.name),
      el("p", "", l.atmosphere)
    );
    for (const id of l.neighbors || []) {
      const dest = data().locations.find((n) => n.id === id);
      if (dest && dest.region_id !== l.region_id)
        detail.append(
          button("前往查看 · " + dest.name, () => {
            store.setState({ regionId: dest.region_id });
            select(dest.id);
          })
        );
    }
    detail.append(
      el("h3", "", "在场角色"),
      el("p", "", people.map((c) => c.name).join("、") || "暂无在场角色")
    );
    if (here && people.length) detail.append(el("strong", "sm-badge", "此刻面对面"));
    const ids = new Set(people.map((c) => c.id));
    const todos = data().pending_todos.filter(
      (t) => ids.has(t.character_id) && t.status === "pending"
    );
    detail.append(
      el("h3", "", "未完成待办"),
      ...(todos.length ? todos.map((t) => t.content) : ["暂无相关待办"]).map((t) => el("p", "", t)),
      el("h3", "", "近期事件"),
      el("div", "sm-events")
    );
    renderEvents();
    const actions = el("div", "sm-actions");
    detail.append(actions);
    actions.append(
      writeBtn(here ? "玩家在此" : "移动到这里", async () => {
        const res = await api.apiPost("console/player/move", { location_id: l.id });
        if (!alive) return;
        presentOverride = { id: l.id, people: res.present_characters };
        bootstrap({ world_state: res.world_state });
        toast("玩家位置已更新");
      }),
      button("在此空投事件", () => {
        formMode = "drop";
        renderDetail();
      }),
      button("编辑地点", () => {
        formMode = "edit";
        renderDetail();
      })
    );
    if (formMode) renderForm(l);
    locks();
  }
  function renderForm(l) {
    const form = el("form", "sm-form"),
      fields = {};
    const isEdit = formMode === "edit";
    function field(name, label, value, tag = "input") {
      const wrap = el("label", "", label),
        box = el(tag);
      box.required = true;
      box.value = value;
      fields[name] = box;
      if (name === "x" || name === "y") {
        box.type = "number";
        box.min = 0;
        box.max = 100;
        box.step = "any";
      }
      wrap.append(box);
      form.append(wrap);
    }
    if (isEdit) {
      field("name", "地点名称", l.name);
      field("atmosphere", "地点氛围", l.atmosphere, "textarea");
      field("x", "横坐标", l.x);
      field("y", "纵坐标", l.y);
    } else {
      field("title", "事件标题", "");
      field("description", "事件描述", "", "textarea");
    }
    const submit = el("button", "", isEdit ? "保存地点" : "加入空投队列");
    submit.dataset.write = "";
    form.append(
      submit,
      button("取消", () => {
        formMode = null;
        renderDetail();
      })
    );
    detail.append(form);
    form.onsubmit = (e) => {
      e.preventDefault();
      action(async () => {
        if (isEdit)
          await save(
            {
              id: l.id,
              name: fields.name.value.trim(),
              atmosphere: fields.atmosphere.value.trim(),
              x: fields.x.valueAsNumber,
              y: fields.y.valueAsNumber,
            },
            () => {
              formMode = null;
            }
          );
        else {
          await api.apiPost("console/mod/director/god_drop", {
            location_id: l.id,
            title: fields.title.value.trim(),
            description: fields.description.value.trim(),
            trigger_now: false,
          });
          if (alive) {
            formMode = null;
            renderDetail();
            toast("空投事件已入队");
          }
        }
      });
    };
  }
  function line(a, b, cross) {
    const path = document.createElementNS(links.namespaceURI, "line");
    for (const [key, val] of Object.entries({ x1: a.x, y1: a.y, x2: b.x, y2: b.y }))
      path.setAttribute(key, val + "%");
    path.dataset.start = a.id;
    if (cross) path.classList.add("sm-cross");
    else path.dataset.end = b.id;
    links.append(path);
  }
  const position = (el, x, y) => {
    el.style.setProperty("--node-x", `${x}cqw`);
    el.style.setProperty("--node-y", `${y}cqh`);
  };
  function drawGraph() {
    links.replaceChildren();
    pins.replaceChildren();
    const all = new Map(data().locations.map((l) => [l.id, l]));
    if (draft) all.set(draft.id, draft);
    const seen = new Set(),
      liveFaces = new Set();
    for (const original of nodes()) {
      const l = all.get(original.id);
      for (const id of l.neighbors || []) {
        const dest = all.get(id),
          pair = JSON.stringify([l.id, id].sort());
        if (!dest || seen.has(pair)) continue;
        seen.add(pair);
        const cross = l.region_id !== dest.region_id;
        line(l, cross ? { x: l.x < 50 ? 0 : 100, y: l.y } : dest, cross);
      }
      const pin = button(l.name, () => select(l.id));
      pin.className = "sm-pin";
      pin.dataset.id = l.id;
      pin.setAttribute("aria-pressed", String(selected === l.id));
      pin.classList.toggle("sm-anomaly", !!l.tacet_anomaly);
      pin.prepend(
        el(
          "i",
          "",
          data().world_state.player_location_id === l.id
            ? "★"
            : l.node_type === "beacon"
            ? "◇"
            : "•"
        )
      );
      position(pin, l.x, l.y);
      pins.append(pin);
      charsAt(l.id).forEach((c, i) => {
        liveFaces.add(c.id);
        let entry = avatars.get(c.id);
        if (!entry) {
          entry = { node: el("span", "sm-face") };
          avatars.set(c.id, entry);
          faces.append(entry.node);
        }
        const face = entry.node,
          ref = c.visual?.avatar_url || "";
        if (entry.ref !== ref || entry.name !== c.name) {
          entry.release?.();
          face.textContent = c.name.slice(0, 1);
          face.title = c.name;
          entry.ref = ref;
          entry.name = c.name;
          if (ref) {
            const img = el("img");
            img.alt = c.name;
            face.append(img);
            entry.release = api.bindAsset(img, ref);
          }
        }
        positionFace(face, l);
        face.style.marginLeft = i * 19 - 9 + "px";
      });
    }
    for (const [id, v] of avatars)
      if (!liveFaces.has(id)) {
        v.release?.();
        v.node.remove();
        avatars.delete(id);
      }
  }
  function render() {
    const r = region();
    if (regionId !== r?.id) {
      regionId = r?.id;
      selected = null;
      draft = null;
      gesture = null;
      pointers.clear();
      zoom = 1;
      panX = panY = 0;
      sheetOpen = false;
      formMode = null;
      events();
    }
    if (!active())
      selected =
        nodes().find((l) => l.id === data().world_state.player_location_id)?.id || nodes()[0]?.id;
    selector.replaceChildren(
      ...data().regions.map((v) => new Option(v.name, v.id, false, v.id === r?.id))
    );
    title.textContent = r?.name || "暂无大区";
    subtitle.textContent = r?.description || "";
    background(r?.background_image_url || "");
    drawGraph();
    transform();
    renderDetail();
    locks();
  }
  selector.onchange = () => store.setState({ regionId: selector.value });
  const scaleLabel = el("output");
  function transform() {
    plane.style.transform = `translate(${panX}px,${panY}px) scale(${zoom})`;
    scaleLabel.textContent = Math.round(zoom * 100) + "%";
  }
  // 以指针为缩放锚点，先反算旧画布坐标，再求新平移量；背景不参与变换或重新解码。
  function scaleAt(value, x, y) {
    const z = clamp(value, 0.55, 3);
    panX = x - ((x - panX) * z) / zoom;
    panY = y - ((y - panY) * z) / zoom;
    zoom = z;
  }
  function positionFace(face, l) {
    face.style.transform = `translate(${l.x}cqw,${l.y}cqh)`;
  }
  function previewDrag(l) {
    const pin = pins.querySelector(`[data-id="${CSS.escape(l.id)}"]`);
    if (pin) position(pin, l.x, l.y);
    for (const edge of links.children) {
      const start = edge.dataset.start === l.id;
      if (!start && edge.dataset.end !== l.id) continue;
      edge.setAttribute(start ? "x1" : "x2", l.x + "%");
      edge.setAttribute(start ? "y1" : "y2", l.y + "%");
      if (edge.classList.contains("sm-cross")) {
        edge.setAttribute("x2", l.x < 50 ? "0%" : "100%");
        edge.setAttribute("y2", l.y + "%");
      }
    }
    for (const c of charsAt(l.id)) {
      const face = avatars.get(c.id);
      if (face) positionFace(face.node, l);
    }
  }
  // 同一帧合并多个指针事件，只写视口变换或活动节点与邻边，不重建节点和头像。
  function schedule() {
    if (!frame)
      frame = requestAnimationFrame(() => {
        frame = 0;
        transform();
        if (draft) previewDrag(draft);
      });
  }
  function centered(factor) {
    scaleAt(zoom * factor, stage.clientWidth / 2, stage.clientHeight / 2);
    schedule();
  }
  controls.append(
    button("−", () => centered(1 / 1.25), "缩小"),
    scaleLabel,
    button("＋", () => centered(1.25), "放大"),
    button("复位", () => {
      zoom = 1;
      panX = panY = 0;
      schedule();
    })
  );
  plane.onwheel = (e) => {
    e.preventDefault();
    const rect = stage.getBoundingClientRect();
    scaleAt(zoom * Math.exp(-e.deltaY * 0.0015), e.clientX - rect.left, e.clientY - rect.top);
    schedule();
  };
  // 捕获在固定画布上，节点临时重绘也可持续拖拽。归一化位移 = 屏幕位移 / 当前缩放后画布尺寸。
  const point = (e) => ({ x: e.clientX, y: e.clientY });
  function pair() {
    const [a, b] = pointers.values();
    return {
      x: (a.x + b.x) / 2,
      y: (a.y + b.y) / 2,
      d: Math.max(1, Math.hypot(a.x - b.x, a.y - b.y)),
    };
  }
  stage.onpointerdown = (e) => {
    if (e.button !== 0 || e.target.closest(".sm-controls") || busy || pointers.size >= 2) return;
    const id = e.target.closest("[data-id]")?.dataset.id;
    pointers.set(e.pointerId, point(e));
    stage.setPointerCapture(e.pointerId);
    if (pointers.size === 2) {
      draft = null;
      drawGraph();
      gesture = { pair: pair() };
    } else
      gesture = {
        start: point(e),
        x: panX,
        y: panY,
        id,
        node: editing && nodes().find((l) => l.id === id),
      };
  };
  stage.onpointermove = (e) => {
    if (!gesture || !pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, point(e));
    if (gesture.pair) {
      if (pointers.size < 2) return;
      const now = pair(),
        prev = gesture.pair,
        rect = stage.getBoundingClientRect();
      scaleAt((zoom * now.d) / prev.d, prev.x - rect.left, prev.y - rect.top);
      panX += now.x - prev.x;
      panY += now.y - prev.y;
      gesture.pair = now;
    } else {
      const dx = e.clientX - gesture.start.x,
        dy = e.clientY - gesture.start.y;
      if (!gesture.moved && Math.hypot(dx, dy) < 5) return;
      gesture.moved = true;
      if (gesture.node) {
        const l = gesture.node;
        draft = {
          ...l,
          x: clamp(l.x + (100 * dx) / (zoom * stage.clientWidth), 0, 100),
          y: clamp(l.y + (100 * dy) / (zoom * stage.clientHeight), 0, 100),
        };
      } else {
        panX = gesture.x + dx;
        panY = gesture.y + dy;
      }
    }
    schedule();
  };
  function end(e, cancelled) {
    if (!pointers.delete(e.pointerId)) return;
    const g = gesture,
      patch = draft;
    draft = null;
    if (!pointers.size) gesture = null;
    if (!g || g.pair) return;
    if (patch) {
      drawGraph();
      if (!cancelled) action(() => save({ id: patch.id, x: patch.x, y: patch.y }));
    } else if (!cancelled && !g.moved && g.id) select(g.id);
  }
  stage.onpointerup = (e) => end(e, false);
  stage.onpointercancel = stage.onlostpointercapture = (e) => end(e, true);
  const unsub = store.subscribe((s, p) => {
    if (s.regionId !== p.regionId || s.bootstrap !== p.bootstrap) {
      if (s.bootstrap.characters !== p.bootstrap.characters) presentOverride = null;
      render();
    } else if (s.status?.tick_count !== p.status?.tick_count) {
      events();
      if (!formMode) renderDetail();
    }
  });
  dispose = () => {
    alive = false;
    unsub();
    cancelAnimationFrame(frame);
    imageToken++;
    eventsToken++;
    if (imageRef?.startsWith("asset://")) api.releaseAssetUrl(imageRef);
    for (const v of avatars.values()) v.release?.();
    avatars.clear();
    pointers.clear();
    root.remove();
  };
  render();
}
