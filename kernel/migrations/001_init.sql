-- 首版世界库。连接负责 WAL 和外键开关，迁移执行器负责事务及版本登记。
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

-- 单行世界状态：开放字段与完整模型保存在 JSON；巡航列同步保存，
-- 供运行态诊断使用。读档时运行配置留用当前值，剧情字段按快照合并。
CREATE TABLE world_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    low_power_enabled INTEGER NOT NULL DEFAULT 1,
    low_power_idle_hours INTEGER NOT NULL DEFAULT 48,
    low_power_multiplier REAL NOT NULL DEFAULT 3.0,
    last_player_activity_at_iso TEXT NOT NULL DEFAULT '',
    data_json TEXT NOT NULL
);

-- 空白库先建立游戏时钟起点；内容包稍后导入玩家与地图。
INSERT INTO world_state (id, data_json) VALUES (
    1, json_object('world_time_iso', strftime('%Y-%m-%dT%H:%M:%f', 'now', '+8 hours') || '+08:00')
);

-- 保留表：家园逻辑引用在恢复事务末尾修复，不能声明地点外键。
CREATE TABLE player_profile (
    id TEXT NOT NULL PRIMARY KEY,
    home_location_id TEXT NOT NULL,
    data_json TEXT NOT NULL
);

-- 大区 JSON 保存主题和素材引用，节点独立存储，读取时重组区包。
CREATE TABLE regions (
    id TEXT NOT NULL PRIMARY KEY,
    data_json TEXT NOT NULL
);

CREATE TABLE locations (
    id TEXT NOT NULL PRIMARY KEY,
    region_id TEXT NOT NULL REFERENCES regions(id),
    node_type TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX idx_loc_region ON locations(region_id, id);

-- 位置列用于在场角色查询，写入时与 JSON 同步。主绑定标识隶属于
-- data_json.channel_bindings[]，通道数组的双重唯一性由原子保存入口校验。
CREATE TABLE characters (
    id TEXT NOT NULL PRIMARY KEY,
    current_location_id TEXT NOT NULL REFERENCES locations(id),
    active_tier TEXT NOT NULL,
    short_term_goal TEXT NOT NULL DEFAULT '',
    aftermath_hook TEXT NOT NULL DEFAULT '',
    data_json TEXT NOT NULL
);
CREATE INDEX idx_char_loc ON characters(current_location_id);
CREATE INDEX idx_char_tier ON characters(active_tier);

-- 来源必为角色；目标可指玩家或另一角色，由应用层核验有向端点。
CREATE TABLE relations (
    source_id TEXT NOT NULL REFERENCES characters(id),
    target_id TEXT NOT NULL,
    data_json TEXT NOT NULL,
    PRIMARY KEY (source_id, target_id),
    CHECK (source_id <> target_id)
);
CREATE INDEX idx_rel_target ON relations(target_id, source_id);

-- 历史事件保留当时地点 ID，地图编辑不会级联抹除事件。
-- 调试 Trace 在正式事件 JSON 中可用，创建快照时从该结构中剥离。
CREATE TABLE events (
    id TEXT NOT NULL PRIMARY KEY,
    tick_id INTEGER NOT NULL,
    world_time_iso TEXT NOT NULL,
    region_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    category TEXT NOT NULL,
    is_milestone INTEGER NOT NULL DEFAULT 0,
    is_public INTEGER NOT NULL DEFAULT 0,
    data_json TEXT NOT NULL
);
CREATE INDEX idx_evt_time ON events(world_time_iso DESC, tick_id DESC, id DESC);
CREATE INDEX idx_evt_milestone ON events(is_milestone, world_time_iso DESC, tick_id DESC, id DESC);

-- 参与关系与事件在同一事务重建，是角色知情范围的索引。
CREATE TABLE event_participants (
    event_id TEXT NOT NULL REFERENCES events(id),
    character_id TEXT NOT NULL,
    PRIMARY KEY (event_id, character_id)
);
CREATE INDEX idx_ep_char ON event_participants(character_id, event_id);

-- 公开日结与角色私密日记分开存储，各自遵循游戏日历。
CREATE TABLE daily_summaries (
    world_date TEXT NOT NULL PRIMARY KEY,
    summary TEXT NOT NULL
);

CREATE TABLE story_arcs (
    id TEXT NOT NULL PRIMARY KEY,
    status TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX idx_arc_status ON story_arcs(status);

CREATE TABLE secret_diaries (
    id TEXT NOT NULL PRIMARY KEY,
    character_id TEXT NOT NULL REFERENCES characters(id),
    world_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX idx_diary_char_date ON secret_diaries(character_id, world_date DESC, created_at DESC, id DESC);

CREATE TABLE todos (
    id TEXT NOT NULL PRIMARY KEY,
    character_id TEXT NOT NULL REFERENCES characters(id),
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX idx_todo_active ON todos(status, character_id, created_at DESC);

-- 保留表：自动快照参与轮转，手动及读档前保护性备份保留。
CREATE TABLE snapshots (
    id TEXT NOT NULL PRIMARY KEY,
    label TEXT NOT NULL,
    is_auto INTEGER NOT NULL DEFAULT 0 CHECK (is_auto IN (0, 1)),
    created_at_iso TEXT NOT NULL,
    world_time_iso TEXT NOT NULL,
    tick_count INTEGER NOT NULL,
    payload_codec TEXT NOT NULL,
    payload_format_version INTEGER NOT NULL,
    payload_blob BLOB NOT NULL
);
CREATE INDEX idx_snap_time ON snapshots(created_at_iso DESC, id DESC);
CREATE INDEX idx_snap_auto_time ON snapshots(is_auto, created_at_iso DESC, id DESC);

-- 保留表：草案目标可为尚未创建或因读档消失的对象，不建立外键。
CREATE TABLE compiler_drafts (
    id TEXT NOT NULL PRIMARY KEY,
    draft_type TEXT NOT NULL,
    source_type TEXT NOT NULL,
    status TEXT NOT NULL,
    target_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    source_summary TEXT NOT NULL DEFAULT '',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    created_at_iso TEXT NOT NULL,
    updated_at_iso TEXT NOT NULL
);
CREATE INDEX idx_draft_status ON compiler_drafts(status, created_at_iso DESC, id DESC);

-- 保留表：真实送达与现实配额不会被剧情读档撤销。事件和角色 ID
-- 仅作历史标识；即使当前剧情已无对应实体，日志仍可按原标识查询。
CREATE TABLE proactive_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL,
    event_id TEXT DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'text' CHECK (kind IN ('text', 'image')),
    status TEXT NOT NULL DEFAULT 'sent' CHECK (status IN ('sent', 'skipped', 'dry_run', 'failed')),
    reason TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    sent_at_iso TEXT NOT NULL,
    wall_date TEXT NOT NULL,
    is_dry_run INTEGER NOT NULL DEFAULT 0,
    answered INTEGER NOT NULL DEFAULT 0,
    trace_id TEXT DEFAULT ''
);
CREATE INDEX idx_proactive_char_wall ON proactive_logs(character_id, wall_date, sent_at_iso);
CREATE INDEX idx_proactive_kind_wall ON proactive_logs(kind, wall_date, status);

-- 保留表：闲置水位及 llm_usage_today:<现实日期> 都走命名空间键值，
-- 保留运行侧的进度，不因角色或事件回滚产生网络重试或聊天重放。
CREATE TABLE module_kv (
    namespace TEXT NOT NULL,
    key TEXT NOT NULL,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (namespace, key)
);
