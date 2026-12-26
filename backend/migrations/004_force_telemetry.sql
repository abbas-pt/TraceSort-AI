-- D31 Force Telemetry SQLite Schema (Reza)
-- Persists suction compliance metrics and force feedback from Abbas's D31 suction model.
-- Idempotent migration: uses IF NOT EXISTS for safe re-application.

CREATE TABLE IF NOT EXISTS force_telemetry (
    telemetry_id        VARCHAR(36) PRIMARY KEY,
    detection_id        VARCHAR(36) NOT NULL,
    track_id            INTEGER NOT NULL,
    grasp_score         REAL,
    contact_coverage    REAL,
    surface_flatness    REAL,
    edge_distance_mm    REAL,
    depth_confidence    REAL,
    suction_seal_quality REAL,
    force_n             REAL,
    recorded_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (detection_id) REFERENCES detections(detection_id)
);

CREATE INDEX IF NOT EXISTS idx_force_telemetry_track_time
    ON force_telemetry(track_id, recorded_at);

CREATE INDEX IF NOT EXISTS idx_force_telemetry_detection_id
    ON force_telemetry(detection_id);
