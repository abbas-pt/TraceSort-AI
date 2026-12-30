# Implementation Plan: Robot Joint-State Stream & WebSocket Integration (D36)

## 1. Technical Context
- **Language**: Python 3.10+
- **Physics**: PyBullet (`p.DIRECT` or GUI)
- **Networking**: Standard Python `socket`, `threading`, RFC 6455 WebSocket implementation over TCP.
- **Security**: Loopback-only binding (`127.0.0.1`), reusing D26 hardening (`_harden_listener_socket`).

## 2. Proposed Changes
- **`simulation/joint_stream.py`**:
  - Implement `JointStreamServer` class handling TCP listening on `127.0.0.1`, WebSocket handshake (SHA-1 / base64 Sec-WebSocket-Accept), client connection tracking, `30 Hz` background broadcast loop, and PyBullet joint state extraction.
  - Implement snapshot method `get_snapshot()` for inspection and testing.
- **`tests/test_d36_joint_stream.py`**:
  - Test loopback bind enforcement (`127.0.0.1`).
  - Test WebSocket handshake and frame transmission.
  - Test telemetry payload schema (sequence, timestamp, `30.0` Hz target, joint names, radian positions).
  - Test cadence (~`30 Hz`).
  - Test snapshot serialization API.
- **`simulation/reports/d36_joint_stream_report.md`**:
  - Evidence report documenting endpoint contract, JSON schema, cadence, and PASS/FAIL verdict.

## 3. Verification Plan
- Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d36_joint_stream.py -q`.
