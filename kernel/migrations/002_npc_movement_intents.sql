-- 私聊运行队列，每个角色仅保留最近一项；聊天水位独立于剧情快照。
-- 读档时随旧角色级联清理，避免旧聊天在恢复的时间线上触发移动。
CREATE TABLE npc_movement_intents (
    character_id TEXT NOT NULL PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
    destination_location_id TEXT NOT NULL REFERENCES locations(id) ON DELETE CASCADE,
    source_session_hash TEXT NOT NULL,
    source_message_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'completed', 'withdrawn')),
    committed_event_id TEXT,
    CHECK ((status = 'completed') = (committed_event_id IS NOT NULL))
);
CREATE INDEX idx_npc_movement_pending ON npc_movement_intents(created_at, character_id) WHERE status = 'pending';
