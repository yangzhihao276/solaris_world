-- 玩家和 NPC 共用的行程日志。历史地点标识可在地图更新后继续保留。
CREATE TABLE journeys (
    journey_id TEXT NOT NULL PRIMARY KEY,
    actor_id TEXT NOT NULL,
    origin_id TEXT NOT NULL,
    destination_id TEXT NOT NULL,
    map_version TEXT NOT NULL,
    route_json TEXT NOT NULL CHECK (json_valid(route_json)),
    total_minutes REAL NOT NULL CHECK (total_minutes >= 0),
    departed_at TEXT NOT NULL,
    eta_at TEXT NOT NULL,
    arrived_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('pending', 'in_transit', 'completed', 'cancelled')),
    created_at TEXT NOT NULL,
    CHECK ((status = 'completed') = (arrived_at IS NOT NULL))
);
CREATE INDEX idx_journey_actor_time ON journeys(actor_id, departed_at DESC, journey_id DESC);
CREATE INDEX idx_journey_status_eta ON journeys(status, eta_at, journey_id);
