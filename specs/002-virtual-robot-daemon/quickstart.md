# D09 Virtual Robot Daemon Quickstart

Run commands from the repository root with `D:\TraceSort-Data\.venv` (Python 3.10.1, PyBullet 3.2.7, pytest). Do not use a C: workspace virtual environment. The daemon uses the existing PyBullet workcell and adds no runtime dependency or database.

## Start the daemon

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.robot_daemon --port 8765
```

The default simulation is headless. The service binds only to `127.0.0.1:8765`. Use `--gui` to show the existing PyBullet workcell. The port can be changed when it conflicts; the bind address cannot be changed.

## Validate command and receipt behavior

The local contract uses one bounded newline-delimited JSON request per TCP connection. A valid pick packet follows the D09 v3.1 fields in [command-v3.1.schema.json](contracts/command-v3.1.schema.json). The daemon returns an `accepted` receipt, followed by one terminal receipt after the workcell operation ends. Rejected packets return one correlated receipt; malformed packets without a valid ID use `command_id: null`. See [receipt-v3.1.schema.json](contracts/receipt-v3.1.schema.json) for receipt and joint-snapshot fields.

The loopback-only listener binds to exactly `127.0.0.1`. It reserves one operation at a time, rejects busy/replayed commands, and exposes the five D09 states. The simulation-owner loop polls the command queue before each `Workcell.step()`/PyBullet tick. The default `EMPTY_BIN` handler is unavailable until D35 supplies the physical emptying operation; an injected handler must confirm completion before the daemon reports success.

Run focused D09 tests, including loopback binding and command round-trip measurement:

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d09_daemon.py
```

The local transport benchmark measures `<2 ms` separately from the workcell command acceptance target of `<=100 ms`. On the implementation validation run, ten local command exchanges had a median acceptance receipt time of **0.693 ms** (maximum **1.262 ms**); median time through the terminal receipt was **15.135 ms** (maximum **19.976 ms**) with a controlled immediate handler. A separate warmed loopback TCP echo measured **0.030 ms median** round-trip (maximum **0.056 ms**). These are local measurements, not guaranteed timing for a loaded host or a physical pick. Integration tests use controlled handlers for repeatable completion/failure and exercise the real `Workcell`, UR5 snapshot, and gripper ownership boundaries.

## Regression

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

All existing 59 D01-D08 tests remain unchanged and pass; D09 adds 32 tests in a separate file. The final validation run completed **91 passed** with `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`. Headless and GUI `--seconds 0.3` startup/shutdown smoke checks both exited successfully. The D09 implementation keeps D36 WebSocket telemetry separate and does not report `EMPTY_BIN` complete unless its handler confirms completion. Until D35 supplies the physical emptying arm, the default handler reports `UNAVAILABLE`.

## Shutdown and safety

Send the daemon's local shutdown signal (Ctrl+C) to close the listener and call `Workcell.close()`, which releases any active D08 constraint before disconnecting PyBullet. A local emergency-stop signal latches `ESTOP`; the dashboard/API E-stop and velocity-zeroing integration remains D38.
