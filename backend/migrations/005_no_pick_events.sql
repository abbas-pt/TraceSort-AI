-- D34 No-Pick Events Migration (Reza)
-- Logs rejection/no-pick events emitted by the priority queue.
-- Idempotent migration: uses IF NOT EXISTS for safe re-application.

CREATE TABLE IF NOT EXISTS no_pick_events (
    event_id        VARCHAR(36) PRIMARY KEY,
    track_id        INTEGER NOT NULL,
    timestamp_ms    BIGINT NOT NULL,
    rejection_reason VARCHAR(64) NOT NULL,
    iou_value       REAL,
    grasp_score     REAL,
    target_bin      INTEGER,
    conveyor_x_mm   REAL,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_no_pick_events_track_time
    ON no_pick_events(track_id, timestamp_ms);

CREATE INDEX IF NOT EXISTS idx_no_pick_events_rejection_reason
    ON no_pick_events(rejection_reason);
