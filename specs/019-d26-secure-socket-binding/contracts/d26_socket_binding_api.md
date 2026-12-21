# Contract: `simulation/robot_daemon.py` Secure Loopback Surface (D26)

**Feature**: `019-d26-secure-socket-binding` | **Schema**: `v3.1` (unchanged) | **Owner**: Abbas (D26) | **Consumer**: Reza (D09 IPC bridge, D26 security audit, D38 E-stop UI)

## Bind contract

| Name | Value | Meaning |
|---|---|---|
| `DaemonConfig.bind_host` | `"127.0.0.1"` (fixed) | the only accepted bind address |
| error message | `bind_host must be exactly 127.0.0.1` | raised as `ValueError` from `DaemonConfig.__post_init__` |
| socket family | `AF_INET`, `SOCK_STREAM` | IPv4 TCP only; no `AF_INET6`, no UDP |
| listen backlog | `16` | `listener.listen(16)` |
| accept timeout | `config.accept_timeout_ms` (`100`) | in ms, applied as `0.1 s` on the listener |
| bind option (Windows) | `SO_EXCLUSIVEADDRUSE` (when `sys.platform == "win32"` and the option exists) | stops another local process hijacking the same loopback port |
| bind option (non-Windows) | `SO_REUSEADDR` | keeps restart and the test suite deterministic |

Rejected bind hosts (non-exhaustive): `0.0.0.0`, `localhost`, `192.168.1.1`, `10.0.0.1`, `::1`, `""`.

## Types

```python
@dataclass(frozen=True) class DaemonConfig: ...          # validated, bind_host fixed
class RobotDaemonState(str, Enum): IDLE | EXECUTING_PICK | EMPTYING_BIN | ERROR | ESTOP
@dataclass(frozen=True) class PickAndPlaceCommand: ...
@dataclass(frozen=True) class EmptyBinCommand: ...
RobotCommand = PickAndPlaceCommand | EmptyBinCommand
class CommandValidationError(ValueError): ...            # .code, .command_id
@dataclass(frozen=True) class CommandReceipt: ...        # .to_dict()
@dataclass class ActiveOperation: ...
```

## Functions

### `parse_command(payload, *, now_ms=None, config=None) -> RobotCommand`

Decodes and validates one roadmap v3.1 packet from `bytes`, `bytearray`, `str` or `dict`.

- Size guard first: `len(payload) > config.max_packet_bytes` -> `CommandValidationError(code="PACKET_TOO_LARGE")`.
- `schema_version` must be `"3.1"` -> else `code="UNSUPPORTED_SCHEMA"`.
- `action == "EMPTY_BIN"` selects `EmptyBinCommand`; an explicit `"PICK_AND_PLACE"` or absent action selects `PickAndPlaceCommand`; anything else is rejected.
- `now_ms` defaults to `int(time.time() * 1000)`.

Raises `CommandValidationError` (a `ValueError`) with `.code` in `{INVALID_PACKET, PACKET_TOO_LARGE, UNSUPPORTED_SCHEMA, FUTURE_COMMAND, DEADLINE_EXPIRED}`.

### `class RobotDaemon`

```python
def __init__(self, config=None, workcell=None, pick_handler=None,
             empty_bin_handler=None, gui=False) -> None
@property
def state(self) -> RobotDaemonState
@property
def address(self) -> tuple[str, int]        # raises RuntimeError before start()
def start(self) -> RobotDaemon
def complete_active(self, success: bool, error_code=None, message=None) -> None
def emergency_stop(self) -> None
def reset(self, *, authorized: bool = False) -> None
def close(self) -> None
```

- `start()` binds the single loopback listener, starts `_owner_loop` and `_accept_loop`, and is idempotent.
- `address` returns the bound `(host, port)`; with `port=0` this exposes the ephemeral port used by the tests.
- `close()` sets the stop event, closes the listener, joins both threads (2 s timeout each) and closes a daemon-owned workcell.

## Wire contract (unchanged from D09)

- Request: one UTF-8 JSON object terminated by `\n`.
- Response: one compact JSON line per receipt (`CommandReceipt.to_dict()`), with `schema_version == "3.1"`.
- Receipt keys: `schema_version`, `receipt_id`, `command_id`, `command_type`, `status`, `state`, `observed_at_ms`, `joint_state`, plus optional `error_code`, `message`.
- Ordering: the `accepted` receipt is written before the operation is dispatched; the terminal receipt is written on the same connection.

## Error contract

| Condition | Behaviour |
|---|---|
| `bind_host != "127.0.0.1"` | `ValueError("bind_host must be exactly 127.0.0.1")` |
| `port` not an int in `0..65535` (or a `bool`) | `ValueError("port must be an integer between 0 and 65535")` |
| non-positive `max_packet_bytes`/`accept_timeout_ms`/`ipc_transport_budget_ms`/`receipt_cache_entries`/`empty_bin_max_age_ms` | `ValueError("<name> must be a positive integer")` |
| payload/stream above `max_packet_bytes` | `CommandValidationError(code="PACKET_TOO_LARGE")` / `rejected` receipt with the same `error_code` |
| reused `command_id` | `rejected` receipt, `error_code="DUPLICATE"` |
| command while `EXECUTING_PICK`/`EMPTYING_BIN` | `rejected` receipt, `error_code="BUSY"` |
| command while `ERROR` / `ESTOP` | `rejected` receipt, `error_code="ERROR"` / `"ESTOP"` |
| `EMPTY_BIN` with no handler | `rejected` receipt, `error_code="UNAVAILABLE"` |
| operation past its deadline | terminal `failed` receipt, `error_code="DEADLINE_EXPIRED"`, state `ERROR` |
| `reset()` without `authorized=True` | `PermissionError` |
| `reset()` outside `ERROR`/`ESTOP` | `RuntimeError` |
| `address` before `start()` | `RuntimeError("daemon is not started")` |

## Guarantees

- The daemon is the only socket surface in `simulation/`; `simulation/world.py` and `simulation/closed_loop.py` open no sockets (audited in `simulation/reports/d26_security_binding.md`).
- The bound listener reports `getsockname()[0] == "127.0.0.1"` on `AF_INET`/`SOCK_STREAM`, and on Windows it sets `SO_EXCLUSIVEADDRUSE` before `bind()` so a second local socket cannot bind the same loopback port; other platforms keep `SO_REUSEADDR`.
- Every PyBullet `connect` call under `simulation/` uses only `DIRECT` or `GUI` (`simulation/world.py:create_workcell` selects `bullet.GUI if gui else bullet.DIRECT`); no network/TCP/UDP/SHARED_MEMORY connect mode is reachable (static AST guard in `tests/test_d26_security.py`).
- Only the owner thread calls `Workcell.step()`; at most one operation is active.
- No `D01-D25` module behaviour, dependency, database or second picking arm is introduced.
