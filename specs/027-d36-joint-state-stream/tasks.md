# Tasks: Robot Joint-State Stream & WebSocket Integration (D36)

- [ ] T001 Create `simulation/joint_stream.py` with `JointStreamServer`, PyBullet joint extraction, WebSocket handshake, text frame encoder, and `30 Hz` streaming loop.
- [ ] T002 Create `tests/test_d36_joint_stream.py` covering loopback binding, handshake, JSON telemetry schema, `30 Hz` cadence, snapshot API, and graceful shutdown.
- [ ] T003 Create `simulation/reports/d36_joint_stream_report.md` documenting architecture, schema, and verification results.
- [ ] T004 Run pytest and verify all tests pass successfully.
