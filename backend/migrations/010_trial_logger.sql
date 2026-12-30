-- 010_trial_logger.sql
-- NOTE: trials / trial_events are NOT defined in TraceSort Roadmap v3.5
-- Appendix A (p.20 only defines detections and sort_events).
-- This schema is added by Reza for D41 (Trial Logger, p.26).

CREATE TABLE IF NOT EXISTS trials (
    trial_id        TEXT PRIMARY KEY,
    label           TEXT NOT NULL,
    scenario        TEXT NOT NULL CHECK (scenario IN ('nominal','high_speed','clutter')),
    source          TEXT NOT NULL CHECK (source IN ('simulation','hardware')),
    belt_speed_mps  REAL NOT NULL,
    started_at      TEXT NOT NULL,
    ended_at        TEXT,
    planned_ms      REAL,
    items_total     INTEGER
);

CREATE TABLE IF NOT EXISTS trial_events (
    event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    trial_id    TEXT NOT NULL REFERENCES trials(trial_id) ON DELETE CASCADE,
    ts          TEXT NOT NULL,
    event_type  TEXT NOT NULL CHECK (event_type IN
                  ('ITEM_ENTERED','PICK_ATTEMPT','PICK_SUCCESS','PICK_FAIL',
                   'FALSE_PICK','FAULT','READY')),
    item_id     TEXT,
    latency_ms  REAL
);

CREATE INDEX IF NOT EXISTS idx_trial_events_trial ON trial_events(trial_id);
CREATE INDEX IF NOT EXISTS idx_trial_events_type  ON trial_events(event_type);

CREATE VIEW IF NOT EXISTS v_trial_summary AS
SELECT
    t.trial_id, t.label, t.scenario, t.source, t.belt_speed_mps,
    t.items_total,
    COALESCE(SUM(e.event_type = 'PICK_ATTEMPT'), 0) AS attempts,
    COALESCE(SUM(e.event_type = 'PICK_SUCCESS'), 0) AS picks_ok,
    COALESCE(SUM(e.event_type = 'PICK_FAIL'), 0)    AS picks_fail,
    COALESCE(SUM(e.event_type = 'FALSE_PICK'), 0)   AS false_picks,
    COALESCE(SUM(e.event_type = 'FAULT'), 0)        AS faults,
    AVG(CASE WHEN e.event_type = 'PICK_SUCCESS' THEN e.latency_ms END) AS mean_latency_ms,
    MAX(CASE WHEN e.event_type = 'PICK_SUCCESS' THEN e.latency_ms END) AS max_latency_ms
FROM trials t
LEFT JOIN trial_events e ON e.trial_id = t.trial_id
GROUP BY t.trial_id;
