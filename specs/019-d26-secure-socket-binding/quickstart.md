# Quickstart: Task D26 - Secure Socket Binding & IPC Hardening (Gate 6)

**Feature**: `019-d26-secure-socket-binding` | **Date**: 2026-12-19

## Prerequisites

- Windows laptop, repository at `C:\Users\hp\Desktop\TraceSortAI`, virtual environment at `D:\TraceSort-Data\.venv` (HDD, per roadmap section 1).
- No dataset, no checkpoint, no PyBullet GUI and no database are required: the D26 checks exercise configuration validation, packet validation and a real loopback TCP connect.
- Python 3.10.1, `pytest` from the virtual environment.

## 1. D26 security test module

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d26_security.py -q
```

Expected: `8 passed` (4 test functions, one parametrized over the 5 unsafe hosts).

## 2. Prove the loopback rule by hand

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.robot_daemon import DaemonConfig; print(DaemonConfig().bind_host)"
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.robot_daemon import DaemonConfig; DaemonConfig(bind_host='0.0.0.0')"
```

Expected: the first command prints `127.0.0.1`; the second raises `ValueError: bind_host must be exactly 127.0.0.1`.

## 3. Start the daemon and connect over loopback

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.robot_daemon --port 8765 --seconds 30
```

Then, in a second terminal:

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "import socket; s=socket.create_connection(('127.0.0.1',8765),timeout=2); print('loopback connect ok'); s.close()"
```

Expected: `loopback connect ok`. A connection attempt on any non-loopback address of this machine must fail while the daemon is running.

## 4. Prove the size guard is intact

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.robot_daemon import DaemonConfig, parse_command, CommandValidationError`ntry:`n    parse_command(b'{\"command_id\": \"too-large\"}', config=DaemonConfig(max_packet_bytes=10))`nexcept CommandValidationError as error:`n    print(error.code)"
```

Expected: `PACKET_TOO_LARGE`.

## 5. Full-suite regression

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

Expected at documentation time: `298 passed, 2 failed`. Neither failure is a D26 regression - `tests/test_d25_gate5_pipeline.py::test_d25_reports_exist_with_gate5_evidence` still expects the pre-addendum `week_05_summary.md` heading numbering (`## 3.` vs the current `## 4.`), and `tests/test_d18_moving_frame.py::test_d18_prediction_and_window_latency_budgets` is a load-sensitive `0.5 ms` window budget that passes when run alone on an idle host. Every `tests/test_d09_daemon.py` and `tests/test_d26_security.py` case must stay green.

## 6. Audit record

```powershell
Get-Content simulation/reports/d26_security_binding.md
```

Expected sections: executive summary, audited modules (`simulation/robot_daemon.py`, `simulation/closed_loop.py`, `simulation/world.py`), enforced loopback guards with preserved D09 IPC compatibility, and the pytest results.

## 7. What "pass" looks like

| D26 criterion | Where it is proven |
|---|---|
| Bind address fixed to `127.0.0.1` | `DaemonConfig().bind_host` and `test_daemon_config_bind_host_exclusively_loopback` |
| Non-loopback hosts rejected | `test_daemon_config_rejects_non_loopback_hosts` (5 parametrized hosts) |
| Listener really on loopback | `test_robot_daemon_binds_exclusively_to_loopback` |
| D09 IPC guards intact | `test_d26_size_and_deadline_guards_intact` (`PACKET_TOO_LARGE`) |
| Package-wide socket audit | `simulation/reports/d26_security_binding.md` section 2 |
| Zero regressions | full `pytest -q` run (measured `298 passed, 2 failed`; both failures pre-existing and outside D26 scope) |
