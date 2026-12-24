-- D37 OEE Metrics Migration (Reza)
-- Stores Overall Equipment Effectiveness (OEE) metrics: Availability, Performance, Quality.
-- Idempotent migration: uses IF NOT EXISTS for safe re-application.

CREATE TABLE IF NOT EXISTS oee_metrics (
    metric_id        VARCHAR(36) PRIMARY KEY,
    recorded_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    start_time_ms    BIGINT NOT NULL,
    end_time_ms      BIGINT NOT NULL,
    planned_time_ms  BIGINT NOT NULL,
    operating_time_ms BIGINT NOT NULL,
    total_count      INTEGER NOT NULL DEFAULT 0,
    good_count       INTEGER NOT NULL DEFAULT 0,
    ideal_cycle_ms   REAL NOT NULL DEFAULT 1000.0,
    availability     REAL NOT NULL,
    performance      REAL NOT NULL,
    quality          REAL NOT NULL,
    oee              REAL NOT NULL,
    notes            TEXT
);

CREATE INDEX IF NOT EXISTS idx_oee_metrics_time
    ON oee_metrics(start_time_ms, end_time_ms);
