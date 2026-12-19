# Data Model: Task D26 - Secure Socket Binding & IPC Hardening (Gate 6)

**Feature**: `019-d26-secure-socket-binding` | **Date**: 2026-12-19 | **Plan**: [plan.md](./plan.md)

## Entity: `DaemonConfig` (frozen dataclass)

| Field | Type | Default | Validation (all raise `ValueError`) |
|---|---|---|---|
| `bind_host` | `str` | `"127.0.0.1"` | must equal the literal `"127.0.0.1"`; message `bind_host must be exactly 127.0.0.1` |
| `port` | `int` | `8765` | `int` (not `bool`) in `0..65535`; `0` = ephemeral loopback port; message `port must be an integer between 0 and 65535` |
| `max_packet_bytes` | `int` | `65536` | positive `int`; message `<name> must be a positive integer` |
| `accept_timeout_ms` | `int` | `100` | positive `int` |
| `ipc_transport_budget_ms` | `int` | `2` | positive `int` (D09 `< 2 ms` IPC budget) |
| `receipt_cache_entries` | `int` | `256` | positive `int` (LRU receipt cache bound) |
| `empty_bin_max_age_ms` | `int` | `30000` | positive `int` (bin-emptying deadline/age limit) |

**Invariants**: the instance is immutable and validated at construction, so a socket can never be created from an unvalidated configuration; `bool` is rejected everywhere an `int` is expected.

## Entity: `RobotDaemonState` (str enum)

| Value | Meaning |
|---|---|
| `IDLE` | no operation admitted; the only state that accepts a new command |
| `EXECUTING_PICK` | a `PICK_AND_PLACE` command owns the workcell |
| `EMPTYING_BIN` | an `EMPTY_BIN` command owns the workcell |
| `ERROR` | the last operation failed or its deadline expired; only an authorized `reset()` leaves it |
| `ESTOP` | latched local emergency stop; only an authorized `reset()` leaves it |

## Entities: robot commands (frozen dataclasses, schema `3.1`)

`PickAndPlaceCommand`:

| Field | Type | Rule |
|---|---|---|
| `schema_version` | `str` | must be `"3.1"` |
| `command_id` | `str` | non-empty, non-blank; replay key |
| `track_id` | `str \| int` | non-negative `int` or non-blank `str` |
| `target_bin` | `int` | `1..4` |
| `grasp_position_mm` | `dict[str, float]` | exactly `x`, `y`, `z`; finite |
| `grasp_normal` | `dict[str, float]` | exactly `nx`, `ny`, `nz`; finite; norm `> 1e-12` |
| `grasp_score` | `float` | finite, `0 <= score <= 1` |
| `trigger_timestamp_ms` | `int` | `>= 0`; at most `now_ms + 1000` |
| `ttg_ms` | `int` | rounded from number; `>= 1`; command expired when `now_ms > trigger + ttg` |
| `command_type` | `Literal["PICK_AND_PLACE"]` | implicit; an explicit `action` must be `"PICK_AND_PLACE"` or absent |

`EmptyBinCommand`:

| Field | Type | Rule |
|---|---|---|
| `schema_version` | `str` | must be `"3.1"` |
| `command_id` | `str` | non-empty, non-blank |
| `action` | `Literal["EMPTY_BIN"]` | required; packet must not carry `track_id`, `grasp_position_mm`, `grasp_normal`, `grasp_score` or `ttg_ms` |
| `target_bin` | `int` | `1..4` |
| `capacity_count` | `int` | must equal `25` |
| `trigger_timestamp_ms` | `int` | `>= 0`; `<= now_ms + 1000`; age `<= empty_bin_max_age_ms` |

## Entity: `CommandValidationError` (`ValueError` subclass)

| Attribute | Type | Meaning |
|---|---|---|
| `code` | `str` | machine-readable rejection code returned in the receipt `error_code` |
| `command_id` | `str \| None` | correlation id when the packet exposed a usable `command_id` |
| message (`str(error)`) | `str` | human-readable detail placed in the receipt `message` |

| Code | Raised when |
|---|---|
| `INVALID_PACKET` | default: non-UTF-8/non-JSON payload, non-object packet, missing/blank `command_id`, unsupported or ambiguous action, missing fields, invalid numbers/vectors/bins |
| `PACKET_TOO_LARGE` | payload (or accumulated stream) longer than `max_packet_bytes` |
| `UNSUPPORTED_SCHEMA` | `schema_version != "3.1"` |
| `FUTURE_COMMAND` | `trigger_timestamp_ms > now_ms + 1000` |
| `DEADLINE_EXPIRED` | pick: `now_ms > trigger_timestamp_ms + ttg_ms`; empty-bin: `now_ms - trigger_timestamp_ms > empty_bin_max_age_ms` |

## Entity: `CommandReceipt`

