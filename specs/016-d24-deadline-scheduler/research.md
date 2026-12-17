# Research: Task D24 - Deadline Equations & Priority Queue Scoring

**Feature**: `016-d24-deadline-scheduler` | **Date**: 2026-12-17 | **Plan**: [plan.md](./plan.md)

## Decision 1 - Downstream reachability exit `X_exit`

**Choice**: Evaluate the D17 operational radial envelope on the item's constant-`(Y_B, Z)` transport line. Let `dy = Y_B - base_y` and `R = 0.85 m`. When `|dy| > R` the whole line is laterally unreachable; otherwise the downstream limit is `x_high = base_x + sqrt(R^2 - dy^2)`. The exit is `X_exit = min(x_high, BELT_DISCHARGE_X_M = 0.90 m)`.

**Why**: D18 already proves that lateral offset and height are invariant under belt transport, so reachability collapses to a one-dimensional `x` interval. Intersecting it with the discharge boundary reuses both D17 and D18 constants instead of inventing a new pick-zone constant.

**Rejected**: Hard-coding `X_exit = 0.90 m` (ignores lateral reach), using the conservative `CONVEYOR_PICK_ZONE_X_RANGE_M` upper bound `0.05 m` (would reject most of the usable belt and contradicts D18's discharge-bounded window), and running D17 IK per item (too slow for `< 1.0 ms`).

## Decision 2 - Effective conveyor velocity safeguard

**Choice**: `v_eff = v_x` when `v_x > epsilon` (`1e-3 m/s`), otherwise `v_eff = nominal 0.25 m/s`; then clamp into `[0.1, 0.5] m/s`. A negative `v_x` therefore falls back to nominal and an over-speed estimate is capped at the belt maximum.

**Why**: A stalled or reversed Kalman velocity would otherwise divide by ~0 (infinite `ttg_ms`) or yield a negative time. The nominal prior is exactly the D23 Kalman anchor, so the safeguard is consistent with upstream state estimation. Clamping at `0.5 m/s` is the roadmap belt limit and prevents an under-estimated `ttg_ms` from a jitter spike.

**Rejected**: Rejecting stalled tracks outright (they may simply be a Kalman dropout and are still physically moving at belt speed) and using an unclamped raw `v_x` (non-finite/negative deadlines).

## Decision 3 - Slack definition and defaults

**Choice**: `slack_ms = ttg_ms - execution_time_min_ms - safety_margin_ms` with `execution_time_min_ms = 250.0` and `safety_margin_ms = 100.0` as documented initial defaults. A candidate is feasible when `slack_ms >= 0`. `time_to_grasp_ms` is an alias of `ttg_ms`.

**Why**: `ttg_ms` is the physical travel time to the exit; `T_exec_min` is the minimum approach/execution duration; `T_margin` protects against latency jitter. Subtracting both is the exact roadmap feasibility rule. Positive default values prevent the arm from accepting a target it cannot reach before discharge.

**Rejected**: Comparing raw `ttg_ms` to zero (ignores execution time and the 50 ms latency budget) and making `T_exec_min` a function of IK time (D16 IK is `< 1 ms`; the dominant cost is the grasp motion, not the solve).

## Decision 4 - Gating precedence and reason codes

**Choice**: Evaluate in this fixed order: (1) `operational_stream == 0` -> `BYPASS_RESIDUE`; (2) lateral `Y_B` outside the belt width or `|Y_B - base_y| > R` -> `OUT_OF_WORKSPACE`; (3) `X_B > X_exit` -> `BEYOND_DISCHARGE`; (4) missing/unusable D22 descriptor -> `NO_VALID_GRASP`; (5) `slack_ms < 0` -> `DEADLINE_MISSED`. All non-queued tracks appear once in `rejected_tracks`.

**Why**: Residue routing must be independent of deadline math. A lateral impossibility is physically unfixable at any time, so it outranks a temporary overshoot. A missing grasp descriptor is a perception failure that should not be masked by a deadline reason. `DEADLINE_MISSED` is last because it is the only reason that depends on the computed slack.

**Rejected**: Evaluating deadline first (would label a residue or lateral miss as a timing problem) and silently dropping residue (Reza's event bus needs the explicit bypass record).

## Decision 5 - Composite urgency score

**Choice**: `deadline_urgency = clamp01(1 - slack_ms / urgency_horizon_ms)` with `urgency_horizon_ms = 2000.0`; `urgency_score = (w_deadline * deadline_urgency + w_grasp * grasp_score + w_depth * depth_confidence) / (w_deadline + w_grasp + w_depth)` with defaults `0.70 / 0.20 / 0.10`. The score is clamped to `[0, 1]`.

**Why**: Earliest-deadline-first must dominate, but a marginal grasp or a low depth confidence should break near-ties in favour of the item the suction gripper can actually pick. Normalising by the weight sum guarantees a bounded score regardless of the operator's weight choice.

**Rejected**: Pure `ttg_ms` sorting (ignores graspability and contradicts the requested composite urgency), multiplicative products (a zero grasp score would erase a real deadline), and unbounded weighted sums (violates the bounded-score requirement).

## Decision 6 - Deterministic tie-breaking

**Choice**: Stable sort by the key `(-urgency_score, ttg_ms, track_id)`. Equal scores go to the tighter deadline; equal deadlines go to the smaller `track_id`. Rank is assigned `1..N` after sorting.

**Why**: `track_id` is the persistent D23 identity, so the ordering is reproducible across frames, processes and repeated runs. This is required for byte-identical schedules and Gate 5 evidence.

**Rejected**: Relying on Python dict/set iteration order, random tie-breaking, and using `id()`/object order (non-deterministic across runs).

## Decision 7 - Schema v3.1 payload shape

**Choice**: `DeadlineScheduleFrame.to_dict()` emits `schema_version: "3.1"`, `frame_id`, `timestamp_s`, `ordered_queue` (each `ScheduledCandidate` with `track_id`, `operational_stream`, `ttg_ms`, `slack_ms`, `urgency_score`, `grasp_position_mm {x,y,z}`, `grasp_normal {nx,ny,nz}`, plus diagnostics), `rejected_tracks` (with `reason` codes), `bypassed_tracks` (the residue subset) and counts. `to_json()` is provided.

**Why**: Reza's daemon needs `ttg_ms` and the grasp pose in exactly the `PICK_AND_PLACE` field names. Keeping the bypass subset as a view of `rejected_tracks` gives one source of truth while still making residue routing explicit.

**Rejected**: Emitting only a bare list of candidates (no rejection evidence) and renaming `ttg_ms`/`grasp_position_mm` (would break the v3.1 contract).

## Decision 8 - Latency strategy

**Choice**: Pure scalar arithmetic per track, one `math.hypot` for the radial distance, no NumPy array allocation, no JSON encoding on the hot path (`to_dict` is only called by the caller/tests), and one `list.sort` per frame.

**Why**: 15 tracks require ~15 arithmetic passes and one sort, which stays far below `1.0 ms`. JSON encoding is deferred so the scheduler itself is measured against the budget.

**Rejected**: Building a NumPy matrix per frame (allocation overhead dominates at 15 items) and serializing inside `schedule_frame` (moves the JSON cost into the measured path).

## Open Items

- `execution_time_min_ms = 250.0`, `safety_margin_ms = 100.0`, `urgency_horizon_ms = 2000.0` and the `0.70/0.20/0.10` weights are initial D24 defaults. Empirical finalisation belongs to D43/D47, not D24.
- D25 (integrated mid-point `>= 20 FPS` benchmark and Gate 5 summary) is deliberately not covered by this research or the plan.

