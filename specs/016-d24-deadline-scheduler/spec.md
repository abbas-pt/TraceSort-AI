# Feature Specification: Task D24 - Velocity-Based Interception Deadline Equations & Deterministic Priority Queue Scoring

**Feature Branch**: `016-d24-deadline-scheduler`

**Created**: 2026-12-17

**Status**: Implemented - D24 verification complete (`267/267` project tests: `257` existing D01-D23 plus `10` new D24 tests, zero failures). Velocity-based `ttg_ms`/`slack_ms`, deadline feasibility gating, deterministic composite urgency ranking, schema v3.1 event emission and the `< 1.0 ms` per-frame budget for 15 tracks are verified. D25 (integrated `>= 20 FPS` benchmark, Gate 5 summary report) remains out of scope.

**Input**: User description: "Task D24 - Velocity-based interception deadline equations (`ttg_ms`), deadline feasibility and margin gating, and deterministic composite priority-queue urgency ranking with schema v3.1 event emission in `simulation/deadline_scheduler.py`, integrating D23 `TrackedObjectState`, D17 workspace bounds (`R = 0.85 m`), D18 moving-frame interception window and D22 3D grasp descriptors, verified by `tests/test_d24_deadline_scheduler.py` with zero regressions to all 257 existing tests. Single picking arm only, zero SQLite databases. Do not implement D25."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Exact velocity-based time-to-go and deadline slack (Priority: P1)

Each tracked item carries a Kalman-filtered conveyor-axis velocity `v_x` and a metric position `(X_B, Y_B, Z)` in the belt transport frame. For every live track the scheduler computes the remaining travel distance to the downstream reachability exit `dX_rem = X_exit - X_B`, the raw time-to-go `ttg_ms = 1000 * dX_rem / v_eff`, and the deadline slack `slack_ms = ttg_ms - T_exec_min - T_margin`. `v_eff` is the measured `v_x` anchored into the roadmap belt-speed band, with a nominal-speed safeguard whenever the estimate stalls or reverses (`v_x <= epsilon`). The numbers are closed-form and must match an independent hand calculation to floating-point tolerance.

**Why this priority**: `ttg_ms` is a required schema v3.1 `PICK_AND_PLACE` field. An incorrect time-to-go silently makes the arm chase items that have already left the interception window, which is exactly the failure Gate 5 must exclude.

**Independent Test**: Instantiate `TrackedObjectState` records at a fixed `X_B` for `v_x in [0.15, 0.35] m/s`, compute the deadline, and compare `dX_rem`, `ttg_ms` and `slack_ms` against the closed-form equations; confirm a faster belt strictly tightens `ttg_ms`, and a stalled/reversed `v_x` falls back to the nominal `v_b = 0.25 m/s` instead of producing infinity.

**Acceptance Scenarios**:

1. **Given** a track at `X_B = 0.20 m` on the belt centreline with `v_x = 0.25 m/s`, **When** the deadline is computed, **Then** `X_exit = 0.90 m`, `dX_rem = 0.70 m`, `ttg_ms = 2800.0 ms` and `slack_ms = 2800.0 - T_exec_min - T_margin`.
2. **Given** the same start position across `v_x = 0.15, 0.20, 0.25, 0.30, 0.35 m/s`, **When** each deadline is computed, **Then** `ttg_ms` equals `1000 * 0.70 / v_x` to `1e-6 ms` and is strictly decreasing in `v_x`.
3. **Given** `v_x = 0.0` (stall) or `v_x < 0` (reversal) from the Kalman filter, **When** the deadline is computed, **Then** the effective velocity is the nominal `0.25 m/s` and the reported `ttg_ms` is finite and positive.

---

### User Story 2 - Deadline feasibility and margin gating with structured reasons (Priority: P2)

Before any item enters the picking queue it must be provably catchable. The scheduler rejects items whose `slack_ms < 0` (`DEADLINE_MISSED`), items already past the downstream reachability exit `X_B > X_exit` (`BEYOND_DISCHARGE`), laterally unreachable `Y_B` (`OUT_OF_WORKSPACE`), and items without a usable D22 3D grasp descriptor (`NO_VALID_GRASP`). Stream 0 (`residue_debris`) items are routed cleanly as `BYPASS_RESIDUE` and never enter the active picking queue. The single picking arm must never receive an uncatchable or ungraspable target.