| Field | Type | Notes |
|---|---|---|
| `schema_version` | `str` | always `"3.1"` |
| `receipt_id` | `str` | `uuid4().hex`, unique per receipt |
| `command_id` | `str \| None` | `None` when the packet had no usable id |
| `command_type` | `str \| None` | `"PICK_AND_PLACE"` or `"EMPTY_BIN"` when known |
| `status` | `Literal["accepted","rejected","completed","failed"]` | terminal states are `completed`/`failed` |
| `state` | `RobotDaemonState` | serialized as its `.value` |
| `observed_at_ms` | `int` | `int(time.time() * 1000)` at emission |
| `joint_state` | `dict[str, Any]` | deep copy of the last arm snapshot (`joint_states`, `end_effector_link`, `end_effector_position_m`) |
| `error_code` | `str \| None` | omitted from the payload when `None` |
| `message` | `str \| None` | omitted from the payload when `None` |

Wire framing: one compact JSON object per line (`json.dumps(..., separators=(",", ":"), allow_nan=False)` + `b"\n"`), UTF-8 encoded.

## Entity: `ActiveOperation`

| Field | Type | Notes |
|---|---|---|
| `command` | `RobotCommand` | the admitted command |
| `accepted_at_ms` | `int` | wall-clock acceptance time |
| `deadline_monotonic` | `float` | `time.monotonic() + ttg_ms/1000` (pick) or `+ empty_bin_max_age_ms/1000` (empty bin) |
| `status` | `Literal["accepted","completed","failed"]` | updated at completion |
| `workcell_reference` | `Any` | the workcell the operation was admitted against |

There is at most one `ActiveOperation` at any time; `_active`/`_active_client`/`_active_done` are only mutated while holding `RobotDaemon._lock`.

## Entity: `RobotDaemon` runtime state

| Attribute | Type | Notes |
|---|---|---|
| `config` | `DaemonConfig` | validated settings |
| `_server` | `socket.socket \| None` | the single `AF_INET` loopback listener (`address` exposes `(host, port)`) |
| `_accept_thread` | `threading.Thread` | accept loop, `0.1 s` accept timeout, `_stop` event to exit |
| `_owner_thread` | `threading.Thread` | the only thread that calls `Workcell.step()` |
| `_queue` | `deque[tuple[RobotCommand, socket.socket]]` | drained by the owner thread |
| `_cache` | `OrderedDict[str, dict[str, Any]]` | bounded LRU of receipts keyed by `command_id` |
| `_state` | `RobotDaemonState` | guarded by `_lock` |
| `_snapshot` | `dict[str, Any]` | last `arm.state_snapshot()` |

## Wire protocol (unchanged D09 contract)

1. Client connects to `(127.0.0.1, port)` and sends one UTF-8 JSON packet terminated by `\n`.
2. Server reads at most `max_packet_bytes + 1` bytes, splits on the first `\n`, and rejects an oversized stream with a `rejected` receipt (`error_code == "PACKET_TOO_LARGE"`).
3. `parse_command` validates the packet (see the error-code table) and answers a `rejected` receipt on any failure.
4. On success the daemon reserves the state atomically, emits the `accepted` receipt, then dispatches the operation to the owner thread; the client waits on the same connection for the terminal `completed`/`failed` receipt (deadline or handler failure).

## Per-frame / per-run contracts

- **Per command**: exactly one `accepted`-or-`rejected` receipt, and exactly one terminal `completed`/`failed` receipt for every admitted command.
- **Per daemon**: exactly one listener socket, exactly one owner thread, at most one active operation, at most `receipt_cache_entries` cached receipts.

## Validation matrix (negative cases)

| Input | Expected behaviour |
|---|---|
| `DaemonConfig(bind_host=<anything but "127.0.0.1">)` | `ValueError("bind_host must be exactly 127.0.0.1")` |
| `DaemonConfig(port=True)` / `port=-1` / `port=70000` | `ValueError("port must be an integer between 0 and 65535")` |
| `DaemonConfig(max_packet_bytes=0)` | `ValueError("max_packet_bytes must be a positive integer")` |
| payload `len > max_packet_bytes` | `CommandValidationError(code="PACKET_TOO_LARGE")` |
| `schema_version="3.0"` | `CommandValidationError(code="UNSUPPORTED_SCHEMA")` |
| non-JSON / non-UTF-8 payload | `CommandValidationError(code="INVALID_PACKET")` |
| `EMPTY_BIN` carrying `ttg_ms` or `track_id` | `CommandValidationError` (ambiguous `EMPTY_BIN`) |
| `capacity_count != 25` | `CommandValidationError("capacity_count must equal 25")` |
| `trigger_timestamp_ms > now_ms + 1000` | `CommandValidationError(code="FUTURE_COMMAND")` |
| expired pick / empty-bin command | `CommandValidationError(code="DEADLINE_EXPIRED")` |
| repeated `command_id` | `rejected` receipt with `error_code="DUPLICATE"` |
| command while not `IDLE` | `rejected` receipt with `BUSY`, `ERROR` or `ESTOP` |
| `EMPTY_BIN` without a handler | `rejected` receipt with `UNAVAILABLE` |
| `reset()` without `authorized=True` | `PermissionError` |
| `reset()` from `IDLE` with `authorized=True` | `RuntimeError` |
