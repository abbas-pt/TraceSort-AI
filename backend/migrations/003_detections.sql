CREATE TABLE detections (
    detection_id VARCHAR(36) PRIMARY KEY,
    frame_id INTEGER NOT NULL,
    timestamp_ms BIGINT NOT NULL,
    raw_class_name VARCHAR(64) NOT NULL,
    operational_class VARCHAR(32) NOT NULL,
    confidence REAL NOT NULL,
    bbox_x REAL NOT NULL,
    bbox_y REAL NOT NULL,
    bbox_w REAL NOT NULL,
    bbox_h REAL NOT NULL,
    bbox_theta_rad REAL DEFAULT 0.0,
    estimated_height_mm REAL,
    grasp_score REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE tracks (
    track_id INTEGER NOT NULL,
    operational_class VARCHAR(32) NOT NULL,
    first_seen_ms BIGINT NOT NULL,
    last_seen_ms BIGINT NOT NULL,
    conveyor_x_mm REAL NOT NULL,
    conveyor_y_mm REAL NOT NULL,
    velocity_mm_s REAL DEFAULT 0.0,
    orientation_rad REAL DEFAULT 0.0,
    status VARCHAR(20) DEFAULT 'ACTIVE',
    PRIMARY KEY (track_id, last_seen_ms)
);
CREATE TABLE sort_events (
    event_id VARCHAR(36) PRIMARY KEY,
    command_id VARCHAR(36) UNIQUE NOT NULL,
    track_id INTEGER NOT NULL,
    target_bin INTEGER NOT NULL,
    trigger_timestamp_ms BIGINT NOT NULL,
    ttg_ms INTEGER NOT NULL,
    execution_latency_ms REAL,
    status VARCHAR(20) DEFAULT 'SCHEDULED',
    failure_reason VARCHAR(64),
    simulation_mode BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE bin_status (
    bin_id INTEGER PRIMARY KEY,
    operational_stream VARCHAR(32) NOT NULL,
    item_count INTEGER DEFAULT 0,
    max_capacity INTEGER DEFAULT 25,
    last_evacuated_ms BIGINT,
    evacuation_status VARCHAR(20) DEFAULT 'IDLE'
);