-- D44 False Pick Migration (Reza)
-- Stores false-pick / misclassification suppression events.

CREATE TABLE IF NOT EXISTS false_picks (
    id         INTEGER PRIMARY KEY,
    ts         TEXT NOT NULL,
    reason     TEXT NOT NULL,
    frame_id   TEXT NOT NULL,
    confidence REAL NOT NULL
);
