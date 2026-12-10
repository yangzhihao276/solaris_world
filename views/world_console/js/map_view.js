import {
  beaconsInView, createMapModel, floorFor, floorOptions, labelLevel, mapStatusView, moveState,
  intersects, panelFor, routeSegments, searchMap, viewIncludes, visibleOverlays, visibleTiles,
} from "./map_model.js";

let disposeMap;
const STEP_NAME = { explicit: "普通路线", hub_teleport: "中枢互传", floor_change: "换层" };
const STEP_MARK = { hub_teleport: "⇄", floor_change: "↕" };
const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));
const nameOf = (node) => node.display_name || node.kuro_id;

function el(tag, className = "", text = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

function button(text, action, primary = false) {
  const node = el("button", primary ? "control primary-button" : "control", text);
  node.type = "button";
  if (action) node.addEventListener("click", action);
  return node;
}

function setOptions(select, choices, value) {
  select.replaceChildren(...Array.from(choices, ([key, name]) => new Option(name, key)));
  select.value = value;
}

function field(label, input) {
  const wrapper = el("label", "map-field");
  wrapper.append(el("span", "muted", label), input);
  return wrapper;
}

/** Bridge requests cannot be cancelled. Limit concurrent reads and drop queued off-screen images. */
function imageLayer(root, api, onError) {
  const entries = new Map();
  const cache = new Map();
  const pending = new Set();
  let disposed = false;
  function load() {
    for (const entry of entries.values()) {
      if (disposed || pending.size >= 8) break;
      if (entry.started || pending.has(entry.key)) continue;
      entry.started = true;
      pending.add(entry.key);
      void api.readMapImage(entry.kind, entry.path).then((blob) => {
        if (disposed) return;
        cache.set(entry.key, blob);
        if (cache.size > 96) cache.delete(cache.keys().next().value);
        const current = entries.get(entry.key);
        if (current && !current.url) attach(current, blob);
      }).catch(() => {
        if (!disposed && entries.get(entry.key) === entry) onError();
      }).finally(() => { pending.delete(entry.key); load(); });
    }
  }
  function attach(entry, blob) {
    entry.started = true;
    entry.url = URL.createObjectURL(blob);
    entry.node.src = entry.url;
  }
  function remove(entry) {
    entry.node.remove();
    if (entry.url) URL.revokeObjectURL(entry.url);
  }
  return {
    sync(rows, project, scale, resourceVersion) {
      const keys = new Set();
      for (const { kind, path, box, order = 0 } of rows) {
        const key = `${resourceVersion}:${kind}/${path}`;
        keys.add(key);
        let entry = entries.get(key);
        if (!entry) {
          const node = el("img", "map-picture");
          node.alt = "";
          node.draggable = false;
          node.decoding = "async";
          node.style.zIndex = String(order);
          node.addEventListener("error", onError);
          root.append(node);
          entry = { key, kind, path, node };
          entries.set(key, entry);
          const cached = cache.get(key);
          if (cached) attach(entry, cached);
        }
        const [x, y] = project(box);
        entry.node.style.transform = `translate(${x}px,${y}px)`;
        entry.node.style.width = `${(box[2] - box[0]) * scale}px`;
        entry.node.style.height = `${(box[3] - box[1]) * scale}px`;
      }
      for (const [key, entry] of entries) {
        if (!keys.has(key)) { remove(entry); entries.delete(key); }
      }
      load();
    },
    dispose() {
      disposed = true;
      for (const entry of entries.values()) remove(entry);
      entries.clear();
      cache.clear();
    },
  };
}

export function mount(container, { api, store, toast, utils }) {
  unmount();
  if (utils.signal.aborted) return;
  const lifetime = new AbortController();
  const { signal } = lifetime;
  const listen = (node, event, fn, options) => node.addEventListener(event, fn, { ...options, signal });
  const root = el("section", "panel-map");
  const heading = el("header", "panel-card map-heading");
  const title = el("h1", "", "世界地图");
  const status = el("span", "badge map-version");
  const fault = el("p", "map-fault");
  fault.setAttribute("role", "alert");
  const retry = button("重新读取地图", () => void loadCatalog());
  heading.append(title, status, fault, retry);
  const toolbar = el("div", "panel-card map-toolbar");
  const panelSelect = el("select", "control");
  const floorSelect = el("select", "control");
  const regionSelect = el("select", "control");
  const search = el("input", "control");
  search.type = "search";
  search.placeholder = "信标名、地名、分区或 kuro_id";
  const results = el("div", "map-results");
  results.setAttribute("aria-label", "地图搜索结果");
  toolbar.append(field("地图视图", panelSelect), field("楼层 / 重力", floorSelect), field("分区跳转", regionSelect), field("搜索地图", search), results);
  const stage = el("div", "panel-card map-stage");
  stage.tabIndex = 0;
  stage.setAttribute("aria-label", "地图。方向键平移，加减键缩放，Home 重置视野");
  const imagery = el("div", "map-imagery");
  const canvas = el("canvas", "map-ink");
  const pins = el("div", "map-pins");
  const scaleLabel = el("output", "map-scale");
  const warning = el("p", "map-image-warning", "部分图片未能加载");
  warning.hidden = true;
  const tools = el("div", "map-controls");
  const zoomOut = button("−", () => zoom(.7));
  const zoomIn = button("＋", () => zoom(1.4));
  zoomOut.setAttribute("aria-label", "缩小地图");
  zoomIn.setAttribute("aria-label", "放大地图");
  const center = button("定位玩家", () => {
    const node = model?.beaconsById.get(playerId());
    if (node) selectBeacon(node, true);
  });
  const reset = button("重置视野", () => fit(model?.panels.get(panel).bounds));
  tools.append(zoomOut, zoomIn, center, reset);
  stage.append(imagery, canvas, pins, scaleLabel, warning, tools);
  const detail = el("aside", "panel-card map-detail");
  detail.setAttribute("aria-label", "信标详情与行程");
  const detailTitle = el("h2", "", "信标详情");
  const facts = el("div", "map-facts");
  const routeBox = el("div", "map-route-info");
  routeBox.setAttribute("aria-live", "polite");
  const feedback = el("p", "map-feedback");
  feedback.setAttribute("role", "status");
  const move = button("移动至此", () => void travel(), true);
  const eventDrop = el("details", "map-event-drop");
  const eventForm = el("form");
  const eventTitle = el("input", "control");
  const eventDescription = el("textarea", "control");
  eventTitle.required = eventDescription.required = true;
  const trigger = el("input");
  trigger.type = "checkbox";
  const immediate = el("label");
  immediate.append(trigger, document.createTextNode("立即推演"));
  const sendEvent = button("提交空投");
  sendEvent.type = "submit";
  eventForm.append(field("事件标题", eventTitle), field("事件描述", eventDescription), immediate, sendEvent);
  eventDrop.append(el("summary", "", "空投事件"), eventForm);
  detail.append(detailTitle, facts, routeBox, move, feedback, eventDrop);
  const workspace = el("div", "map-workspace");
  workspace.append(stage, detail);
  const legend = el("div", "map-legend muted");
  legend.append(...["◆ 中枢", "● 小型", "✦ 玩家", "⌂ 家园 / 安全点", "⇧ 反重力", "━ 普通路线", "┄ 互传", "↕ 换层"]
    .map((entry) => el("span", "", entry)));
  root.append(heading, toolbar, workspace, legend);
  container.replaceChildren(root);

  const imageCache = imageLayer(imagery, api, () => { warning.hidden = false; });
  const camera = { x: 0, y: 0, scale: 1 };
  const markers = new Map();
  let state = store.getState();
  let model, catalogKey, selected, route, presence, gesture;
  let panel = "", floor = "", frame = 0, catalogRequest = 0, routeRequest = 0;
  let routeError = "", catalogError = "", moving = false;
  let searchMatches = [];
  const playerId = () => state.world_state?.player_location_id;
  const nameFor = (node) => state.locations?.find(({ id }) => id === node.kuro_id)?.name || nameOf(node);
  const project = ([x, y]) => [x * camera.scale + camera.x, y * camera.scale + camera.y];
  const viewport = () => [(-camera.x) / camera.scale, (-camera.y) / camera.scale,
    (stage.clientWidth - camera.x) / camera.scale, (stage.clientHeight - camera.y) / camera.scale];
  const mapStatus = () => mapStatusView(state.map_status);
  const peopleAt = (id) => state.characters.filter((person) => person.active_tier !== "dormant"
    && person.current_location_id === id && (presence?.locationId !== id || presence.ids.includes(person.id)));

  function scheduleDraw() {
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; if (!signal.aborted) draw(); });
  }

  function fit(bounds, maxScale = 2) {
    if (!bounds) return;
    const [x0, y0, x1, y1] = bounds;
    camera.scale = Math.min(maxScale, Math.max(1, stage.clientWidth - 36) / Math.max(1, x1 - x0),
      Math.max(1, stage.clientHeight - 36) / Math.max(1, y1 - y0));
    camera.x = (stage.clientWidth - (x0 + x1) * camera.scale) / 2;
    camera.y = (stage.clientHeight - (y0 + y1) * camera.scale) / 2;
    scheduleDraw();
  }

  function zoom(factor, x = stage.clientWidth / 2, y = stage.clientHeight / 2) {
    if (!model) return;
    const [x0, y0, x1, y1] = model.panels.get(panel).bounds;
    const fitScale = Math.min(stage.clientWidth / (x1 - x0), stage.clientHeight / (y1 - y0));
    const scale = clamp(camera.scale * factor, fitScale * .75, 2);
    camera.x = x - (x - camera.x) * scale / camera.scale;
    camera.y = y - (y - camera.y) * scale / camera.scale;
    camera.scale = scale;
    scheduleDraw();
  }

  function setView(nextPanel, nextFloor = "") {
    panel = nextPanel;
    floor = nextFloor;
    panelSelect.value = panel;
    setOptions(floorSelect, floorOptions(model, panel), floor);
  }

  function focusPoint(item, preferredScale, selectedFloor = "") {
    setView(panelFor(model, item), selectedFloor);
    const [x, y] = model.point(item);
    fit([x, y, x, y], preferredScale);
  }

  function jumpRegion(unit) {
    const nodes = model.beacons.filter((node) => node.unit === unit);
    if (!nodes.length) return;
    const view = panelFor(model, nodes[0]);
    const commonPanel = nodes.every((node) => panelFor(model, node) === view) ? view : "";
    const points = nodes.map(model.point);
    setView(commonPanel);
    const x = points.map(([value]) => value), y = points.map(([, value]) => value);
    fit([Math.min(...x), Math.min(...y), Math.max(...x), Math.max(...y)], 1);
  }

  function selectBeacon(node, focus) {
    if (selected !== node) {
      eventDrop.open = false;
      eventForm.reset();
    }
    selected = node;
    feedback.textContent = "";
    if (focus) focusPoint(node, Math.max(.55, camera.scale), floorFor(node));
    renderDetails();
    void previewRoute();
  }

  function renderResults() {
    searchMatches = model ? searchMap(model, search.value) : [];
    if (!model || !search.value.trim()) { results.replaceChildren(); return; }
    const matches = searchMatches;
    results.replaceChildren(el("p", "muted", matches.length ? `找到 ${matches.length} 项` : "没有匹配的信标、地名或分区"),
      ...matches.slice(0, 10).map((hit) => {
        const { kind, item } = hit;
        const copy = kind === "beacon" ? `${nameFor(item)} · ${item.kuro_id}` : kind === "region" ? `分区 · ${item.unit}` : `地名 · ${item.name}`;
        return button(copy, () => revealSearchResult(hit));
      }));
  }

  function revealSearchResult({ kind, item }) {
    if (kind === "beacon") selectBeacon(item, true);
    if (kind === "place") focusPoint(item, item.level === 3 ? 2 : .55);
    if (kind === "region") { regionSelect.value = item.unit; jumpRegion(item.unit); }
    search.value = "";
    renderResults();
    search.focus({ preventScroll: true });
  }

  function renderDetails() {
    detailTitle.textContent = selected ? nameFor(selected) : "信标详情";
    facts.replaceChildren();
    eventDrop.hidden = !selected || !mapStatus().ready
      || !state.manifest?.modules?.some(({ route_namespace, enabled }) => route_namespace === "director" && enabled);
    if (!selected) { facts.append(el("p", "muted", "选择地图上的信标或使用搜索定位。")); return; }
    const { kuro_id: id, category, unit, area_l2, area_l3, layer, level, floor_id, is_antigravity, gravity_type } = selected;
    const fields = el("dl");
    for (const [label, value] of [
      ["库洛 ID", id], ["类别", category], ["分区 / 子区", [...new Set([unit, area_l2, area_l3].filter(Boolean))].join(" / ")],
      ["楼层", [layer, level !== "0" ? level : "", floor_id ? `组 ${floor_id}` : ""].filter(Boolean).join(" · ") || "地表"],
      ["重力", `${is_antigravity ? "反重力" : "常重力"} · 类型 ${gravity_type}`],
    ]) fields.append(el("dt", "muted", label), el("dd", "", value));
    const flags = [id === playerId() && "玩家当前位置", id === state.player_profile?.home_location_id && "家园",
      state.locations?.some((item) => item.id === id && item.node_type === "safehouse") && "安全点"].filter(Boolean);
    if (flags.length) facts.append(el("p", "badge", flags.join(" · ")));
    const location = state.locations?.find((item) => item.id === id);
    facts.append(fields, el("p", "", location?.atmosphere || selected.location_description || selected.kuro_description || "暂无信标描述"));
    const people = peopleAt(id);
    facts.append(el("h3", "", "当前停留角色"), el("p", "muted", people.map(({ name }) => name).join("、") || "暂无角色停留"));
  }

  function paintRoute() {
    const health = mapStatus();
    move.disabled = moving || !health.ready || !route || !selected || selected.kuro_id === playerId();
    move.textContent = moving ? "正在移动…" : selected?.kuro_id === playerId() ? "已在此处" : "移动至此";
    routeBox.replaceChildren();
    const message = health.error || catalogError || routeError;
    if (message) routeBox.append(el("p", "map-route-note", message));
    if (route && health.ready) {
      const badges = [route.cross_region && "跨区", route.uses_hub_teleport && "中枢互传", route.uses_floor_change && "换层"].filter(Boolean);
      const summary = el("div", "map-route-summary");
      summary.append(el("strong", "", `预计 ${route.total_minutes} 分钟`), el("span", "badge", route.map_version),
        ...badges.map((label) => el("span", "badge", label)));
      const steps = el("ol", "map-steps");
      for (const step of routeSegments(model, route)) {
        const row = el("li");
        const locate = button(nameFor(step.to), () => focusPoint(step.to, .65, floorFor(step.to)));
        row.append(locate, el("p", "muted", [STEP_NAME[step.kind] ?? step.kind, step.crossRegion && "跨区", `${step.world_minutes} 分钟`].filter(Boolean).join(" · ")));
        steps.append(row);
      }
      routeBox.append(summary, button("查看完整路线", () => {
        const points = routeSegments(model, route).flatMap(({ parts }) => parts.flat());
        if (!points.length) return;
        setView("", "*");
        fit([Math.min(...points.map(([x]) => x)), Math.min(...points.map(([, y]) => y)),
          Math.max(...points.map(([x]) => x)), Math.max(...points.map(([, y]) => y))], 1);
      }), steps);
    }
    scheduleDraw();
  }

  async function previewRoute() {
    const request = ++routeRequest;
    route = undefined;
    routeError = "";
    const origin_id = playerId(), destination_id = selected?.kuro_id;
    if (!mapStatus().ready || !model || !origin_id || !destination_id || origin_id === destination_id) {
      paintRoute();
      return;
    }
    const current = () => !signal.aborted && routeRequest === request && mapStatus().ready;
    routeError = "正在计算路线…";
    paintRoute();
    try {
      const result = await api.apiGet("console/map/route", { origin_id, destination_id });
      if (!current()) return;
      if (result.map_version !== model.map_status.active_version) throw new Error("地图版本已变化，请重新读取地图。");
      route = result;
      routeError = "";
    } catch (error) {
      if (!current()) return;
      routeError = error.message || "目的地不可达";
    }
    if (current()) paintRoute();
  }

  async function travel() {
    if (move.disabled || moving) return;
    const destination = selected;
    moving = true;
    paintRoute();
    try {
      const result = await api.apiPost("console/player/move", { location_id: destination.kuro_id });
      const update = moveState(store.getState(), result);
      presence = update.presence;
      store.applyWorldState(update.world, { characters: update.characters, mapPresence: update.presence });
      if (signal.aborted) return;
      const message = `已抵达 ${nameFor(destination)} · ${update.journey.minutes} 分钟 · ${update.journey.version}`;
      feedback.textContent = message;
      feedback.title = update.journey.id || "";
      toast.success(message);
    } catch (error) {
      if (!signal.aborted) {
        route = undefined;
        routeError = error.message || "移动失败";
        toast.error(routeError);
      }
    } finally {
      moving = false;
      if (!signal.aborted) paintRoute();
    }
  }

  listen(eventForm, "submit", async (event) => {
    event.preventDefault();
    const title = eventTitle.value.trim();
    const description = eventDescription.value.trim();
    if (eventDrop.hidden || sendEvent.disabled || !selected || !title || !description) return;
    const destination = selected;
    sendEvent.disabled = true;
    try {
      const result = await api.apiPost("console/mod/director/god_drop", {
        location_id: destination.kuro_id, title, description, trigger_now: trigger.checked,
      });
      const tick = result.tick_result;
      if (tick && !tick.preview_only && !tick.dry_run) {
        const current = store.getState().world_state;
        if (current && tick.tick_count >= current.tick_count) {
          store.applyWorldState({ ...current, tick_count: tick.tick_count,
            world_time_iso: tick.event?.world_time_iso ?? current.world_time_iso });
        }
        void store.bootstrap().catch(() => {});
      }
      if (signal.aborted) return;
      if (selected === destination) {
        eventForm.reset();
        eventDrop.open = false;
      }
      toast.success(tick?.preview_only || tick?.dry_run ? "已生成演练预览" : result.triggered ? "已完成空投推演" : "空投事件已加入队列");
    } catch (error) {
      if (!signal.aborted) toast.error(error.message);
    } finally {
      sendEvent.disabled = false;
    }
  });

  function drawRoute(ctx, colors) {
    for (const step of routeSegments(model, route)) {
      if (![step.from, step.to].some((node) => viewIncludes(panel, node))) continue;
      if (floor !== "*" && ![step.from, step.to].some((node) => floorFor(node) === floor && viewIncludes(panel, node))) continue;
      const dashed = step.kind === "hub_teleport" ? [8, 5] : step.kind === "floor_change" ? [2, 4] : [];
      for (const part of step.parts) {
        const points = part.map(project);
        ctx.beginPath();
        points.forEach(([x, y], index) => index ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
        ctx.lineJoin = ctx.lineCap = "round";
        ctx.setLineDash([]);
        ctx.lineWidth = 6;
        ctx.strokeStyle = "#121926";
        ctx.stroke();
        ctx.lineWidth = 2.5;
        ctx.setLineDash(dashed);
        ctx.strokeStyle = step.kind === "hub_teleport" ? colors.hub : step.kind === "floor_change" ? colors.small : colors.route;
        ctx.stroke();
        if (STEP_MARK[step.kind]) {
          const first = points[0], last = points.at(-1);
          const endpoint = viewIncludes(panel, step.from) ? first : last;
          const [x, y] = panel && panelFor(model, step.from) !== panelFor(model, step.to) ? endpoint
            : [(first[0] + last[0]) / 2, (first[1] + last[1]) / 2];
          ctx.font = "bold 22px system-ui";
          ctx.strokeStyle = "#121926";
          ctx.lineWidth = 5;
          ctx.fillStyle = "#fff";
          ctx.strokeText(STEP_MARK[step.kind], x + 8, y - 8);
          ctx.fillText(STEP_MARK[step.kind], x + 8, y - 8);
        }
      }
    }
  }

  function drawLabels(ctx, bounds, occupied) {
    const maxLevel = labelLevel(model.meta, camera.scale);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const labels = model.places.filter((place) => viewIncludes(panel, place) && place.level <= maxLevel)
      .sort((a, b) => a.level - b.level);
    for (const place of labels) {
      const point = model.point(place);
      if (!intersects(bounds, [...point, point[0] + 1, point[1] + 1])) continue;
      const [x, y] = project(point);
      ctx.font = `700 ${place.level === 1 ? 18 : place.level === 2 ? 14 : 12}px system-ui`;
      const w = ctx.measureText(place.name).width / 2 + 4;
      const offsets = [[0, 0], [0, -23], [0, 23], [-w, -17], [w, -17], [0, -42]];
      for (const [dx, dy] of offsets) {
        const box = [x + dx - w, y + dy - 10, x + dx + w, y + dy + 10];
        if (box[0] < 0 || box[1] < 0 || box[2] > stage.clientWidth || box[3] > stage.clientHeight
          || occupied.some((other) => intersects(other, box))) continue;
        occupied.push(box);
        ctx.lineWidth = 3;
        ctx.strokeStyle = "#121926";
        ctx.fillStyle = "#fff8e8";
        ctx.strokeText(place.name, x + dx, y + dy);
        ctx.fillText(place.name, x + dx, y + dy);
        break;
      }
    }
  }

  function removePin(id, record) {
    record.slots.forEach((key) => utils.assets.release(key));
    record.node.remove();
    markers.delete(id);
  }

  function clearPins() {
    for (const [id, record] of markers) removePin(id, record);
  }

  function drawPins(bounds) {
    const occupied = [];
    const visible = new Set();
    const routeIds = new Set(route?.node_ids ?? []);
    for (const beacon of beaconsInView(model, panel, floor)) {
      const { kuro_id: id, is_antigravity: anti } = beacon;
      const [px, py] = model.point(beacon);
      if (!intersects(bounds, [px - 1, py - 1, px + 1, py + 1])) continue;
      const player = id === playerId();
      const home = id === state.player_profile?.home_location_id || state.locations?.some((item) => item.id === id && item.node_type === "safehouse");
      const people = peopleAt(id);
      const hub = beacon.category === "中枢信标";
      if (camera.scale < .075 && !hub && !player && !home && !people.length && !routeIds.has(id) && id !== selected?.kuro_id) continue;
      visible.add(id);
      let record = markers.get(id);
      if (!record) {
        const node = el("button", "map-pin");
        node.type = "button";
        node.addEventListener("click", () => selectBeacon(beacon, false));
        const icon = el("span", "map-pin-icon");
        const avatars = el("span", "map-avatars");
        avatars.setAttribute("aria-hidden", "true");
        node.append(icon, avatars);
        pins.append(node);
        record = { node, icon, avatars, slots: [] };
        markers.set(id, record);
      }
      const [x, y] = project([px, py]);
      record.node.style.transform = `translate(${x}px,${y}px) translate(-50%,-50%)`;
      record.node.dataset.kind = hub ? "hub" : "small";
      record.node.dataset.player = String(player);
      record.node.setAttribute("aria-pressed", String(id === selected?.kuro_id));
      record.node.title = [nameFor(beacon), player && "玩家", home && "家园 / 安全点", anti && "反重力", ...people.map(({ name }) => name)].filter(Boolean).join(" · ");
      record.node.setAttribute("aria-label", record.node.title);
      record.icon.textContent = [player ? "✦" : hub ? "◆" : "●", home && "⌂", anti && "⇧"].filter(Boolean).join("");
      const signature = JSON.stringify(people.map(({ id, name, visual }) => [id, name, visual?.avatar_url]));
      if (signature !== record.signature) {
        record.signature = signature;
        record.slots.forEach((key) => utils.assets.release(key));
        record.slots = [];
        record.avatars.replaceChildren();
        for (const person of people.slice(0, 3)) {
          const wrapper = el("span", "map-avatar", Array.from(person.name || "◇")[0]);
          record.avatars.append(wrapper);
          if (!person.visual?.avatar_url) continue;
          const key = `map:${id}:${person.id}`;
          record.slots.push(key);
          const lease = utils.assets.set(key, person.visual.avatar_url);
          void lease.then((url) => {
            if (!url || signal.aborted || !utils.assets.isCurrent(key, lease)) return;
            const image = el("img");
            image.alt = "";
            image.referrerPolicy = "no-referrer";
            image.addEventListener("error", () => image.remove(), { once: true });
            wrapper.append(image);
            image.src = url;
          });
        }
      }
      occupied.push([x - 14, y - (people.length ? 29 : 12), x + 14, y + 12]);
    }
    for (const [id, record] of markers) if (!visible.has(id)) removePin(id, record);
    return occupied;
  }

  function draw() {
    if (!model || !mapStatus().ready || !stage.clientWidth) return;
    const bounds = viewport();
    const { tiles, overlays } = model.imagery;
    const rows = panel ? [] : visibleTiles(model.meta, tiles, bounds, camera.scale);
    const layers = overlays.length ? visibleOverlays(model, panel, floor, bounds) : [];
    imageCache.sync([...rows.map((row) => ({ ...row, kind: "tiles" })),
      ...layers.map((row) => ({ ...row, kind: "overlays", order: row.order }))], project, camera.scale, model.meta.resource_version);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const width = Math.round(stage.clientWidth * dpr), height = Math.round(stage.clientHeight * dpr);
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
    const ctx = canvas.getContext("2d");
    const occupied = drawPins(bounds);
    if (ctx) {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, stage.clientWidth, stage.clientHeight);
      const css = getComputedStyle(root);
      const colors = Object.fromEntries(["hub", "small", "route"].map((key) => [key, css.getPropertyValue(`--map-${key}`).trim()]));
      ctx.textAlign = "left";
      ctx.textBaseline = "alphabetic";
      for (const [key, { bounds: box }] of model.panels) {
        if (!key || (panel && panel !== key) || !intersects(bounds, box)) continue;
        const [x, y] = project(box), [right, bottom] = project(box.slice(2));
        ctx.setLineDash([7, 5]);
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = colors.hub;
        ctx.strokeRect(x, y, right - x, bottom - y);
      }
      drawRoute(ctx, colors);
      drawLabels(ctx, bounds, occupied);
    }
    scaleLabel.textContent = `${Math.round(camera.scale * 1000) / 10}%`;
  }

  async function loadCatalog() {
    const request = ++catalogRequest;
    const health = mapStatus();
    if (!health.ready) return;
    catalogError = "";
    retry.hidden = fault.hidden = warning.hidden = true;
    status.textContent = `${health.version} · 地图载入中`;
    try {
      const catalog = await api.apiGet("console/map/catalog");
      if (signal.aborted || request !== catalogRequest) return;
      if (catalog.map_status?.active_version !== health.version) throw new Error("地图版本已变化，请重新同步控制台。");
      model = createMapModel(catalog);
      setOptions(panelSelect, Array.from(model.panels, ([key, { name }]) => [key, name]), "");
      setOptions(regionSelect, [["", "选择分区"], ...model.regions.map(({ unit }) => [unit, unit])], "");
      setView("");
      toolbar.hidden = stage.hidden = legend.hidden = false;
      const player = model.beaconsById.get(playerId());
      center.disabled = !player;
      if (player) selectBeacon(player, true);
      else fit(model.panels.get("").bounds);
      status.textContent = `${health.version} · ${model.beacons.length} 个信标`;
      renderResults();
      renderDetails();
      paintRoute();
    } catch (error) {
      if (signal.aborted || request !== catalogRequest) return;
      catalogError = error.message || "地图目录暂不可用";
      status.textContent = `${health.version} · 读取失败`;
      fault.textContent = catalogError;
      fault.hidden = false;
      retry.hidden = false;
      paintRoute();
    }
  }

  function synchronize(next, previous) {
    state = next;
    presence = next.mapPresence;
    const health = mapStatus();
    const key = `${health.ready}:${health.version}`;
    if (catalogKey !== key) {
      catalogKey = key;
      model = selected = route = undefined;
      floor = panel = "";
      renderResults();
      imageCache.sync([], project, camera.scale, "");
      clearPins();
      toolbar.hidden = stage.hidden = legend.hidden = true;
      fault.hidden = !health.error;
      fault.textContent = health.error;
      retry.hidden = true;
      if (health.ready) void loadCatalog();
      else {
        catalogRequest++;
        status.textContent = `${health.version} · 地图不可用`;
      }
      renderDetails();
      void previewRoute();
    } else if (model) {
      if (next.locations !== previous?.locations || next.characters !== previous?.characters
          || next.player_profile !== previous?.player_profile || next.manifest !== previous?.manifest) renderDetails();
      if (playerId() !== previous?.world_state?.player_location_id || next.world_state?.ext !== previous?.world_state?.ext) void previewRoute();
      else scheduleDraw();
      const oldRegion = previous?.regionId;
      if (oldRegion !== next.regionId && next.regionId && model.regions.some(({ unit }) => unit === next.regionId)) {
        regionSelect.value = next.regionId;
        jumpRegion(next.regionId);
      }
    }
    center.disabled = !health.ready || !model?.beaconsById.has(playerId());
  }

  listen(panelSelect, "change", () => { setView(panelSelect.value); fit(model.panels.get(panel).bounds); });
  listen(floorSelect, "change", () => { floor = floorSelect.value; scheduleDraw(); });
  listen(regionSelect, "change", () => { if (regionSelect.value) jumpRegion(regionSelect.value); });
  listen(search, "input", renderResults);
  listen(search, "keydown", (event) => {
    if (event.key === "Enter" && searchMatches.length) {
      event.preventDefault();
      revealSearchResult(searchMatches[0]);
    }
  });
  listen(stage, "wheel", (event) => {
    if (!model || !event.deltaY) return;
    event.preventDefault();
    const rect = stage.getBoundingClientRect();
    zoom(event.deltaY < 0 ? 1.16 : 1 / 1.16, event.clientX - rect.left, event.clientY - rect.top);
  }, { passive: false });
  listen(stage, "pointerdown", (event) => {
    if (!model || gesture || event.button !== 0 || event.target.closest("button")) return;
    gesture = { id: event.pointerId, x: event.clientX, y: event.clientY };
    stage.setPointerCapture(event.pointerId);
    stage.dataset.dragging = "";
  });
  listen(stage, "pointermove", (event) => {
    if (gesture?.id !== event.pointerId) return;
    camera.x += event.clientX - gesture.x;
    camera.y += event.clientY - gesture.y;
    Object.assign(gesture, { x: event.clientX, y: event.clientY });
    scheduleDraw();
  });
  for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) listen(stage, event, ({ pointerId }) => {
    if (gesture?.id !== pointerId) return;
    gesture = undefined;
    delete stage.dataset.dragging;
  });
  listen(stage, "keydown", (event) => {
    if (!model || event.target !== stage) return;
    const shift = { ArrowLeft: [48, 0], ArrowRight: [-48, 0], ArrowUp: [0, 48], ArrowDown: [0, -48] }[event.key];
    if (shift) { camera.x += shift[0]; camera.y += shift[1]; scheduleDraw(); }
    else if (event.key === "+" || event.key === "=") zoom(1.4);
    else if (event.key === "-") zoom(.7);
    else if (event.key === "Home") fit(model.panels.get(panel).bounds);
    else return;
    event.preventDefault();
  });
  const observer = new ResizeObserver(scheduleDraw);
  observer.observe(stage);
  const unsubscribe = store.subscribe(synchronize);
  disposeMap = () => {
    lifetime.abort();
    unsubscribe();
    observer.disconnect();
    cancelAnimationFrame(frame);
    imageCache.dispose();
    clearPins();
    root.remove();
    utils.signal.removeEventListener("abort", unmount);
  };
  utils.signal.addEventListener("abort", unmount, { once: true });
  synchronize(state);
}

export function unmount() {
  const dispose = disposeMap;
  disposeMap = undefined;
  dispose?.();
}