**Why this priority**: The roadmap explicitly forbids the arm chasing items that cannot be reached in time. Deterministic, machine-readable reason codes are how Reza's event bus and the operator console explain why an item was skipped.

**Independent Test**: Build one frame containing a residue item, a negative-slack item, an overshoot item, an out-of-workspace item, a descriptor-less item and one feasible item; assert exactly one candidate is queued and every other track carries the expected reason code.

**Acceptance Scenarios**:

1. **Given** an item with `slack_ms < 0`, **When** the frame is scheduled, **Then** it is rejected with `DEADLINE_MISSED` and never appears in `ordered_queue`.
2. **Given** an item with `X_B > X_exit`, **When** the frame is scheduled, **Then** it is rejected with `BEYOND_DISCHARGE`.
3. **Given** an item whose `Y_B` lies outside the belt width or whose constant-`Y` line is radially unreachable, **When** the frame is scheduled, **Then** it is rejected with `OUT_OF_WORKSPACE`.
4. **Given** an `operational_stream == 0` item regardless of its deadline, **When** the frame is scheduled, **Then** it is routed as `BYPASS_RESIDUE` with zero queue entries.
5. **Given** an item with no D22 `grasp_descriptor` (or a descriptor without a finite `grasp_score`), **When** the frame is scheduled, **Then** it is rejected with `NO_VALID_GRASP`.

---

### User Story 3 - Deterministic composite urgency ranking with tie-breaking (Priority: P3)

Feasible operational candidates (`operational_stream` 1-4) are ranked by a bounded composite urgency score that combines earliest-deadline-first urgency (tightest positive `ttg_ms`), `grasp_score`, and `depth_confidence`. Ordering is fully deterministic: equal scores fall back to the tighter `ttg_ms`, then to the smaller `track_id`. When 4-6 items enter together at different `X_B` and speeds, the item closest to its exit deadline ranks ahead of upstream items.

**Why this priority**: The priority queue is the handoff to Reza's D24 consumer and the arm's pick dispatcher. Non-determinism would produce flapping between items and non-reproducible Gate 5 evidence.

**Independent Test**: Schedule 5 items with identical grasp/depth scores but different `X_B` and `v_x`; assert queue order is ascending `ttg_ms`. Add two items with identical `ttg_ms`, grasp and depth scores but different `track_id`; assert the smaller `track_id` ranks first on repeated calls.

**Acceptance Scenarios**:

1. **Given** five feasible items with identical descriptor scores and distinct `ttg_ms`, **When** the frame is scheduled, **Then** `ordered_queue` is sorted by ascending `ttg_ms`.
2. **Given** two feasible items with identical scores and identical `ttg_ms`, **When** the frame is scheduled twice, **Then** both schedules are byte-identical and the smaller `track_id` is ranked first.
3. **Given** one item with a better grasp score but a materially looser deadline, **When** the frame is scheduled, **Then** the composite score remains bounded to `[0, 1]` and the deadline weight dominates for an equal grasp/depth profile.

---

### User Story 4 - Schema v3.1 event payload and sub-millisecond per-frame latency (Priority: P4)

Every frame emits a deterministic, JSON-serializable `DeadlineScheduleFrame` containing `frame_id`, `timestamp_s`, `ordered_queue` (with `track_id`, `operational_stream`, `ttg_ms`, `slack_ms`, `urgency_score`, `grasp_position_mm`, `grasp_normal`), `rejected_tracks` with reason codes, and `schema_version == "3.1"`. Scheduling 15 tracked objects must complete in `< 1.0 ms` per frame on the local CPU so the `<= 50 ms` end-to-end budget survives.

**Why this priority**: A field mismatch silently breaks Reza's daemon, and a slow scheduler destroys the D25 FPS target and Gate 5 latency sign-off.

**Independent Test**: Schedule 15 tracks, `json.dumps`/`json.loads` the payload, assert the required keys and types, assert `schema_version == "3.1"`, and measure warmed per-frame latency over repeated frames with the median `< 1.0 ms`.

