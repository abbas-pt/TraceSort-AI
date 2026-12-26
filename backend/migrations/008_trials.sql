-- D41 Trial Logger Migration (Reza)
-- Stores automated trial run data for the 100-item test suite.
-- Idempotent migration: uses IF NOT EXISTS for safe re-application.

CREATE TABLE IF NOT EXISTS trials (
    trial_id        VARCHAR(36) PRIMARY KEY,
    trial_name      VARCHAR(128) NOT NULL,
    config_json     TEXT NOT NULL,
    status          VARCHAR(20) DEFAULT 'PENDING',
    total_items     INTEGER DEFAULT 0,
    picked_items    INTEGER DEFAULT 0,
    success_rate    REAL,
    avg_latency_ms  REAL,
    started_at      TIMESTAMP,
    completed_at    TIMESTAMP,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS trial_events (
    event_id        VARCHAR(36) PRIMARY KEY,
    trial_id        VARCHAR(36) NOT NULL,
    event_type      VARCHAR(32) NOT NULL,
    track_id        INTEGER,
    timestamp_ms    BIGINT NOT NULL,
    data_json       TEXT,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (trial_id) REFERENCES trials(trial_id)
);

CREATE INDEX IF NOT EXISTS idx_trials_status ON trials(status);
CREATE INDEX IF NOT EXISTS idx_trial_events_trial_id ON trial_events(trial_id);
CREATE INDEX IF NOT EXISTS idx_trial_events_type ON trial_events(event_type);
