// 面板只依赖外壳注入的三个接口。所有远端文字均作为文本节点写入。
const levels = ["DEBUG", "INFO", "WARNING", "ERROR"];
const pairs = (values) => values.map((v) => [v, v]);
let dispose;
export function unmount() {
  dispose?.();
  dispose = null;
}
function node(parent, tag, text = "") {
  const n = document.createElement(tag);
  n.textContent = text;
  parent.append(n);
  return n;
}
function field(parent, label, value, type = "string", options = [], min, max) {
  const wrap = node(parent, "label");
  node(wrap, "span", label);
  const n = node(wrap, type === "select" ? "select" : type === "text" ? "textarea" : "input");
  if (type === "select") for (const [v, title] of options) node(n, "option", title).value = v;
  if (n.tagName === "INPUT")
    n.type = { bool: "checkbox", int: "number", float: "number", string: "text" }[type] || type;
  if (n.type === "number") {
    n.step = type === "float" ? "any" : "1";
  }
  if (min != null) n.min = min;
  if (max != null) n.max = max;
  if (type === "bool") n.checked = !!value;
  else n.value = value ?? "";
  return n;
}
function valueOf(n) {
  if (!n.reportValidity()) throw new Error("请检查所选字段的取值范围");
  if (n.type === "checkbox") return n.checked;
  if (n.type === "number") return n.value === "" ? null : n.valueAsNumber;
  return n.value;
}
function download(name, data) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" })
  );
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export function mount(container, { api, store, toast }) {
  unmount();
  const root = node(container, "div");
  root.className = "sol-settings";
  node(
    root,
    "style",
    `
.sol-settings {display:grid;gap:1rem;color:var(--ink);min-width:0;overflow-wrap:anywhere}
.sol-settings section,.sol-settings article {background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:clamp(.85rem,2vw,1.6rem);min-width:0}
.sol-settings section {border-top:2px solid var(--accent)}
.sol-settings h2,.sol-settings h3 {font-family:var(--serif);margin:.3rem 0 .8rem}
.sol-settings h2::before {content:'✧ ';color:var(--gold)}
.sol-settings p,.sol-settings small {color:var(--quiet);line-height:1.6}
.sol-settings label {display:flex;align-items:center;justify-content:space-between;gap:.65rem;min-width:0;padding:.4rem 0}
.sol-settings input,.sol-settings select,.sol-settings textarea {box-sizing:border-box;width:55%;min-width:0;max-width:100%;color:var(--ink);background:var(--sky);border:1px solid var(--line);border-radius:5px;padding:.45rem;font:inherit}
.sol-settings input[type=checkbox] {width:1.25rem;height:1.25rem;accent-color:var(--gold)}
.sol-settings :focus-visible {outline:2px solid var(--gold);outline-offset:2px}
.sol-settings footer {display:flex;flex-wrap:wrap;gap:.45rem;justify-content:flex-end;margin-top:.75rem}
.sol-settings button {border:1px solid var(--line);border-radius:2rem;padding:.45rem .95rem;background:var(--surface);color:var(--ink);font:inherit;cursor:pointer}
.sol-settings footer button:last-child {border-color:var(--gold);box-shadow:inset 0 0 0 3px var(--surface),inset 0 0 0 4px var(--line)}
.sol-settings pre {white-space:pre-wrap;overflow-wrap:anywhere;font-size:.9rem}
.sol-settings details {border-bottom:1px solid var(--line);padding:.5rem 0}
.sol-settings summary {cursor:pointer}
.sol-settings [hidden] {display:none}
@media(max-width:600px){.sol-settings label {flex-wrap:wrap}.sol-settings label>:is(select,textarea,input:not([type=checkbox])) {width:100%}.sol-settings footer button {flex:1 1 auto;min-height:42px}}
`
  );
  const state = () => store.getState(),
    boot = () => state().bootstrap,
    world = () => boot().world_state;
  const debug = () => state().status?.debug_mode ?? world().debug_mode;
  const get = (path, query) => api.apiGet("console/" + path, query);
  const post = (path, body) => api.apiPost("console/" + path, body);
  let alive = true,
    busy = false,
    timer,
    unsubscribe,
    generation = 0,
    logVersion = 0;
  let debugBox, refreshLogs, metrics, debugMetrics, modeButton, tickHint;
  const notice = (text) => {
    if (alive) toast(text);
  };
  function error(e) {
    if (!alive) return;
    notice(e.message || "请求失败，请重试");
    if (e.code === "DEBUG_MODE_REQUIRED") {
      store.setState({
        bootstrap: {
          ...boot(),
          world_state: { ...world(), debug_mode: false, dry_run_mode: false },
        },
        status: state().status && { ...state().status, debug_mode: false },
      });
    }
  }
  // 在第一次 await 之前锁住整个面板，避免双击、交叉写入及保存期间继续改表单。
  function action(parent, title, run) {
    const btn = node(parent, "button", title);
    btn.type = "button";
    btn.onclick = async () => {
      if (busy || !alive || !root.contains(btn)) return;
      busy = true;
      root.inert = true;
      btn.disabled = true;
      try {
        await run();
      } catch (e) {
        error(e);
      } finally {
        busy = false;
        root.inert = false;
        btn.disabled = false;
      }
    };
    return btn;
  }
  function section(title, parent = root) {
    const box = node(parent, "section");
    node(box, "h2", title);
    return box;
  }
  const actions = (box) => node(box, "footer");
  function sync(data) {
    if (!alive) return;
    const patch = { bootstrap: { ...boot(), world_state: data.world_state } };
    if (data.player_profile) patch.bootstrap.player_profile = data.player_profile;
    if (data.enabled_modules)
      patch.manifest = {
        ...state().manifest,
        modules: state().manifest.modules.map((m) => ({
          ...m,
          enabled: data.enabled_modules[m.id] ?? m.enabled,
        })),
      };
    if (state().status)
      patch.status = { ...state().status, debug_mode: data.world_state.debug_mode };
    store.setState(patch);
  }
  async function save(body) {
    sync(await post("settings/save", body));
    notice("设置已保存");
  }
  async function status() {
    const before = boot();
    const result = await get("status");
    if (alive && boot() === before) store.setState({ status: result });
  }
  async function reload() {
    const b = await get("bootstrap");
    if (alive) {
      store.setState({ bootstrap: b, status: null });
      render();
      await status();
    }
  }
  function showMetrics(box) {
    const s = state().status,
      u = s?.llm_usage_today || boot().llm_usage_today,
      w = world();
    box.replaceChildren();
    const counts = (v) =>
      `调用 ${v.call_count} 次 · 输入 ${v.prompt_tokens} / 输出 ${v.completion_tokens} / 总计 ${v.total_tokens} Token`;
    if (u) {
      node(box, "p", `${u.date}（现实 +08:00） · ${counts(u)}`);
      const detail = node(box, "details");
      node(detail, "summary", "按模型用途查看");
      for (const [key, v] of Object.entries(u.by_purpose))
        node(
          detail,
          "p",
          (state().manifest.llm_purposes.find((p) => p.key === key)?.label || key) +
            " · " +
            counts(v)
        );
    }
    node(
      box,
      "p",
      s
        ? `${s.low_power_mode ? "巡航降频中" : "常规心跳"} · 实际墙钟间隔 ${
            s.effective_tick_interval_minutes
          } 分钟${w.clock_mode === "paused" ? " · 世界暂停，常规心跳停调" : ""}`
        : "正在同步心跳状态…"
    );
    node(
      box,
      "small",
      w.low_power_enabled
        ? `连续 ${w.low_power_idle_hours} 小时无活动，以 ${w.low_power_multiplier} 倍间隔巡航，上限 1440 分钟。私聊或显式操作恢复，后台轮询不计活动。`
        : "低功耗巡航已关闭"
    );
  }
  // 按区保存，仅收集发生变化的键；模块设置按注册表的类型、范围和选项生成。
  function editor(box, initial) {
    const fields = [];
    return {
      add(key, label, type, options, min, max, fallback) {
        const value = Object.hasOwn(initial, key) ? initial[key] : fallback;
        const n = field(box, label, value, type, options, min, max);
        const start = n.type === "checkbox" ? n.checked : n.value;
        fields.push({ key, n, start });
        return n;
      },
      read() {
        const patch = {};
        for (const { key, n, start } of fields)
          if ((n.type === "checkbox" ? n.checked : n.value) !== start) patch[key] = valueOf(n);
        return patch;
      },
      accept() {
        for (const f of fields) f.start = f.n.type === "checkbox" ? f.n.checked : f.n.value;
      },
    };
  }
  function settings() {
    const w = world(),
      b = boot(),
      m = state().manifest;
    const clock = section("世界时钟与巡航"),
      c = editor(clock, w);
    node(
      clock,
      "p",
      "现实墙钟（+08:00）管理勿扰、日配额、角色冷却、心跳与闲置反哺。游戏世界日决定日结、私密日记与自动快照。巡航保留世界倍速和暂停状态。"
    );
    const mode = c.add("clock_mode", "时间模式", "select", [
      ["realtime", "现实同步"],
      ["scaled", "倍速"],
      ["paused", "暂停"],
    ]);
    const speed = c.add("speed_multiplier", "世界倍速", "float", [], 1, 48);
    mode.onchange = () => {
      speed.disabled = mode.value === "realtime";
      if (speed.disabled) speed.value = 1;
    };
    mode.onchange();
    c.add("tick_interval_minutes", "基础心跳（分钟）", "int", [], 5, 1440);
    c.add("low_power_enabled", "启用低功耗巡航", "bool");
    c.add("low_power_idle_hours", "巡航闲置阈值（小时）", "int", [], 1);
    c.add("low_power_multiplier", "巡航间隔倍率", "float", [], 1, 48);
    action(actions(clock), "保存时钟", async () => {
      sync(await post("clock", c.read()));
      c.accept();
      notice("时钟已保存");
      await status();
    });
    const daily = section("日常互动"),
      d = editor(daily, w);
    d.add("quiet_hours_start", "勿扰开始", "time");
    d.add("quiet_hours_end", "勿扰结束", "time");
    for (const [key, label, min, max] of [
      ["max_proactive_per_day", "每日主动文字上限", 0, 30],
      ["max_images_per_day", "每日发图上限", 0, 15],
      ["proactive_cooldown_minutes", "角色冷却（分钟）", 5, 1440],
      ["max_unanswered_proactive", "连续未回复上限", 1, 5],
      ["chat_idle_summary_minutes", "闲置反哺（分钟）", 1, 120],
    ])
      d.add(key, label, "int", [], min, max);
    action(actions(daily), "保存互动设置", async () => {
      await save({ world_settings: d.read() });
      d.accept();
    });
    const player = section("玩家身份"),
      p = editor(player, b.player_profile);
    for (const [k, label, t] of [
      ["name", "称呼"],
      ["identity_title", "身份"],
      ["bio", "个人简介", "text"],
      ["appearance_hint", "外观提示"],
      ["notes", "备注", "text"],
    ])
      p.add(k, label, t);
    p.add(
      "home_location_id",
      "家园",
      "select",
      b.locations.map((l) => [l.id, l.name])
    );
    action(actions(player), "保存身份", async () => {
      await save({ player_profile: p.read() });
      p.accept();
    });
    const models = section("模型路由"),
      routes = editor(models, w.model_routes || {});
    for (const purpose of m.llm_purposes)
      routes.add(purpose.key, purpose.label, "select", [
        ["", "跟随 AstrBot 默认"],
        ...b.available_providers.map((v) => [v.id, v.label]),
      ]);
    if (m.llm_purposes.length)
      action(actions(models), "保存模型路由", async () => {
        await save({ world_settings: { model_routes: routes.read() } });
        routes.accept();
      });
    else node(models, "p", "暂无注册用途");
    const mods = section("世界卡带");
    for (const mod of m.modules) {
      const box = node(mods, "article");
      node(box, "h3", mod.name);
      node(box, "p", mod.desc);
      const enabled = field(box, "启用卡带", mod.enabled, "bool");
      const e = editor(box, w.module_settings?.[mod.id] || {});
      for (const f of mod.settings_schema) {
        e.add(
          f.key,
          f.label,
          f.field_type,
          f.options.map((o) => [o.value, o.label]),
          f.min_val,
          f.max_val,
          f.default
        );
        if (f.description) node(box, "small", f.description);
      }
      action(actions(box), "保存卡带", async () => {
        await save({
          enabled_modules: { [mod.id]: enabled.checked },
          module_settings: { [mod.id]: e.read() },
        });
        e.accept();
        if (!alive) return;
        try {
          // 启停可能改变来源、通道或面板声明，以服务端新清单为准。
          const manifest = await get("manifest");
          if (alive) store.setState({ manifest });
        } catch (error) {
          notice(`卡带已保存，控制台配置刷新失败：${error.message}`);
        }
      });
    }
    if (!m.modules.length) node(mods, "p", "暂无注册卡带");
  }
  function bindings() {
    const box = section("VoceChat 绑定向导");
    node(box, "h3", "① 准备独立 Bot");
    node(box, "p", "在 VoceChat 创建专用 Bot，保管 UID 与 API Key。");
    node(box, "h3", "② 配置收信平台");
    node(
      box,
      "p",
      "在 AstrBot 为该 Bot 建独立平台。容器收信回调可指向 <DOCKER_BRIDGE_IP>:8081；发信使用共享的 VoceChat 服务地址。"
    );
    node(box, "h3", "③ 选择角色与已有会话");
    const chars = boot().characters;
    if (!chars.length) {
      node(box, "p", "暂无可绑定角色");
      return;
    }
    const sel = field(
      box,
      "绑定角色",
      chars[0].id,
      "select",
      chars.map((c) => [c.id, c.name])
    );
    const list = node(box, "div");
    let readers;
    function row(binding) {
      const el = node(list, "article");
      node(el, "h3", binding.channel_type);
      const en = field(el, "启用绑定", binding.enabled, "bool"),
        primary = field(el, "主绑定", binding.is_primary, "bool");
      const uid = field(el, "Bot UID", binding.bot_uid, "int");
      const key = field(el, "API Key（已配置可留空保留）", "", "password");
      key.autocomplete = "new-password";
      const target = field(el, "目标用户 ID", binding.target_id);
      const opts = boot()
        .available_sessions.filter((s) => s.channel_type === binding.channel_type)
        .map((s) => [
          s.session_umo,
          s.label + (s.bound_character_id ? `（${s.bound_character_id} 已绑定）` : ""),
        ]);
      if (binding.bound_session_umo && !opts.some((o) => o[0] === binding.bound_session_umo))
        opts.push([binding.bound_session_umo, binding.bound_session_umo]);
      const session = field(el, "AstrBot 会话", binding.bound_session_umo || "", "select", [
        ["", "尚未绑定"],
        ...opts,
      ]);
      const persona = field(el, "对话人设", binding.persona_mode || "takeover", "select", [
        ["takeover", "全权接管人设并兼容长期记忆"],
        ["append", "仅追加世界状态卡"],
      ]);
      // 掩码交回后端按稳定身份匹配；绝不依据数组下标复用凭据。
      readers.set(el, () => ({
        ...binding,
        enabled: en.checked,
        is_primary: primary.checked,
        bot_uid: valueOf(uid),
        api_key: key.value || (binding.api_key ? "***已配置***" : ""),
        target_id: target.value,
        bound_session_umo: session.value,
        persona_mode: persona.value,
      }));
      action(actions(el), "移除此绑定", () => {
        readers.delete(el);
        el.remove();
      });
    }
    function load() {
      readers = new Map();
      list.replaceChildren();
      for (const b of boot().characters.find((c) => c.id === sel.value)?.channel_bindings || [])
        row(b);
    }
    sel.onchange = load;
    load();
    const bar = actions(box);
    action(bar, "添加绑定", () => row({ channel_type: "vocechat_dm", enabled: true }));
    action(bar, "保存角色绑定", async () => {
      const items = Array.from(readers.values(), (read) => read());
      if (items.filter((b) => b.enabled && b.is_primary).length > 1)
        throw new Error("每个角色最多启用一个主绑定");
      const { character } = await post("mod/world_packs/character/save", {
        id: sel.value,
        channel_bindings: items,
      });
      if (!alive) return;
      const characters = boot().characters.map((c) => (c.id === character.id ? character : c));
      // 保存返回的是完整角色，用启用绑定重算占用提示，避免下次选择看到旧角色。
      const available_sessions = boot().available_sessions.map((session) => {
        const owner = characters.find((c) =>
          c.channel_bindings.some(
            (binding) =>
              binding.enabled &&
              binding.channel_type === session.channel_type &&
              binding.bound_session_umo === session.session_umo
          )
        );
        return { ...session, bound_character_id: owner?.id ?? null };
      });
      store.setState({ bootstrap: { ...boot(), characters, available_sessions } });
      load();
      notice("角色绑定已保存");
    });
  }
  function snapshots() {
    const box = section("时光机");
    node(box, "p", "每日自动快照保留最近 14 份。手动快照永久保留，可按需删除。");
    const label = field(box, "手动快照名称", ""),
      list = node(box, "div");
    let version = 0;
    async function refresh() {
      const id = ++version;
      const { items } = await get("snapshots");
      if (!alive || !box.isConnected || id !== version) return;
      list.replaceChildren();
      if (!items.length) node(list, "p", "暂无快照");
      for (const s of items) {
        const row = node(list, "article");
        node(row, "h3", s.label);
        node(
          row,
          "p",
          `${s.is_auto ? "每日自动" : "手动存档"} · ${s.created_at_iso} · 世界 ${
            s.world_time_iso
          } · 第 ${s.tick_count} 次演化`
        );
        const bar = actions(row);
        action(bar, "读档", async () => {
          if (
            !confirm(
              "创建安全备份并读档？只回滚剧情，保留模型设置、演练模式、Bot 密钥、已上传底图与头像及已送达记录。"
            )
          )
            return;
          const r = await post("snapshots/restore", { snapshot_id: s.id });
          notice(["读档成功，安全备份 " + r.backup_id, ...(r.warnings || [])].join(" · "));
          await reload();
        });
        if (!s.is_auto)
          action(bar, "删除快照", async () => {
            if (!confirm(`删除快照「${s.label}」？`)) return;
            await post("snapshots/delete", { snapshot_id: s.id });
            notice("快照已删除");
            await refresh();
          });
      }
    }
    const bar = actions(box);
    action(bar, "刷新快照", refresh);
    action(bar, "导出内容包", async () => {
      const r = await get("mod/world_packs/export");
      if (alive) download("世界内容包.json", r);
    });
    action(bar, "创建快照", async () => {
      if (!label.value.trim()) throw new Error("请输入快照名称");
      await post("snapshots/create", { label: label.value.trim() });
      label.value = "";
      notice("快照已创建");
      await refresh();
    });
    refresh().catch(error);
  }
  function tick(bar, title, body, result) {
    action(bar, title, async () => {
      const r = await post("mod/director/tick", body);
      if (alive && result.isConnected)
        result.textContent =
          (r.preview_only ? "演练预览 · 未提交" : `已推进至第 ${r.tick_count} 次演化`) +
          (r.event ? "\n" + (r.event.title || r.event.summary || "") : "");
      if (r.preview_only) return;
      const previous = boot();
      const bootstrap = await get("bootstrap");
      if (boot() === previous) store.setState({ bootstrap, status: null });
      if (alive) await status();
    });
  }
  function controls() {
    const box = section("世界控制");
    tickHint = node(box, "p");
    const output = node(box, "output");
    const bar = actions(box);
    modeButton = action(bar, "", () => save({ world_settings: { debug_mode: !debug() } }));
    tick(bar, "推进一次演化", {}, output);
    debugBox = node(root, "div");
  }
  function developer() {
    const epoch = ++generation;
    clearInterval(timer);
    refreshLogs = null;
    debugMetrics = null;
    debugBox.replaceChildren();
    if (!debug()) return;
    const current = () => alive && epoch === generation;
    const box = section("开发者调试工具箱", debugBox);
    debugMetrics = node(box, "div");
    showMetrics(debugMetrics);
    const w = world(),
      dry = field(box, "全局演练", w.dry_run_mode, "bool"),
      level = field(box, "记录日志级别", w.log_level, "select", pairs(levels));
    action(actions(box), "保存调试设置", () =>
      save({ world_settings: { dry_run_mode: dry.checked, log_level: level.value } })
    );
    node(box, "p", "演练可能消耗上游模型额度，不外发消息、不落盘。");
    const output = node(box, "pre"),
      bar = actions(box);
    tick(bar, "强制主动", { force_proactive: true }, output);
    tick(bar, "演练预览", { dry_run: true }, output);
    action(bar, "重置序幕", async () => {
      if (confirm("重置序幕标记？保留历史，也不会重发。")) {
        await post("mod/director/prologue", { action: "reset" });
        notice("序幕标记已重置");
      }
    });
    const chars = boot().characters,
      purposes = state().manifest.llm_purposes;
    const character = field(
      box,
      "探测角色",
      chars[0]?.id,
      "select",
      chars.map((c) => [c.id, c.name])
    );
    const index = field(box, "绑定索引（留空自动选择）", "", "int", [], 0),
      handshake = field(box, "发送握手消息", false, "bool");
    const purpose = field(
      box,
      "探测用途",
      purposes[0]?.key,
      "select",
      purposes.map((p) => [p.key, p.label])
    );
    const report = node(box, "div"),
      probeBar = actions(box);
    async function probe(path, body) {
      const r = await post("debug/" + path + "/test", body);
      if (!current()) return;
      report.replaceChildren();
      node(
        report,
        "p",
        `${r.ok ? "探测通过" : "探测未通过"} · ${r.latency_ms} ms · ${r.detail_zh}`
      );
      if (r.provider_id) node(report, "p", r.provider_id);
      if (r.sample_preview) node(report, "pre", r.sample_preview);
      if (r.usage) {
        const d = node(report, "details");
        node(d, "summary", "模型用量");
        node(d, "pre", JSON.stringify(r.usage, null, 2));
      }
    }
    if (chars.length)
      action(probeBar, "探测通道", () =>
        probe("channel", {
          character_id: character.value,
          ...(index.value ? { binding_index: valueOf(index) } : {}),
          send_handshake: handshake.checked,
        })
      );
    if (purposes.length)
      action(probeBar, "探测模型 JSON", () => probe("llm", { purpose: purpose.value }));
    const logs = section("实时运行日志台", debugBox),
      filters = {};
    filters.level = field(logs, "日志级别", "", "select", [["", "全部级别"], ...pairs(levels)]);
    for (const [key, label] of [
      ["module", "卡带 ID"],
      ["keyword", "关键词"],
      ["trace_id", "链路 ID"],
    ])
      filters[key] = field(logs, label, "");
    filters.limit = field(logs, "显示条数", 100, "int", [], 1, 500);
    const info = node(logs, "p"),
      list = node(logs, "div"),
      detail = node(logs, "div"),
      tools = actions(logs);
    // 每次查询获取序号。关闭模式或切换筛选后，旧响应不能覆盖当前视图。
    let query = { limit: 100 },
      pending = 0;
    async function readLogs() {
      const sequence = ++logVersion;
      pending++;
      try {
        const r = await get("debug/logs", query);
        if (!current() || sequence !== logVersion) return;
        info.textContent = `近 24 小时报错 ${r.recent_error_count} 条 · 当前文件 ${r.log_file_size_bytes} 字节`;
        if (state().status && state().status.recent_error_count !== r.recent_error_count)
          store.setState({
            status: { ...state().status, recent_error_count: r.recent_error_count },
          });
        list.replaceChildren();
        if (!r.items.length) node(list, "p", "没有匹配的日志");
        for (const l of r.items) {
          const line = node(list, "details");
          node(line, "summary", `${l.level} · ${l.ts_iso} · ${l.module} · ${l.message}`);
          node(
            line,
            "pre",
            [l.event, JSON.stringify(l.detail, null, 2), l.traceback].filter(Boolean).join("\n")
          );
          if (l.trace_id)
            action(line, "查看同链路", async () => {
              const r = await get("debug/logs", { trace_id: l.trace_id, limit: 500 });
              if (current()) {
                detail.replaceChildren();
                node(detail, "h3", l.trace_id);
                node(detail, "pre", JSON.stringify(r.items, null, 2));
              }
            });
        }
      } finally {
        pending--;
      }
    }
    refreshLogs = readLogs;
    action(tools, "应用筛选", async () => {
      query = Object.fromEntries(
        Object.entries(filters)
          .map(([k, n]) => [k, valueOf(n)])
          .filter(([, v]) => v !== "" && v != null)
      );
      detail.replaceChildren();
      await readLogs();
    });
    action(tools, "复制最近报错", async () => {
      const r = await get("debug/logs/export");
      if (current()) {
        const rows = r.error_summary.recent_errors;
        if (!rows.length) return notice("近 24 小时暂无报错");
        await navigator.clipboard.writeText(JSON.stringify(rows, null, 2));
        notice("最近报错已复制");
      }
    });
    action(tools, "导出脱敏排障包", async () => {
      const r = await get("debug/logs/export");
      if (current()) download("脱敏排障包.json", r);
    });
    for (const archive of [false, true])
      action(tools, archive ? "归档并清空" : "清空视图", async () => {
        if (
          !confirm(
            archive
              ? "归档当前日志文件并新开日志，清空活动视图？"
              : "清空活动视图？保留磁盘历史，已清项目不会回灌。"
          )
        )
          return;
        const r = await post("debug/logs/clear", { archive });
        if (!current()) return;
        detail.replaceChildren();
        notice(
          `已清空 ${r.cleared_count} 条` +
            (r.archived_file ? " · " + r.archived_file.split(/[\\/]/).pop() : "")
        );
        await readLogs();
      });
    readLogs().catch((e) => {
      if (current()) error(e);
    });
    timer = setInterval(() => {
      if (!document.hidden && !busy && !pending)
        readLogs().catch((e) => {
          if (current()) error(e);
        });
    }, 10000);
  }
  function update() {
    showMetrics(metrics);
    modeButton.textContent = debug() ? "关闭开发者模式" : "开启开发者模式";
    tickHint.textContent =
      debug() && world().dry_run_mode
        ? "全局演练已启用，本次推进仅返回预览。"
        : "按当前世界状态推进一次演化。";
    if (debug() !== !!refreshLogs) developer();
    else if (debugMetrics) showMetrics(debugMetrics);
  }
  function render() {
    root.replaceChildren(root.firstChild);
    node(root, "h1", "设置中心");
    metrics = section("今日模型用量").appendChild(document.createElement("div"));
    controls();
    developer();
    settings();
    bindings();
    snapshots();
    update();
  }
  dispose = () => {
    alive = false;
    generation++;
    clearInterval(timer);
    unsubscribe?.();
    root.remove();
  };
  render();
  unsubscribe = store.subscribe((s, p) => {
    if (s.status !== p.status || s.bootstrap !== p.bootstrap) update();
  });
  if (!state().status) void status().catch(error);
}