**Acceptance Scenarios**:

1. **Given** a scheduled frame, **When** `to_dict()` is serialized with `json.dumps`, **Then** the payload round-trips unchanged, `schema_version == "3.1"`, and every queued candidate exposes all required v3.1 fields.
2. **Given** 15 tracked objects, **When** the scheduler is warmed and timed over 30 consecutive frames, **Then** the median per-frame scheduling latency is `< 1.0 ms`.

---

### Edge Cases

- `v_x` exactly zero, negative, or below the `epsilon` floor: nominal-speed safeguard, never division by zero.
- `v_x` above the roadmap maximum `0.5 m/s`: clamped into the belt band so `ttg_ms` cannot be under-estimated.
- `dX_rem <= 0`: reported as `BEYOND_DISCHARGE` before any slack is evaluated.
- `Y_B` outside `[-BELT_WIDTH/2, +BELT_WIDTH/2]` or a constant-`Y` line whose radial distance from the UR5 base exceeds `R = 0.85 m`: `OUT_OF_WORKSPACE`.
- `grasp_descriptor` present but missing a finite `grasp_score`: treated as `NO_VALID_GRASP`.
- `grasp_descriptor` lacking `grasp_position_mm`/`grasp_normal`: the tracked metric position and the tool-down normal `(0, 0, 1)` are used so the v3.1 payload stays complete.
- Duplicate `track_id` values in one frame: `ValueError` (the D23 contract guarantees uniqueness among live tracks).
- Non-finite or malformed configuration (`T_exec_min < 0`, `T_margin < 0`, non-positive scoring horizon, negative weights, zero weight sum): `ValueError`.
- Empty track list: a valid frame with empty `ordered_queue` and empty `rejected_tracks`.
- Latency measured on a cold interpreter is excluded; the measurement is warmed, as with D16/D21/D23 budgets.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The implementation MUST provide `simulation/deadline_scheduler.py` with the public API documented in `contracts/deadline_scheduler_api.md`, consuming `simulation.bytetrack_filter.TrackedObjectState` read-only.
- **FR-002**: The scheduler MUST compute `dX_rem = X_exit - X_B` with `X_exit` derived from the D17 `R = 0.85 m` radial envelope intersected with the D18 belt discharge boundary `x <= 0.90 m`, evaluated on the item's constant `(Y_B, Z)` transport line.
- **FR-003**: The scheduler MUST compute `ttg_ms = 1000 * max(dX_rem, 0) / v_eff`, where `v_eff` is `v_x` when `v_x > epsilon`, otherwise the nominal `v_b = 0.25 m/s`, clamped into the roadmap belt band `[0.1, 0.5] m/s`.
- **FR-004**: The scheduler MUST compute `slack_ms = ttg_ms - T_exec_min - T_margin` with validated, documented default values for `T_exec_min` and `T_margin`, and MUST expose `time_to_grasp_ms` as an alias of `ttg_ms`.
- **FR-005**: The scheduler MUST expose the D18 integration as deadline-from-window conversion: given an `InterceptionWindow`, the deadline MUST report the window's exit time as `ttg_ms` and the window's `command_deadline_s` as a diagnostic.
- **FR-006**: The scheduler MUST route `operational_stream == 0` tracks as `BYPASS_RESIDUE` without queueing them.
- **FR-007**: The scheduler MUST reject, with structured reason codes, `slack_ms < 0` (`DEADLINE_MISSED`), `X_B > X_exit` (`BEYOND_DISCHARGE`), laterally unreachable `Y_B` (`OUT_OF_WORKSPACE`) and missing/unusable D22 grasp descriptors (`NO_VALID_GRASP`).
- **FR-008**: The scheduler MUST rank feasible `operational_stream` 1-4 candidates with a deterministic, bounded composite urgency score combining a deadline/urgency term from the tightest positive `ttg_ms`, `grasp_score` and `depth_confidence`, with deterministic tie-breaking on tighter `ttg_ms` then smaller `track_id`.
- **FR-009**: The scheduler MUST emit a `DeadlineScheduleFrame` with `schema_version == "3.1"`, `frame_id`, `timestamp_s`, `ordered_queue`, and `rejected_tracks`, where every queued `ScheduledCandidate` exposes `track_id`, `operational_stream`, `ttg_ms`, `slack_ms`, `urgency_score`, `grasp_position_mm` and `grasp_normal`.
- **FR-010**: Every emitted payload MUST be JSON-serializable via `json.dumps` and deterministic for identical input frames.
- **FR-011**: A warmed per-frame schedule for 15 tracked objects MUST complete in `< 1.0 ms` on the local CPU.
- **FR-012**: The implementation MUST NOT modify D01-D23 modules, MUST NOT introduce a second picking arm, MUST NOT create or touch a SQLite database, and MUST NOT implement D25 (integrated `>= 20 FPS` run and Gate 5 summary report). Invalid arguments raise `ValueError`.

