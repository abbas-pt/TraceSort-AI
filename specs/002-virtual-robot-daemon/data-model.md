# D09 Data Model: Virtual Robot Daemon

## Daemon Configuration

| Field | Type / value | Meaning |
|---|---|---|
| `bind_host` | constant `127.0.0.1` | IPv4 interface for the command socket; never user-configurable |
| `port` | integer `0..65535`, default `8765` | Local port; `0` requests an ephemeral port for tests |
| `max_packet_bytes` | positive integer, default `65536` | Maximum size of one command JSON packet |
| `accept_timeout_ms` | positive integer, `100` | Upper bound for returning the command acceptance/rejection receipt |
| `ipc_transport_budget_ms` | `2` | Local socket transport budget, measured separately from workcell execution |
| `receipt_cache_entries` | positive integer, default `256` | Maximum recent command IDs/receipts retained for retry deduplication |
| `empty_bin_max_age_ms` | positive integer, default `30000` | Maximum age of an empty-bin trigger timestamp; pick packets use their own `ttg_ms` deadline |

No command database or persistent operation store is added. Recent command IDs and receipts may be held in a bounded in-memory cache to make retries safe.

## Daemon State

`RobotDaemonState` has exactly five public values:

| State | Meaning | Accepts motion commands? |
|---|---|---:|
| `IDLE` | No workcell operation is active | Yes |
| `EXECUTING_PICK` | One pick command is active | No |
| `EMPTYING_BIN` | One bin-emptying command is active | No |
| `ERROR` | An operation failed or exceeded its deadline | No, until authorized local reset |
| `ESTOP` | Local emergency stop is latched | No, until authorized local reset |

### State Transitions

| Current state | Event | Next state | Outcome |
|---|---|---|---|
| `IDLE` | Valid pick accepted | `EXECUTING_PICK` | Emit acceptance receipt |
| `IDLE` | Valid bin-empty accepted and handler available | `EMPTYING_BIN` | Emit acceptance receipt |
| `IDLE` | Valid bin-empty but no handler available | unchanged | Emit `rejected` receipt (`UNAVAILABLE`) |
| `EXECUTING_PICK` | Workcell confirms completion | `IDLE` | Emit terminal `completed` receipt |
| `EMPTYING_BIN` | Handler confirms completion | `IDLE` | Emit terminal `completed` receipt |
| Active state | Handler fault or command deadline expires | `ERROR` | Emit terminal `failed` receipt |
| Any non-`ESTOP` state | Local emergency-stop signal | `ESTOP` | Latch stop; reject motion commands |
| `ERROR` or `ESTOP` | Authorized local reset after cause cleared | `IDLE` | Clear active operation; do not replay it |
| Any non-`IDLE` state | New motion command | unchanged | Emit `rejected` receipt (`BUSY`, `ERROR`, or `ESTOP`) |

## Command Packet

One command contains a v3.1 packet and unique `command_id`.

### `PICK_AND_PLACE`

Required fields are the exact roadmap fields: `schema_version: "3.1"`, `command_id`, `track_id`, `target_bin` (`1..4`), `grasp_position_mm` (`x`, `y`, `z`), `grasp_normal` (`nx`, `ny`, `nz`), `grasp_score` (`0..1`), `trigger_timestamp_ms`, and positive `ttg_ms`. The command type is inferred from the pick-specific field set; there is no extra `action` field. `track_id` is preserved as a non-negative integer or non-empty string. Coordinates are finite numbers. A zero-length normal is rejected. The D09 plan assumes the grasp point and normal use robot base frame `{R1}`.

### `EMPTY_BIN`

Required fields: `schema_version: "3.1"`, `command_id`, `action: "EMPTY_BIN"`, `target_bin` (`1..4`), `capacity_count: 25`, and `trigger_timestamp_ms`. The physical operation is complete only after the handler confirms it.

## Active Operation

| Field | Meaning |
|---|---|
| `command_id` | Correlation and deduplication key |
| `command_type` | `PICK_AND_PLACE` or `EMPTY_BIN` |
| `accepted_at_ms` | Receipt time using Unix epoch milliseconds |
| `deadline_monotonic` | Internal monotonic deadline derived from packet freshness and `ttg_ms` |
| `workcell_reference` | Existing single `Workcell`; its client, UR5, item, and gripper remain the simulation resources |
| `status` | `accepted`, `completed`, or `failed` |

Only one operation may be active. The D09 synthetic scene maps a valid track command to the single current workcell item; multi-track association remains outside this feature.

## Execution Receipt

Every response is a JSON object with:

| Field | Meaning |
|---|---|
| `schema_version` | `"3.1"` |
| `receipt_id` | Unique ID for this response record |
| `command_id` | Original request ID; `null` only when the request did not contain a valid ID |
| `command_type` | Validated command type, when recognizable |
| `status` | `accepted`, `rejected`, `completed`, or `failed` |
| `state` | Current `RobotDaemonState` |
| `observed_at_ms` | Receipt snapshot time in Unix epoch milliseconds |
| `joint_state` | JSON-serializable snapshot from `UR5Arm.state_snapshot()` |
| `error_code` | Optional stable error identifier for rejected/failed outcomes |
| `message` | Optional concise diagnostic safe for the local caller |

An accepted operation emits an immediate `accepted` receipt and later exactly one terminal `completed` or `failed` receipt on the same client connection. Rejected commands emit one `rejected` receipt. A packet without a valid `command_id` receives `command_id: null` and a generated `receipt_id`. A joint snapshot uses the existing field names `joint_states`, `end_effector_link`, and `end_effector_position_m`; each joint includes `name`, `position_rad`, and `velocity_rad_s`.

## Workcell Ownership

- The daemon owns and closes the `Workcell` it creates.
- One daemon control loop calls `Workcell.step()` and reads `UR5Arm.state_snapshot()`; socket request threads do not call PyBullet.
- `Workcell` continues to own `SuctionGripper`, its constraint ID, slip checks, and release/cleanup.
- The existing `simulation.run` autonomous demo, factory signature, field ordering, and D01-D08 test behavior remain unchanged.
- Bin-emptying is an injected operation handler. The D09 default may report `UNAVAILABLE`; D35 supplies physical secondary-arm behavior and confirmed counter reset.
