// Only loaded by the explicit offline entry. All mutations live in this page's session.
const resources = new URL("../mock/", import.meta.url);
const registry = [
  ["world_packs", "世界内容包"],
  ["director", "世界导演"],
  ["chat_bridge", "会话桥"],
  ["content_compiler", "内容编译"],
  ["proactive", "主动联系"],
  ["visual_nai", "场景生图"],
];
const panels = [
  ["map", "交互地图", "map", ""],
  ["chronicle", "世界编年史", "book", ""],
  ["characters", "角色档案", "user", "pending_todos"],
  ["compiler", "内容编译器", "edit", "pending_drafts"],
  ["settings", "设置中心", "settings", "recent_errors"],
].map(([id, title, icon, badge_key], i) => ({
  id,
  title,
  icon,
  badge_key,
  order: 10 * (i + 1),
  module_js: `./js/panels/${id}.js`,
}));
function fail(code, message, status = 400) {
  throw { response: { status, data: { status: "error", code, message } } };
}
function find(rows, id) {
  return rows.find((row) => row.id === id) ?? fail("NOT_FOUND", "未找到指定记录", 404);
}
function page(rows, query) {
  const number = Math.max(1, Number(query.page) || 1),
    size = Math.max(1, Number(query.page_size) || 20);
  return {
    items: rows.slice((number - 1) * size, number * size),
    total: rows.length,
    page: number,
    page_size: size,
  };
}
function matches(row, query, keys) {
  return keys.every((key) => !query[key] || row[key] === query[key]);
}
const now = () => new Date().toISOString();
const wallDate = () => new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
const uid = () => crypto.randomUUID();
const characterDefaults = () => ({
  title: "",
  mood: "calm",
  mood_score: 60,
  energy: 80,
  resonance_stability: 85,
  active_tier: "resident",
  current_location_id: "jinzhou_safehouse",
  channel_bindings: [],
  locked_fields: [],
  visual: {},
  ext: {},
});
export async function createBridge() {
  // launch.json packages the two regions, six dossiers, directed relations, player and arc from world_packs.
  const response = await fetch(new URL("launch.json", resources));
  if (!response.ok) throw Error("首发数据读取失败");
  const { regions, characters, relations, arc, profile } = await response.json();
  for (const region of regions) {
    region.background_image_url = new URL(`${region.id}.webp`, resources).href;
    region.locations = region.locations.map((l) => ({
      locked_fields: [],
      danger_level: 0,
      current_weather: null,
      tacet_anomaly: false,
      ...l,
    }));
  }
  const world = {
    schema_version: "2.0",
    world_time_iso: "2026-12-02T19:08:00+08:00",
    tick_count: 42,
    player_location_id: profile.home_location_id,
    clock_mode: "realtime",
    speed_multiplier: 1,
    tick_interval_minutes: 90,
    low_power_enabled: true,
    low_power_idle_hours: 48,
    low_power_multiplier: 3,
    global_weather: "clear",
    prologue_completed: false,
    debug_mode: false,
    dry_run_mode: false,
    log_level: "INFO",
    quiet_hours_start: "01:00",
    quiet_hours_end: "08:30",
    max_proactive_per_day: 4,
    max_images_per_day: 2,
    proactive_cooldown_minutes: 120,
    max_unanswered_proactive: 2,
    chat_idle_summary_minutes: 10,
    model_routes: { director: "", actor: "", compiler: "" },
    module_settings: {},
    enabled_modules: Object.fromEntries(registry.map(([id]) => ["mod_" + id, true])),
  };
  let story = {
    regions,
    characters: characters.map((c) => ({ ...characterDefaults(), ...c })),
    relations: relations.items,
    active_arcs: [arc],
    events: [],
    todos: [],
    drafts: [],
    diaries: [],
    drops: [],
  };
  const locations = () => story.regions.flatMap((r) => r.locations);
  const at = (id) => find(locations(), id);
  const event = (c, tick, loc = at(c.current_location_id)) => ({
    id: `event-${tick}`,
    tick_id: tick,
    world_time_iso: world.world_time_iso,
    region_id: loc.region_id,
    location_id: loc.id,
    participants: [c.id],
    category: "巡行",
    title: `${loc.name} · ${c.name}`,
    summary: c.current_activity,
    scene_mode: "in_person",
    dialogues: [{ speaker_id: c.id, speaker_name: c.name, action: "停下脚步", dialogue: c.short_term_goal }],
    is_milestone: tick % 7 === 0,
    is_public: true,
    planned_moves: [],
    state_changes: {},
  });
  const records = [];
  for (let i = 0; i < 42; i++) {
    const c = characters[i % characters.length],
      e = event(
        c,
        world.tick_count - i,
        i % 7 === 0 ? at("black_shores_station") : at(c.current_location_id),
      );
    if (i % 7 === 0) {
      e.scene_mode = "remote";
      e.category = "终端联络";
    }
    if (i === 0) {
      const companion = characters[3];
      e.participants.push(companion.id);
      e.dialogues = [
        {
          speaker_id: c.id,
          speaker_name: c.name,
          action: "接通终端",
          dialogue: "这里是临时发信端。能读到这条消息吗？",
        },
        {
          speaker_id: companion.id,
          speaker_name: companion.name,
          action: "低头核对",
          dialogue: "文字完整。最后一段信号有些延迟。",
        },
        {
          speaker_id: c.id,
          speaker_name: c.name,
          action: "记下时间",
          dialogue: "请保留接收时间，我们下一轮再核对。",
        },
        { speaker_id: companion.id, speaker_name: companion.name, action: "合上记录本", dialogue: "收到。" },
      ];
    }
    story.events.push(e);
    records.push({
      id: i + 1,
      character_id: c.id,
      event_id: e.id,
      kind: i % 2 ? "image" : "text",
      status: i < 2 ? "sent" : "skipped",
      reason: i < 2 ? "已送达" : "处于冷却时段",
      summary: c.current_activity,
      wall_date: wallDate(),
      sent_at_iso: now(),
      scene_hint_preview: c.visual.signature_traits,
      fallback_reason: "",
      is_dry_run: false,
      answered: false,
    });
  }
  for (const c of characters) {
    story.todos.push({
      id: `meet-${c.id}`,
      character_id: c.id,
      content: c.short_term_goal,
      status: "pending",
      due_hint: "黄昏",
      created_at: now(),
    });
    for (const [i, period] of ["evening", "morning"].entries())
      story.diaries.push({
        id: `${c.id}-${period}`,
        character_id: c.id,
        world_date: `2026-12-0${2 - i}`,
        title: period === "evening" ? "晚间手记" : "晨间手记",
        content: c.schedule_hints[period],
        hidden_emotion: c.short_term_goal,
      });
  }
  const assets = new Map(),
    snapshots = new Map(),
    archives = new Map();
  const logs = [
    {
      ts_iso: now(),
      level: "ERROR",
      module: "mod_proactive",
      event: "channel.timeout",
      trace_id: "offline",
      message: "离线样例：通道握手超时",
      detail: {},
      traceback: "",
    },
  ];
  const errors = () => logs.filter((l) => l.level === "ERROR").length;
  const usage = {
    date: wallDate(),
    call_count: 0,
    prompt_tokens: 0,
    completion_tokens: 0,
    total_tokens: 0,
    by_purpose: {},
  };
  const sources = [
    ["video_text", "视频文稿", "text"],
    ["wiki_url", "Wiki 网页", "url"],
    ["tavily_search", "Tavily 搜索", "query"],
  ];
  const manifest = () => ({
    contract_version: "2.0",
    panels,
    modules: registry.map(([id, name]) => ({
      id: "mod_" + id,
      route_namespace: id,
      name,
      desc: name + "离线预览",
      enabled: world.enabled_modules["mod_" + id],
      settings_schema:
        id === "director"
          ? [{ key: "scene_style", label: "场景风格", field_type: "string", default: "纪实", options: [] }]
          : [],
    })),
    channels: [
      {
        channel_type: "vocechat_dm",
        label: "VoceChat 私聊",
        desc: "离线私聊",
        enabled: true,
        supports_image: true,
      },
    ],
    media_providers: [
      {
        provider_id: "visual_nai",
        label: "场景生图",
        desc: "离线图片记录",
        enabled: world.enabled_modules.mod_visual_nai,
        media_types: ["image"],
      },
    ],
    content_sources: sources.map(([source_type, label, input_kind]) => ({
      source_type,
      label,
      desc: label,
      input_kind,
      enabled: world.enabled_modules.mod_content_compiler,
    })),
    llm_purposes: [
      ["director", "世界导演"],
      ["actor", "角色演绎"],
      ["compiler", "内容编译"],
    ].map(([key, label]) => ({ key, label, desc: label })),
  });
  const sessions = () =>
    ["preview:FriendMessage:1", "preview:FriendMessage:2"].map((session_umo, i) => ({
      session_umo,
      channel_type: "vocechat_dm",
      label: `离线会话 ${i + 1}`,
      bound_character_id:
        story.characters.find((c) =>
          c.channel_bindings.some((b) => b.enabled && b.bound_session_umo === session_umo),
        )?.id || "",
    }));
  const bootstrap = () => ({
    world_state: world,
    player_profile: profile,
    regions: story.regions,
    locations: locations(),
    characters: story.characters,
    relations: story.relations,
    active_arcs: story.active_arcs,
    pending_todos: story.todos.filter((t) => t.status === "pending"),
    badges: {
      pending_todos: story.todos.filter((t) => t.status === "pending").length,
      pending_drafts: story.drafts.filter((d) => d.status === "pending").length,
      recent_errors: errors(),
    },
    available_providers: [{ id: "offline", label: "离线模型" }],
    available_sessions: sessions(),
    llm_usage_today: usage,
  });
  function quota() {
    const sent = records.filter((r) => r.wall_date === wallDate() && r.status === "sent");
    const time = new Date(Date.now() + 8 * 3600000).toISOString().slice(11, 16),
      start = world.quiet_hours_start,
      end = world.quiet_hours_end;
    return {
      quiet_hours_active: start > end ? time >= start || time < end : time >= start && time < end,
      text_used: sent.filter((r) => r.kind === "text").length,
      text_limit: world.max_proactive_per_day,
      image_used: sent.filter((r) => r.kind === "image").length,
      image_limit: world.max_images_per_day,
      characters: story.characters
        .filter((c) => c.active_tier === "main" && c.channel_bindings.some((b) => b.enabled))
        .map((c) => {
          const history = records.filter(
            (r) => r.character_id === c.id && r.status === "sent" && !r.is_dry_run,
          );
          const answered = history.findIndex((r) => r.answered),
            unanswered = answered < 0 ? history.length : answered;
          const cooldownEnd = history.length
            ? Date.parse(history[0].sent_at_iso) + world.proactive_cooldown_minutes * 60000
            : 0;
          let earliest = Math.max(Date.now(), cooldownEnd);
          if (sent.filter((r) => r.kind === "text").length >= world.max_proactive_per_day)
            earliest = Math.max(earliest, Date.parse(wallDate() + "T00:00:00+08:00") + 86400000);
          const local = new Date(earliest + 8 * 3600000).toISOString(),
            hour = local.slice(11, 16);
          if (start > end ? hour >= start || hour < end : hour >= start && hour < end)
            earliest =
              Date.parse(local.slice(0, 10) + "T" + end + ":00+08:00") +
              (start > end && hour >= start ? 86400000 : 0);
          return {
            character_id: c.id,
            consecutive_unreplied: unanswered,
            unreplied_limit: world.max_unanswered_proactive,
            cooldown_remaining_minutes: Math.max(0, Math.ceil((cooldownEnd - Date.now()) / 60000)),
            next_allowed_at_iso:
              unanswered >= world.max_unanswered_proactive || !world.max_proactive_per_day
                ? null
                : new Date(earliest).toISOString(),
          };
        }),
    };
  }
  const logPage = (q, rows) =>
    page(
      rows.filter((r) => matches(r, q, ["character_id", "status", "wall_date"])),
      q,
    );
  let lastActivity = Date.now();
  const markActivity = () => { lastActivity = Date.now(); };
  const get = {
    manifest,
    bootstrap,
    status: () => {
      const lowPower = world.low_power_enabled && Date.now() - lastActivity >= world.low_power_idle_hours * 3600000;
      return {
        ...world,
        tick_running: scheduleBusy,
        low_power_mode: lowPower,
        effective_tick_interval_minutes: lowPower
          ? Math.min(1440, Math.ceil(world.tick_interval_minutes * world.low_power_multiplier))
          : world.tick_interval_minutes,
        latest_event_id: story.events[0]?.id,
        today_proactive_count: quota().text_used,
        today_image_count: quota().image_used,
        recent_error_count: errors(),
        llm_usage_today: usage,
      };
    },
    "mod/director/events": (q) => {
      const result = page(
        story.events.filter(
          (e) =>
            matches(e, q, ["region_id", "category", "location_id"]) &&
            (!q.character_id || e.participants.includes(q.character_id)) &&
            (!q.milestone_only || q.milestone_only === "false" || e.is_milestone),
        ),
        q,
      );
      if (world.debug_mode)
        result.items = result.items.map((e) => ({ ...e, trace: { trace_id: e.id, source: "offline" } }));
      return result;
    },
    "mod/proactive/logs": (q) => logPage(q, records),
    "mod/visual_nai/logs": (q) =>
      logPage(
        q,
        records.filter((r) => r.kind === "image"),
      ),
    "mod/proactive/quota": quota,
    "mod/chat_bridge/todos": (q) =>
      page(
        story.todos.filter((t) => matches(t, q, ["status", "character_id"])),
        { ...q, page_size: story.todos.length || 1 },
      ),
    "mod/director/diaries": (q) =>
      page(
        story.diaries.filter((d) => matches(d, q, ["character_id"])),
        q,
      ),
    "mod/content_compiler/drafts": (q) =>
      page(
        story.drafts.filter((d) => matches(d, q, ["status"])),
        q,
      ),
    "assets/get": (q) => assets.get(q.name) ?? fail("ASSET_NOT_FOUND", "未找到素材", 404),
    "mod/world_packs/export": () => ({
      schema_version: "2.0",
      regions: story.regions,
      characters: story.characters.map((c) => ({ ...c, channel_bindings: [] })),
      locations: locations(),
      relations: story.relations,
      story_arcs: story.active_arcs,
      player_profile: profile,
      exported_at_iso: now(),
    }),
    snapshots: () => ({ items: Array.from(snapshots.values(), (s) => s.meta).reverse() }),
    "debug/logs": (q) => ({
      items: logs
        .filter(
          (l) =>
            matches(l, q, ["level", "module", "trace_id"]) &&
            (!q.keyword || JSON.stringify(l).includes(q.keyword)),
        )
        .slice(0, q.limit || 100),
      recent_error_count: errors(),
      log_file_size_bytes: new Blob(logs.map((l) => JSON.stringify(l))).size,
    }),
    "debug/logs/export": () => ({
      logs,
      archived_files: [...archives.keys()],
      error_summary: { recent_errors: logs.filter((l) => l.level === "ERROR") },
    }),
  };
  let scheduleBusy = false;
  let wallCheckpoint = Date.now();
  const localTime = (millis) => new Date(millis + 8 * 3600000).toISOString().replace("Z", "+08:00");
  function snapshot(label, auto = false) {
    const meta = {
      id: uid(),
      label,
      is_auto: auto,
      created_at_iso: now(),
      world_time_iso: world.world_time_iso,
      tick_count: world.tick_count,
    };
    const timeline = Object.fromEntries(
      ["world_time_iso", "clock_mode", "speed_multiplier", "tick_count", "player_location_id", "prologue_completed", "global_weather"].map(
        (k) => [k, world[k]],
      ),
    );
    const { drafts, drops, ...tables } = story;
    const payload = JSON.stringify(tables, (key, value) => key === "channel_bindings" ? undefined : value);
    snapshots.set(meta.id, { meta, timeline, story: payload });
    if (auto) {
      const daily = [...snapshots.values()].filter((s) => s.meta.is_auto);
      for (const s of daily.slice(0, -14)) snapshots.delete(s.meta.id);
    }
    return meta;
  }
  // 以八小时一轮重放离线样例的历史，在跨日轮提交后建立可实际恢复的日结档。
  const launchTime = Date.parse(world.world_time_iso);
  const history = story.events.splice(0).reverse();
  let previousDay = localTime(launchTime - history.length * 8 * 3600000).slice(0, 10);
  for (const e of history) {
    world.tick_count = e.tick_id;
    world.world_time_iso = localTime(launchTime - (history.length - e.tick_id) * 8 * 3600000);
    e.world_time_iso = world.world_time_iso;
    story.events.unshift(e);
    const day = world.world_time_iso.slice(0, 10);
    if (day !== previousDay) snapshot(`${previousDay} 日结`, true);
    previousDay = day;
  }
  function compile(p) {
    const id = "preview-" + uid(),
      text = p.query_or_url_or_text.trim(),
      title = text.slice(0, 32);
    const payloads = {
      region: { id, name: title, description: text, locations: [] },
      character: { id, name: title, personality: text, visual: { danbooru_name_hint: title } },
      story_arc: {
        id,
        title,
        premise: text,
        status: "active",
        progress: 0,
        involved_characters: [],
        current_beat: text,
        next_foreshadowing: "",
      },
    };
    const payload = payloads[p.draft_type] ?? fail("INVALID_DRAFT", "未知草案类型");
    const draft = {
      id: uid(),
      target_id: id,
      draft_type: p.draft_type,
      source_type: p.source_type,
      source_summary: text,
      payload,
      status: "pending",
      warnings: [],
      created_at_iso: now(),
      updated_at_iso: now(),
    };
    story.drafts.unshift(draft);
    return {
      draft,
      diff: Object.entries(payload).map(([key, after]) => ({
        op: "add",
        path: "/" + key,
        after,
        locked: false,
      })),
    };
  }
  compile({ draft_type: "region", source_type: "video_text", query_or_url_or_text: "沿岸补给站" });
  function pending(id) {
    const d = find(story.drafts, id);
    if (d.status !== "pending") fail("DRAFT_ALREADY_REVIEWED", "该草案已审批", 409);
    return d;
  }
  function settings(p) {
    const patch = p.world_settings || {},
      routes = { ...world.model_routes, ...patch.model_routes };
    Object.assign(world, patch, { model_routes: routes });
    if (!world.debug_mode) world.dry_run_mode = false;
    Object.assign(profile, p.player_profile);
    Object.assign(world.enabled_modules, p.enabled_modules);
    for (const [id, values] of Object.entries(p.module_settings || {}))
      world.module_settings[id] = { ...world.module_settings[id], ...values };
    if (Object.keys(patch).length || Object.keys(p.player_profile || {}).length ||
        Object.keys(p.enabled_modules || {}).length || Object.keys(p.module_settings || {}).length) markActivity();
    return {
      world_state: world,
      player_profile: profile,
      enabled_modules: world.enabled_modules,
      module_settings: world.module_settings,
    };
  }
  const post = {
    "settings/save": settings,
    clock: (p) => settings({ world_settings: p }),
    "mod/world_packs/location/save": (p) => {
      const edits = p.locations || [p];
      const rows = edits.map((l) => {
        const row = at(l.id);
        for (const key of ["x", "y"])
          if (key in l && (!Number.isFinite(l[key]) || l[key] < 0 || l[key] > 100))
            fail("INVALID_LOCATION", "坐标超出范围");
        return row;
      });
      return { locations: rows.map((row, i) => Object.assign(row, edits[i])) };
    },
    "mod/world_packs/region/save": (p) => ({ region: Object.assign(find(story.regions, p.id), p) }),
    "assets/upload": async (p) => {
      const extension = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif" }[
        p.mime_type
      ];
      if (!extension || !p.data_base64 || p.data_base64.length > 6990508)
        fail("INVALID_ASSET", "图片格式或大小无效");
      let bytes;
      try {
        bytes = Uint8Array.from(atob(p.data_base64), (c) => c.charCodeAt(0));
      } catch {
        fail("INVALID_ASSET", "图片数据无效");
      }
      if (bytes.length > 5 * 1024 * 1024) fail("INVALID_ASSET", "图片超过大小限制");
      try {
        const bitmap = await createImageBitmap(new Blob([bytes], { type: p.mime_type }));
        bitmap.close();
      } catch {
        fail("INVALID_ASSET", "图片解码失败");
      }
      const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
      const content_hash = Array.from(digest, (b) => b.toString(16).padStart(2, "0")).join(""),
        filename = content_hash.slice(0, 16) + "." + extension;
      const info = {
        asset_name: filename,
        filename,
        content_hash,
        size_bytes: bytes.length,
        mime_type: p.mime_type,
        asset_url: "asset://" + filename,
      };
      assets.set(filename, { ...info, data_url: `data:${p.mime_type};base64,${p.data_base64}` });
      return info;
    },
    "player/move": (p) => {
      world.player_location_id = at(p.location_id).id;
      markActivity();
      return {
        world_state: world,
        present_characters: story.characters.filter(
          (c) => c.current_location_id === p.location_id && c.active_tier !== "dormant",
        ),
      };
    },
    "mod/director/god_drop": (p) => {
      at(p.location_id);
      const drop = { ...p, id: uid() };
      story.drops.push(drop);
      markActivity();
      return { queued_id: drop.id, triggered: false };
    },
    "mod/director/tick": (p) => {
      if ((p.dry_run || p.force_proactive) && !world.debug_mode)
        fail("DEBUG_MODE_REQUIRED", "请开启调试模式", 403);
      const dry = !!(world.dry_run_mode || p.dry_run),
        drop = story.drops[0];
      const e = event(
        story.characters[world.tick_count % story.characters.length],
        world.tick_count + 1,
        at(drop?.location_id || world.player_location_id),
      );
      if (drop) Object.assign(e, { title: drop.title, summary: drop.description, category: "空投" });
      const wall = Math.max(Date.now(), wallCheckpoint);
      const speed = world.clock_mode === "scaled" ? world.speed_multiplier : Number(world.clock_mode !== "paused");
      const previousDay = world.world_time_iso.slice(0, 10);
      e.world_time_iso = localTime(Date.parse(world.world_time_iso) + (wall - wallCheckpoint) * speed);
      if (!dry) {
        markActivity();
        wallCheckpoint = wall;
        world.world_time_iso = e.world_time_iso;
        world.tick_count++;
        story.events.unshift(e);
        if (drop) story.drops.shift();
        if (p.force_proactive)
          records.unshift({
            id: uid(),
            event_id: e.id,
            character_id: e.participants[0],
            kind: "text",
            status: "sent",
            summary: e.summary,
            reason: "离线强制主动样例",
            sent_at_iso: now(),
            wall_date: wallDate(),
            is_dry_run: false,
            answered: false,
          });
        logs.unshift({
          ts_iso: now(),
          level: "INFO",
          module: "mod_director",
          event: "tick.completed",
          trace_id: e.id,
          message: e.title,
          detail: { tick_id: e.tick_id },
          traceback: "",
        });
        if (world.world_time_iso.slice(0, 10) !== previousDay) snapshot(`${previousDay} 日结`, true);
      }
      return { event: e, tick_count: world.tick_count, preview_only: dry, dry_run: dry, trace_id: "offline" };
    },
    "mod/director/prologue": () => {
      if (!world.debug_mode) fail("DEBUG_MODE_REQUIRED", "请开启调试模式", 403);
      world.prologue_completed = false;
      return { action: "reset", prologue_completed: false };
    },
    "mod/world_packs/character/save": (p) => {
      const c = find(story.characters, p.id),
        visual = { ...c.visual, ...p.visual };
      if (p.channel_bindings) {
        const seen = new Set();
        if (p.channel_bindings.filter((b) => b.enabled && b.is_primary).length > 1)
          fail("INVALID_CHANNEL_BINDING", "每个角色最多启用一个主绑定", 400);
        const occupied = new Set(story.characters.filter((other) => other.id !== c.id)
          .flatMap((other) => other.channel_bindings)
          .filter((binding) => binding.enabled && binding.bound_session_umo)
          .map((binding) => JSON.stringify([binding.channel_type, binding.bound_session_umo])));
        for (const b of p.channel_bindings) {
          if (b.api_key) b.api_key = "***已配置***";
          if (!b.bound_session_umo) continue;
          const key = JSON.stringify([b.channel_type, b.bound_session_umo]);
          if (seen.has(key)) fail("SESSION_BINDING_CONFLICT", "同一角色的通道与会话绑定重复", 409);
          if (b.enabled && occupied.has(key)) fail("SESSION_BINDING_CONFLICT", "该会话已绑定其他角色", 409);
          seen.add(key);
        }
      }
      return { character: Object.assign(c, p, { visual }) };
    },
    "mod/world_packs/relation/save": (p) => {
      let edge = story.relations.find((r) => r.source_id === p.source_id && r.target_id === p.target_id);
      if (!edge) {
        edge = { stage: "stranger", affection: 0, trust: 0, tags: [], latest_impression: "" };
        story.relations.push(edge);
      }
      const { affinity, impression, ...fields } = p;
      if (affinity !== undefined) fields.affection = affinity;
      if (impression !== undefined) fields.latest_impression = impression;
      return { relation: Object.assign(edge, fields, { updated_at: now() }) };
    },
    "mod/chat_bridge/todo/save": ({ action, ...p }) => {
      let todo;
      if (action === "create") {
        find(story.characters, p.character_id);
        todo = { id: uid(), created_at: now(), status: "pending", due_hint: "", due_time_iso: null, ...p };
        story.todos.unshift(todo);
      } else {
        todo = find(story.todos, p.id);
        if (action === "update") Object.assign(todo, p);
        else if (action === "complete" || action === "cancel")
          todo.status = action === "complete" ? "completed" : "cancelled";
        else fail("INVALID_TODO", "约定操作无效");
      }
      return { todo };
    },
    "mod/content_compiler/compile": compile,
    "mod/content_compiler/commit": (p) => {
      const d = pending(p.draft_id),
        payload = { ...d.payload, ...p.patched_payload, id: d.target_id };
      const table = { character: "characters", region: "regions", story_arc: "active_arcs" }[d.draft_type];
      story[table].push(d.draft_type === "character" ? { ...characterDefaults(), ...payload } : payload);
      d.status = "committed";
      return { target_id: d.target_id };
    },
    "mod/content_compiler/discard": (p) => {
      pending(p.draft_id).status = "discarded";
      return { discarded_id: p.draft_id };
    },
    "snapshots/create": (p) => ({ snapshot: snapshot(p.label) }),
    "snapshots/delete": (p) => {
      if (snapshots.get(p.snapshot_id)?.meta.is_auto) fail("AUTO_SNAPSHOT_PROTECTED", "自动存档受保护", 400);
      if (!snapshots.delete(p.snapshot_id)) fail("SNAPSHOT_NOT_FOUND", "快照不存在", 404);
      return { deleted_id: p.snapshot_id };
    },
    "snapshots/restore": (p) => {
      const saved = snapshots.get(p.snapshot_id) ?? fail("SNAPSHOT_NOT_FOUND", "快照不存在", 404),
        backup = snapshot("读档前安全备份");
      const restored = JSON.parse(saved.story);
      for (const c of restored.characters) {
        const current = story.characters.find((row) => row.id === c.id);
        c.channel_bindings = current?.channel_bindings || [];
        if (current?.visual.avatar_url?.startsWith("asset://")) c.visual.avatar_url = current.visual.avatar_url;
      }
      for (const r of restored.regions) {
        const current = story.regions.find((row) => row.id === r.id);
        if (current?.background_image_url?.startsWith("asset://")) r.background_image_url = current.background_image_url;
      }
      const nodes = restored.regions.flatMap((r) => r.locations);
      const warnings = [];
      if (!nodes.some((l) => l.id === profile.home_location_id)) {
        const sorted = [...nodes].sort((a, b) => a.id.localeCompare(b.id));
        const anchor = sorted.find((l) => l.node_type === "safehouse") || sorted.find((l) => l.node_type === "hub");
        if (!anchor) fail("INTERNAL_ERROR", "读档后的家园无有效安全锚点", 500);
        profile.home_location_id = anchor.id;
        warnings.push(`玩家家园已回退至 ${anchor.id}`);
      }
      story = { ...restored, drafts: story.drafts, drops: story.drops };
      Object.assign(world, saved.timeline);
      wallCheckpoint = Date.now();
      return { restored_id: saved.meta.id, backup_id: backup.id, ...(warnings.length ? { warnings } : {}) };
    },
    "debug/logs/clear": (p) => {
      const cleared_count = logs.length,
        archived_file = p.archive ? "offline-" + uid() + ".jsonl" : null;
      if (archived_file) archives.set(archived_file, structuredClone(logs));
      logs.length = 0;
      return { cleared_count, archived_file };
    },
    "debug/channel/test": (p) => {
      const bindings = find(story.characters, p.character_id).channel_bindings;
      const b = p.binding_index == null ? bindings.find((b) => b.enabled) : bindings[p.binding_index];
      return {
        ok: !!b?.enabled,
        latency_ms: 0,
        detail_zh: b?.enabled ? "离线绑定检查通过" : "该角色尚无启用的绑定",
      };
    },
    "debug/llm/test": (p) => ({
      ok: true,
      latency_ms: 0,
      detail_zh: "离线模型样例",
      provider_id: world.model_routes[p.purpose] || "offline",
      sample_preview: '{"ok":true}',
    }),
  };
  async function request(routes, path, input = {}) {
    const key = path.slice("console/".length);
    if (!Object.hasOwn(routes, key)) fail("MOCK_ROUTE_MISSING", "离线接口不存在", 404);
    if (key.startsWith("debug/") && !world.debug_mode) fail("DEBUG_MODE_REQUIRED", "请开启调试模式", 403);
    if (key.startsWith("mod/") && world.enabled_modules["mod_" + key.split("/")[1]] === false)
      fail("MODULE_DISABLED", "卡带已停用", 409);
    const scheduled = routes === post && (["mod/director/tick", "mod/director/prologue", "snapshots/restore"].includes(key) ||
      (key === "mod/director/god_drop" && input.trigger_now === true));
    if (scheduled && scheduleBusy) fail("TICK_IN_PROGRESS", "推演或读档正在进行", 409);
    if (scheduled) scheduleBusy = true;
    try {
      if (scheduled) await new Promise((resolve) => setTimeout(resolve, 0));
      const data = await routes[key](structuredClone(input));
      return { status: "ok", data: structuredClone(data), server_time_iso: now() };
    } finally {
      if (scheduled) scheduleBusy = false;
    }
  }
  return { apiGet: (p, q) => request(get, p, q), apiPost: (p, b) => request(post, p, b) };
}
