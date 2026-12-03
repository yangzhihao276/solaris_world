(() => {
  "use strict";
  const { api, store, mock } = window.Solaris;
  const $ = (selector) => document.querySelector(selector),
    rail = $("#rail"),
    view = $("#view");
  let noticeTimer,
    poll,
    frame,
    current,
    generation = 0,
    session = 0,
    suspended = false,
    queue = Promise.resolve(),
    busy = false;
  function toast(message) {
    if (suspended) return;
    clearTimeout(noticeTimer);
    $("#notice").textContent = message;
    noticeTimer = setTimeout(() => $("#notice").replaceChildren(), 4400);
  }
  function el(tag, text, cls) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (cls) element.className = cls;
    return element;
  }
  function fail(container, message, retry) {
    const box = el("section", "", "failure");
    box.append(el("h2", "连接提示"), el("p", message));
    const btn = el("button", "重新尝试");
    btn.onclick = async () => {
      btn.disabled = true;
      try {
        await retry();
      } finally {
        btn.disabled = false;
      }
    };
    box.append(btn);
    container.replaceChildren(box);
    toast(message);
  }
  // 使用页面基址保留宿主路径令牌；拒绝绝对路径、查询、编码绕行和点目录。
  function moduleURL(path) {
    if (typeof path !== "string" || !/^\.\/js\/panels\/(?:[\w-]+\/)*[\w-]+\.js$/.test(path))
      throw new Error("面板模块路径无效");
    return new URL(path, document.baseURI).href;
  }
  async function dispose() {
    const old = current;
    current = null;
    if (old) await old.unmount();
  }
  function selectPanel(panel) {
    if (suspended) return;
    const id = ++generation;
    store.setState({ panelId: panel.id });
    $("#drawer").close();
    // 异步挂载/卸载串行；中途切换把旧容器立即移出文档，旧任务只持有已分离节点。
    view.replaceChildren(el("div", "正在加载面板…", "skeleton"));
    queue = queue
      .then(async () => {
        await dispose();
        if (id !== generation) return;
        if (mock && store.getState().bootstrap) {
          const bootstrap = await api.apiGet("console/bootstrap");
          if (id !== generation) return;
          store.setState({ bootstrap });
        }
        const url = moduleURL(panel.module_js);
        const mod = await import(url);
        if (id !== generation) return;
        if (typeof mod.mount !== "function" || typeof mod.unmount !== "function")
          throw new Error("面板缺少挂载或卸载入口");
        current = mod;
        const host = el("section", "");
        view.replaceChildren(host);
        await mod.mount(host, { api, store, toast });
      })
      .catch(async (err) => {
        try {
          await dispose();
        } finally {
          if (id === generation)
            fail(
              view,
              /^(面板)/.test(err.message) ? err.message : "面板加载失败，请检查面板文件后重试",
              () => selectPanel(panel),
            );
        }
      });
    return queue;
  }
  function navigation(panels) {
    rail.replaceChildren();
    for (const p of [...panels].sort((a, b) => a.order - b.order)) {
      const btn = el("button", p.title);
      btn.dataset.panel = p.id;
      btn.onclick = () => selectPanel(p);
      rail.append(btn);
    }
  }
  rail.onkeydown = (event) => {
    const buttons = [...rail.children],
      index = buttons.indexOf(event.target);
    if (index < 0) return;
    const next = {
      ArrowDown: index + 1,
      ArrowRight: index + 1,
      ArrowLeft: index - 1,
      ArrowUp: index - 1,
      Home: 0,
      End: buttons.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    buttons[(next + buttons.length) % buttons.length].focus();
  };
  let activeColors = "",
    anomaly = false;
  function update(state, previous) {
    const { manifest, bootstrap: b, status, regionId, panelId } = state;
    if (!b) return;
    if (manifest !== previous.manifest) navigation(manifest.panels);
    const w = status || b.world_state,
      count = status?.recent_error_count ?? b.badges.recent_errors;
    $("#clock").textContent =
      (w.world_time_iso || "").slice(11, 16) + " · " + String(w.tick_count).padStart(3, "0");
    $("#clock").title = "世界时间 · 演化次数";
    $("#debug").hidden = !w.debug_mode;
    for (const btn of rail.children) {
      const p = manifest.panels.find((p) => p.id === btn.dataset.panel);
      if (!p) continue;
      btn.setAttribute("aria-current", p.id === panelId ? "page" : "false");
      btn.textContent = p.title;
      btn.removeAttribute("title");
      if (p.id === "settings" && count > 0) {
        btn.append(el("span", "", "dot"));
        btn.title = `发现 ${count} 条运行报错，开启调试模式可查看与导出`;
        btn.setAttribute("aria-label", p.title + "，" + btn.title);
      } else {
        btn.removeAttribute("aria-label");
        const value = b.badges[p.badge_key];
        if (value > 0 && p.badge_key !== "recent_errors") btn.append(el("span", value, "badge"));
      }
    }
    const region = b.regions.find((r) => r.id === regionId);
    anomaly = b.locations.some((l) => l.region_id === regionId && l.tacet_anomaly);
    $("#wave").setAttribute("aria-label", anomaly ? "无音区异常" : "共鸣平稳");
    const colors = [region?.theme_accent, region?.theme_secondary].map((c, i) =>
      /^#[\da-f]{6}$/i.test(c) ? c : ["#d4af37", "#2fb8a6"][i],
    );
    if (colors.join() !== activeColors) {
      activeColors = colors.join();
      const layer = el("i", ""),
        old = $("#aura").lastElementChild;
      ["--accent", "--secondary"].forEach((k, i) => {
        document.documentElement.style.setProperty(k, colors[i]);
        layer.style.setProperty(k, colors[i]);
      });
      layer.style.opacity = "0";
      $("#aura").append(layer);
      layer.getBoundingClientRect();
      layer.style.opacity = "";
      if (old) {
        old.style.opacity = "0";
        setTimeout(() => old.remove(), 430);
      }
    }
  }
  store.subscribe(update);
  const reduced = matchMedia("(prefers-reduced-motion: reduce)"),
    system = matchMedia("(prefers-color-scheme: dark)");
  let hostRoot,
    override = null;
  const initialTheme = document.documentElement.dataset.theme;
  try {
    if (parent !== window) hostRoot = parent.document.documentElement;
  } catch {
    /* 跨源宿主只能使用页面属性或系统主题 */
  }
  function theme() {
    // 官方沙箱通过 SDK 更新主题；系统配色事件不能把宿主当前主题还原成首屏主题。
    const sdkDark = mock ? undefined : window.AstrBotPluginPage?.getContext?.()?.isDark;
    const host =
      hostRoot?.dataset.theme ||
      (hostRoot?.classList.contains("v-theme--dark")
        ? "dark"
        : hostRoot?.classList.contains("v-theme--light")
          ? "light"
          : initialTheme);
    const preferred = typeof sdkDark === "boolean" ? (sdkDark ? "dark" : "light") : host;
    const value = override ||
      (["dark", "light"].includes(preferred) ? preferred : system.matches ? "dark" : "light");
    document.documentElement.dataset.theme = value;
    store.setState({ theme: value });
  }
  if (hostRoot)
    new MutationObserver(theme).observe(hostRoot, {
      attributes: true,
      attributeFilter: ["data-theme", "class"],
    });
  system.addEventListener("change", theme);
  theme();
  new MutationObserver(() => {
    const value = document.documentElement.dataset.theme;
    if (value !== store.getState().theme) store.setState({ theme: value });
  }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  if (mock) {
    $("#mode").textContent = "连接 AstrBot";
    $("#mode").href = location.pathname;
    $("#theme").hidden = false;
    $("#theme").onclick = () => {
      override = store.getState().theme === "dark" ? "light" : "dark";
      theme();
    };
  }
  const waveContext = $("#wave").getContext("2d");
  let waveColor;
  function draw(time = 0) {
    if (suspended) return;
    const ctx = waveContext;
    ctx.clearRect(0, 0, 160, 36);
    ctx.beginPath();
    ctx.strokeStyle = waveColor[anomaly ? 1 : 0];
    for (let x = 0; x < 160; x++) {
      const y =
        18 +
        Math.sin(x * 0.13 + time * (anomaly ? 0.006 : 0.002)) *
          Math.sin((Math.PI * x) / 160) ** 4 *
          (anomaly ? 15 : 8);
      if (x) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
    }
    ctx.stroke();
    if (!reduced.matches && !document.hidden) frame = requestAnimationFrame(draw);
  }
  function wave() {
    cancelAnimationFrame(frame);
    if (suspended) return;
    const css = getComputedStyle(document.documentElement);
    waveColor = [css.getPropertyValue("--gold"), css.getPropertyValue("--alarm")];
    draw();
  }
  reduced.addEventListener("change", wave);
  document.addEventListener("visibilitychange", wave);
  store.subscribe((s, p) => {
    if (reduced.matches || s.theme !== p.theme) wave();
  });
  wave();
  async function refresh(manual = false) {
    if (suspended || busy || !store.getState().bootstrap) return;
    const id = session;
    busy = true;
    $("#refresh").disabled = true;
    const before = store.getState().bootstrap;
    try {
      const status = await api.apiGet("console/status");
      if (id !== session) return;
      if (before === store.getState().bootstrap) store.setState({ status });
      if (manual) toast("世界状态已刷新");
    } catch (e) {
      if (id === session) toast(e.message);
    } finally {
      if (id === session) {
        busy = false;
        $("#refresh").disabled = false;
      }
    }
  }
  $("#refresh").onclick = () => refresh(true);
  async function start() {
    const id = ++session;
    clearInterval(poll);
    busy = false;
    $("#refresh").disabled = true;
    view.replaceChildren(el("div", "正在同步终端数据…", "skeleton"));
    try {
      const [manifest, bootstrap] = await Promise.all([
        api.apiGet("console/manifest"),
        api.apiGet("console/bootstrap"),
      ]);
      if (id !== session) return;
      store.setState({
        manifest,
        bootstrap,
        status: null,
        regionId:
          bootstrap.locations.find((l) => l.id === bootstrap.world_state.player_location_id)
            ?.region_id || bootstrap.regions[0]?.id,
      });
      const first = [...manifest.panels].sort((a, b) => a.order - b.order)[0];
      if (first) await selectPanel(first);
      else view.replaceChildren(el("p", "当前没有已启用的面板", "card"));
      if (id !== session) return;
      $("#refresh").disabled = false;
      poll = setInterval(() => {
        if (!document.hidden) refresh();
      }, 15000);
    } catch (e) {
      if (id === session)
        fail(view, e.status === "error" ? e.message : "首屏数据无效，请检查插件版本", start);
    }
  }
  window.addEventListener("pagehide", () => {
    suspended = true;
    session++;
    generation++;
    clearInterval(poll);
    clearTimeout(noticeTimer);
    $("#notice").replaceChildren();
    cancelAnimationFrame(frame);
    queue = queue.then(dispose);
  });
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) {
      suspended = false;
      wave();
      start();
    }
  });
  start();
})();