### Key Entities *(include if feature involves data)*

- **DeadlineSchedulerConfig**: Validated D24 parameters - nominal belt speed, velocity epsilon/floor/ceiling, `T_exec_min`, `T_margin`, urgency horizon, the three composite weights, belt half-width, discharge boundary, D17 reach radius and base mount.
- **InterceptionDeadline**: Per-track analytic deadline - metric position, measured and effective velocity, `dX_rem`, `X_exit`, `ttg_ms`/`time_to_grasp_ms`, `slack_ms`, radial distance and constant-`Y` reachability.
- **ScheduledCandidate**: One ranked feasible pick - rank, `track_id`, `operational_stream`, `ttg_ms`, `slack_ms`, `urgency_score`, `grasp_position_mm`, `grasp_normal`, `grasp_score`, `depth_confidence` and supporting metrics.
- **RejectedTrack**: One non-queued track - `track_id`, `operational_stream`, reason code (`BYPASS_RESIDUE`, `DEADLINE_MISSED`, `BEYOND_DISCHARGE`, `OUT_OF_WORKSPACE`, `NO_VALID_GRASP`), deadline diagnostics and a human-readable detail.
- **DeadlineScheduleFrame**: Per-frame schema v3.1 event - frame id, timestamp, ordered queue, rejected tracks, bypassed view and counts.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: `ttg_ms` and `slack_ms` match the closed-form equations to `1e-6 ms` across `v_x in [0.15, 0.35] m/s`, with monotone tightening as belt speed rises and a finite nominal-speed fallback for stalls/reversals.
- **SC-002**: Every gating scenario produces the expected structured reason code, and Stream 0 never enters the active queue.
- **SC-003**: Multi-item schedules rank by earliest deadline with deterministic `track_id` tie-breaking, byte-identical on repeated runs.
- **SC-004**: The emitted payload is schema v3.1 compatible, JSON round-trippable and carries every required field.
- **SC-005**: Warmed per-frame scheduling latency for 15 tracked objects is `< 1.0 ms`.
- **SC-006**: The full project pytest suite (all `257` existing D01-D23 tests plus the new D24 tests) passes with zero failures and no new Pylance/type diagnostics.
- **SC-007**: `simulation/reports/d24_deadline_scheduler_report.md` records the executed verification evidence (analytic deadlines, gating, ordering, JSON and latency).

## Assumptions

- D23 `TrackedObjectState.position_mm` and `velocity_mps` are expressed in the D18 belt transport frame in which the 0.90 m discharge boundary and `[-0.25, +0.25] m` belt width are defined (`{B}` and `{R1}` axes are parallel; the mount offset is a D06/D18 workcell constant).
- D17 `WorkspaceEnvelope` with `R = 0.85 m` is the authority for downstream reachability; D24 never re-derives link lengths or runs IK.
- D22 grasp descriptors are the only valid source of `grasp_position_mm`, `grasp_normal`, `grasp_score` and `depth_confidence`; a track without one is not pickable.
- `T_exec_min`, `T_margin`, the urgency horizon and the composite weights are documented D24 initial defaults (like the D22 Open Item #3 values), not empirically tuned for D47.
- All work runs on the local Windows laptop, CPU only, offline, zero budget, with the existing NumPy stack and no new dependency.

