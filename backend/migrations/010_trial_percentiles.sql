-- D41 implementation decision: extending 008_trials.sql because avg_latency_ms cannot hold percentiles.
-- This migration creates a trial_metrics table to store per-trial latency percentiles
-- and OEE components, enabling gate9 evidence computation without percentiles in
-- the trials table (which would require a JSON column or ALTER TABLE that SQLite
-- does not safely support for idempotent re-application).

CREATE TABLE IF NOT EXISTS trial_metrics (
    trial_id        VARCHAR(36) PRIMARY KEY,
    p50_latency_ms  REAL,
    p95_latency_ms  REAL,
    p99_latency_ms  REAL,
    jitter_ms       REAL,
    oee_availability REAL,
    oee_performance REAL,
    oee_quality     REAL,
    oee             REAL,
    computed_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (trial_id) REFERENCES trials(trial_id)
);

CREATE INDEX IF NOT EXISTS idx_trial_metrics_trial_id ON trial_metrics(trial_id);