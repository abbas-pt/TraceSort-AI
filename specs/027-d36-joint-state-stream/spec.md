# Feature Specification: Robot Joint-State Stream & WebSocket Integration (D36)

## 1. Overview & Objectives
Implements the `30 Hz` (`1/30 s` cadence) joint-state telemetry publisher and WebSocket server (`127.0.0.1`) for Gate 8 (`tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` §8).
Responsibilities:
- Extract live joint states (names, positions in radians, velocities) from the PyBullet UR5 arm model (`p.DIRECT` or GUI).
- Run a WebSocket telemetry server bound exclusively to loopback (`127.0.0.1`) following D26 security standards.
- Stream telemetry frames at exactly `30 Hz` (`~33.33 ms` interval) to connected clients (Reza's React UI switching from Mock to live PyBullet, and RFTwin 3D scene).
- Provide a clean snapshot/serialization API for unit testing and inspection without requiring active browser clients or external GPUs.
- Handle client connections, graceful disconnects, and shutdown cleanly.

## 2. Requirements & Constraints
- **Cadence**: `30 Hz` telemetry broadcast (`1/30 s` nominal interval).
- **Network**: Loopback bind (`127.0.0.1`), hardened against non-loopback bindings (D26 compliance).
- **Protocol**: Standard WebSocket (RFC 6455 handshake and text/JSON framing).
- **Payload Schema**: JSON object containing:
  - `schema_version`: `"3.1"`
  - `seq`: Monotonically increasing integer sequence number.
  - `timestamp`: UTC/monotonic timestamp in seconds or milliseconds.
  - `target_hz`: `30.0`
  - `joint_states`: List of objects with `joint_index`, `joint_name`, `position_rad`, `velocity_rad_s`.
  - `end_effector_link`: `"tool0"` (or equivalent EE link name)
  - `end_effector_position_m`: `[x, y, z]`
- **Budget**: $0.00. Pure local PyBullet simulation.

## 3. Success Criteria
- WebSocket server starts and binds exclusively to `127.0.0.1`.
- Handshake succeeds with standard WebSocket clients.
- Telemetry frames stream at `30 Hz` with correct joint names and positions in radians.
- Snapshot API returns valid serializable payload on demand.
- Unit tests in `tests/test_d36_joint_stream.py` pass cleanly.
