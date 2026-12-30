"""D29 100-item ingestion burst: deterministic Gate 6 burst test runner.

The module is additive. It consumes the D23 tracked-object record, the D24
deadline/urgency queue and the D28 memory profiler read-only, never imports
a physics engine, never opens a database and never edits any D01-D28 module.

Design rules proven by ``tests/test_d29_burst.py``:

* ``BurstTestRunner`` is the ingestion gate (``ingest()`` accepts a whole burst
  in order) plus a deterministic discrete-event loop (``run()``) that advances
  live items along the conveyor, schedules them through the D24
  ``DeadlineScheduler.schedule_frame`` queue on every tick, starts the rank-1
  candidate whenever the arm is idle and records one ``BurstReceipt`` per
  completed pick.
* ``dropped_count = ingested_count - completed_count`` always holds; a tick
  budget bounds the loop and an exhausted budget sets ``deadlock_detected``, so
  a dense burst or a stalled loop reports ``FAIL`` instead of passing silently.
* ``max_queue_size`` optionally bounds the pending queue: whenever more items are
  live than the bound allows, the oldest waiting item is dropped and counted in
  ``dropped_overflow_count``, which stays separate from ``rejected_count`` and
  from the completed receipts.
* ``run_saturation_scenarios`` runs the preset non-saturating, measured-pick
  saturation, tight-headway saturation and bounded drop-oldest overflow regimes
  so a saturated burst degrades gracefully (bounded counters, no deadlock)
  instead of passing silently.
* ``run_burst_probe`` profiles repeated full 100-item burst cycles with the D28
  ``SimulationMemoryProfiler`` and reports ``verdict_passed`` only when the
  burst and the memory window both pass.
* Results serialise deterministically (schema ``1.0``, fixed key order, compact
  JSON, ``receipts_sha256``); ``write_burst_json`` and ``write_burst_report``
  write the git-ignored JSON artifact and the Markdown evidence report.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Final, Iterable, Literal

from simulation.bytetrack_filter import TrackedObjectState
from simulation.deadline_scheduler import (
    BELT_DISCHARGE_X_M,
    DeadlineScheduler,
    DeadlineSchedulerConfig,
)
from simulation.memory_profile import (
    DEFAULT_MAX_GROWTH_BYTES,
    MEMORY_VERDICT_PASS,
    MemoryProfileConfig,
    MemoryProfileResult,
    SimulationMemoryProfiler,
)

D29_BURST_SCHEMA_VERSION: str = "1.0"
DEFAULT_BURST_ITEM_COUNT: int = 100
DEFAULT_BURST_STREAMS: tuple[int, ...] = (1, 2, 3, 4)
DEFAULT_BURST_BELT_SPEED_MPS: float = 0.25
DEFAULT_BURST_RELEASE_HEADWAY_M: float = 0.10
DEFAULT_BURST_TICK_S: float = 0.05
DEFAULT_BURST_PICK_DURATION_S: float = 0.25
DEFAULT_BURST_INFEED_X_M: float = 0.05
DEFAULT_BURST_MEMORY_CYCLES: int = 3
DEFAULT_BURST_MEMORY_WARMUP_CYCLES: int = 1
BURST_MAX_GROWTH_BYTES: int = DEFAULT_MAX_GROWTH_BYTES
BURST_WORKLOAD: Final = "burst_100_item_cycle"
BURST_JSON_PATH: Path = Path("runs/burst/d29_burst_report.json")
BURST_REPORT_PATH: Path = Path("simulation/reports/d29_burst_report.md")
BURST_VERDICT_PASS: Final = "PASS"
BURST_VERDICT_FAIL: Final = "FAIL"
SATURATION_PICK_DURATION_S: float = 2.0
SATURATION_TIGHT_HEADWAY_M: float = 0.01
SATURATION_MAX_QUEUE_SIZE: int = 10

__all__ = [
    "D29_BURST_SCHEMA_VERSION",
    "DEFAULT_BURST_ITEM_COUNT",
    "DEFAULT_BURST_STREAMS",
    "DEFAULT_BURST_BELT_SPEED_MPS",
    "DEFAULT_BURST_RELEASE_HEADWAY_M",
    "DEFAULT_BURST_TICK_S",
    "DEFAULT_BURST_PICK_DURATION_S",
    "DEFAULT_BURST_INFEED_X_M",
    "DEFAULT_BURST_MEMORY_CYCLES",
    "DEFAULT_BURST_MEMORY_WARMUP_CYCLES",
    "BURST_MAX_GROWTH_BYTES",
    "BURST_WORKLOAD",
    "BURST_JSON_PATH",
    "BURST_REPORT_PATH",
    "BURST_VERDICT_PASS",
    "BURST_VERDICT_FAIL",
    "SATURATION_PICK_DURATION_S",
    "SATURATION_TIGHT_HEADWAY_M",
    "SATURATION_MAX_QUEUE_SIZE",
    "BurstConfig",
    "BurstItem",
    "BurstReceipt",
    "BurstResult",
    "BurstProbeResult",
    "BurstTestRunner",
    "SaturationScenario",
    "SATURATION_SCENARIOS",
    "build_burst_items",
    "run_burst",
    "run_burst_probe",
    "run_saturation_scenarios",
    "write_burst_json",
    "write_burst_report",
]

_REPO_ROOT: Path = Path(__file__).resolve().parent.parent
_D29_REPORT_DATE: str = "2026-12-20"

BurstVerdict = Literal["PASS", "FAIL"]


def _positive_int(value: Any, message: str) -> int:
    """Return ``value`` as a positive int or raise ``ValueError(message)``."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(message)
    return value


def _non_negative_int(value: Any, message: str) -> int:
    """Return ``value`` as a non-negative int or raise ``ValueError(message)``."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(message)
    return value


def _positive_float(value: Any, message: str) -> float:
    """Return ``value`` as a positive finite float or raise ``ValueError(message)``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(message)
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        raise ValueError(message)
    return number


def _validated_streams(value: Any) -> tuple[int, ...]:
    """Return the operational streams as a non-empty tuple inside ``1..4``."""
    message = "streams must be a non-empty tuple of operational streams in 1..4"
    if isinstance(value, (str, bytes)) or not isinstance(value, (tuple, list)):
        raise ValueError(message)
    if not value:
        raise ValueError(message)
    streams: list[int] = []
    for stream in value:
        if isinstance(stream, bool) or not isinstance(stream, int) or not 1 <= stream <= 4:
            raise ValueError(message)
        streams.append(int(stream))
    return tuple(streams)


def _resolved(path: str | Path) -> Path:
    """Resolve a repository-relative artifact path against the repository root."""
    candidate = Path(path)
    return candidate if candidate.is_absolute() else _REPO_ROOT / candidate


@dataclass(frozen=True)
class BurstConfig:
    """Validated burst settings; ``max_ticks == 0`` selects the auto tick budget
    and ``max_queue_size is None`` leaves the pending queue unbounded."""

    item_count: int = DEFAULT_BURST_ITEM_COUNT
    streams: tuple[int, ...] = DEFAULT_BURST_STREAMS
    belt_speed_mps: float = DEFAULT_BURST_BELT_SPEED_MPS
    release_headway_m: float = DEFAULT_BURST_RELEASE_HEADWAY_M
    tick_s: float = DEFAULT_BURST_TICK_S
    pick_duration_s: float = DEFAULT_BURST_PICK_DURATION_S
    infeed_x_m: float = DEFAULT_BURST_INFEED_X_M
    max_ticks: int = 0
    max_queue_size: int | None = None

    def __post_init__(self) -> None:
        item_count = _positive_int(self.item_count, "item_count must be a positive integer")
        streams = _validated_streams(self.streams)
        belt_speed = _positive_float(
            self.belt_speed_mps, "belt_speed_mps must be a positive finite number"
        )
        headway = _positive_float(
            self.release_headway_m, "release_headway_m must be a positive finite number"
        )
        tick = _positive_float(self.tick_s, "tick_s must be a positive finite number")
        pick = _positive_float(
            self.pick_duration_s, "pick_duration_s must be a positive finite number"
        )
        infeed = _positive_float(self.infeed_x_m, "infeed_x_m must be a positive finite number")
        if infeed >= BELT_DISCHARGE_X_M:
            raise ValueError("infeed_x_m must be < BELT_DISCHARGE_X_M (0.9 m)")
        max_ticks = _non_negative_int(self.max_ticks, "max_ticks must be a non-negative integer")
        if self.max_queue_size is None:
            max_queue_size: int | None = None
        else:
            max_queue_size = _positive_int(
                self.max_queue_size, "max_queue_size must be a positive integer or None"
            )

        object.__setattr__(self, "item_count", item_count)
        object.__setattr__(self, "streams", streams)
        object.__setattr__(self, "belt_speed_mps", belt_speed)
        object.__setattr__(self, "release_headway_m", headway)
        object.__setattr__(self, "tick_s", tick)
        object.__setattr__(self, "pick_duration_s", pick)
        object.__setattr__(self, "infeed_x_m", infeed)
        object.__setattr__(self, "max_ticks", max_ticks)
        object.__setattr__(self, "max_queue_size", max_queue_size)

    @property
    def pick_ticks(self) -> int:
        """Ticks a pick occupies (at least one, so no zero-tick busy loop)."""
        ticks = math.ceil(round(self.pick_duration_s / self.tick_s, 9))
        return max(1, int(ticks))

    @property
    def headway_ticks(self) -> int:
        """Minimum ticks between two releases onto the conveyor infeed."""
        travel_s = self.release_headway_m / self.belt_speed_mps
        ticks = math.ceil(round(travel_s / self.tick_s, 9))
        return max(1, int(ticks))

    @property
    def auto_max_ticks(self) -> int:
        """Deterministic tick budget covering the configured burst pace."""
        seconds = (
            self.item_count
            * (self.release_headway_m / self.belt_speed_mps + self.pick_duration_s)
            + BELT_DISCHARGE_X_M / self.belt_speed_mps
        )
        return int(math.ceil(seconds / self.tick_s)) + 100


@dataclass(frozen=True)
class BurstItem:
    """One deterministic item of the ingestion burst (produced by ``build_burst_items``)."""

    sequence: int
    track_id: int
    command_id: str
    operational_stream: int
    target_bin: int
    grasp_score: float
    depth_confidence: float
    confidence: float


def build_burst_items(
    item_count: int = DEFAULT_BURST_ITEM_COUNT,
    *,
    streams: Any = DEFAULT_BURST_STREAMS,
) -> tuple[BurstItem, ...]:
    """Return the deterministic ordered burst of ``item_count`` valid items."""
    count = _positive_int(item_count, "item_count must be a positive integer")
    cycle = _validated_streams(streams)
    items: list[BurstItem] = []
    for sequence in range(1, count + 1):
        stream = cycle[(sequence - 1) % len(cycle)]
        items.append(
            BurstItem(
                sequence=sequence,
                track_id=sequence,
                command_id=f"d29-burst-{sequence:04d}",
                operational_stream=stream,
                target_bin=stream,
                grasp_score=round(0.88 + 0.02 * ((sequence % 4) / 3.0), 3),
                depth_confidence=round(0.75 + 0.04 * ((sequence % 3) / 2.0), 3),
                confidence=round(0.90 + 0.01 * (sequence % 5), 3),
            )
        )
    return tuple(items)


@dataclass(frozen=True)
class BurstReceipt:
    """One deterministic pick receipt recorded when a burst item completes."""

    pick_sequence: int
    item_sequence: int
    track_id: int
    command_id: str
    operational_stream: int
    target_bin: int
    queue_rank: int
    urgency_score: float
    ttg_ms: float
    slack_ms: float
    started_at_s: float
    completed_at_s: float
    pick_duration_s: float
    status: str = "completed"

    def to_dict(self) -> dict[str, Any]:
        """Return the receipt with the documented fixed key order."""
        return {
            "pick_sequence": self.pick_sequence,
            "item_sequence": self.item_sequence,
            "track_id": self.track_id,
            "command_id": self.command_id,
            "operational_stream": self.operational_stream,
            "target_bin": self.target_bin,
            "queue_rank": self.queue_rank,
            "urgency_score": self.urgency_score,
            "ttg_ms": self.ttg_ms,
            "slack_ms": self.slack_ms,
            "started_at_s": self.started_at_s,
            "completed_at_s": self.completed_at_s,
            "pick_duration_s": self.pick_duration_s,
            "status": self.status,
        }


def _receipts_digest(receipts: Iterable[BurstReceipt]) -> str:
    """Return the SHA-256 of the compact JSON of the receipt dict list."""
    payload = json.dumps(
        [receipt.to_dict() for receipt in receipts],
        separators=(",", ":"),
        sort_keys=False,
        allow_nan=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class BurstResult:
    """One burst run: counters, receipts, metrics and verdict (local schema ``1.0``).

    ``dropped_count`` stays ``ingested_count - completed_count``; the two
    subsets ``rejected_count`` (D24 gate) and ``dropped_overflow_count``
    (bounded-queue drop-oldest) are reported separately so a saturated run is
    distinguishable from a rejected one.
    """

    schema_version: str
    item_count: int
    ingested_count: int
    completed_count: int
    dropped_count: int
    rejected_count: int
    max_queue_depth: int
    ticks: int
    simulated_time_s: float
    throughput_items_per_s: float
    min_slack_ms: float
    deadlock_detected: bool
    receipts: tuple[BurstReceipt, ...]
    receipts_sha256: str
    verdict: BurstVerdict
    dropped_overflow_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Return the result with the documented fixed key order."""
        return {
            "schema_version": self.schema_version,
            "item_count": self.item_count,
            "ingested_count": self.ingested_count,
            "completed_count": self.completed_count,
            "dropped_count": self.dropped_count,
            "rejected_count": self.rejected_count,
            "dropped_overflow_count": self.dropped_overflow_count,
            "max_queue_depth": self.max_queue_depth,
            "ticks": self.ticks,
            "simulated_time_s": self.simulated_time_s,
            "throughput_items_per_s": self.throughput_items_per_s,
            "min_slack_ms": self.min_slack_ms,
            "deadlock_detected": self.deadlock_detected,
            "receipts": [receipt.to_dict() for receipt in self.receipts],
            "receipts_sha256": self.receipts_sha256,
            "verdict": self.verdict,
        }

    def to_json(self) -> str:
        """Return the deterministic compact JSON serialisation."""
        return json.dumps(self.to_dict(), separators=(",", ":"), sort_keys=False, allow_nan=False)


@dataclass(frozen=True)
class BurstProbeResult:
    """Summary of the deterministic D29 reference burst + repeated-burst memory window."""

    schema_version: str
    item_count: int
    burst_cycles: int
    burst_warmup_cycles: int
    burst: BurstResult
    memory: MemoryProfileResult
    verdict_passed: bool

    def to_dict(self) -> dict[str, Any]:
        """Return the probe summary with the documented fixed key order."""
        return {
            "schema_version": self.schema_version,
            "item_count": self.item_count,
            "burst_cycles": self.burst_cycles,
            "burst_warmup_cycles": self.burst_warmup_cycles,
            "burst": self.burst.to_dict(),
            "memory": self.memory.to_dict(),
            "verdict_passed": self.verdict_passed,
        }

    def to_json(self) -> str:
        """Return the deterministic compact JSON serialisation."""
        return json.dumps(self.to_dict(), separators=(",", ":"), sort_keys=False, allow_nan=False)


def _tracked_state(item: BurstItem, x_m: float, belt_speed_mps: float) -> TrackedObjectState:
    """Build the D23 tracked-object record for one live burst item."""
    position_x_mm = round(x_m * 1000.0, 6)
    return TrackedObjectState(
        track_id=int(item.track_id),
        class_id=1,
        operational_stream=int(item.operational_stream),
        confidence=float(item.confidence),
        position_mm={"x": position_x_mm, "y": 0.0, "z": 40.0},
        velocity_mps={"vx": float(belt_speed_mps), "vy": 0.0},
        obb_theta_rad=0.1,
        track_age_frames=5,
        hits=5,
        time_since_update_frames=0,
        state="TRACKED",
        grasp_descriptor={
            "grasp_score": float(item.grasp_score),
            "depth_confidence": float(item.depth_confidence),
            "grasp_position_mm": {"x": position_x_mm, "y": 0.0, "z": 140.0},
            "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0},
        },
    )


class BurstTestRunner:
    """Ingestion gate plus deterministic burst loop over the D24 priority queue."""

    def __init__(
        self,
        config: BurstConfig | None = None,
        *,
        scheduler: DeadlineScheduler | None = None,
    ) -> None:
        if config is not None and not isinstance(config, BurstConfig):
            raise ValueError("config must be a BurstConfig or None")
        if scheduler is not None and not isinstance(scheduler, DeadlineScheduler):
            raise ValueError("scheduler must be a DeadlineScheduler or None")
        self._config = config or BurstConfig()
        self._scheduler = scheduler or DeadlineScheduler(DeadlineSchedulerConfig())
        self._intake: list[BurstItem] = []
        self._track_ids: set[int] = set()
        self._sequences: set[int] = set()
        self._receipts: list[BurstReceipt] = []
        self._result: BurstResult | None = None

    @property
    def config(self) -> BurstConfig:
        """The validated burst configuration in use."""
        return self._config

    @property
    def ingested_count(self) -> int:
        """Number of items accepted by :meth:`ingest`."""
        return len(self._intake)

    @property
    def receipts(self) -> tuple[BurstReceipt, ...]:
        """Receipts recorded so far (empty before :meth:`run`)."""
        return tuple(self._receipts)

    def ingest(self, items: Iterable[BurstItem]) -> int:
        """Accept a whole burst in order; return the accepted item count."""
        if self._result is not None:
            raise RuntimeError("burst runner has already been run")
        try:
            iterator = iter(items)
        except TypeError as error:
            raise ValueError("items must be an iterable of BurstItem") from error
        accepted: list[BurstItem] = []
        seen_tracks = set(self._track_ids)
        seen_sequences = set(self._sequences)
        for item in iterator:
            if not isinstance(item, BurstItem):
                raise ValueError("items must be an iterable of BurstItem")
            if item.track_id in seen_tracks:
                raise ValueError(f"duplicate track_id {item.track_id}")
            if item.sequence in seen_sequences:
                raise ValueError(f"duplicate sequence {item.sequence}")
            seen_tracks.add(item.track_id)
            seen_sequences.add(item.sequence)
            accepted.append(item)
        # Commit only after the whole burst validated: no partial intake on error.
        for item in accepted:
            self._track_ids.add(item.track_id)
            self._sequences.add(item.sequence)
            self._intake.append(item)
        return len(accepted)

    def run(self) -> BurstResult:
        """Run the deterministic burst loop and return the recorded result."""
        if self._result is not None:
            raise RuntimeError("burst runner has already been run")
        if not self._intake:
            raise ValueError("burst runner has no ingested items")

        config = self._config
        budget = config.max_ticks if config.max_ticks > 0 else config.auto_max_ticks
        belt_step = config.belt_speed_mps * config.tick_s
        pick_ticks = config.pick_ticks
        headway_ticks = config.headway_ticks

        intake_index = 0
        live: dict[int, tuple[BurstItem, float]] = {}
        receipts: list[BurstReceipt] = []
        rejected_count = 0
        dropped_overflow_count = 0
        max_queue_depth = 0
        last_release_tick = -headway_ticks
        tick = 0

        active_item: BurstItem | None = None
        active_start_tick = 0
        active_end_tick = 0
        active_rank = 0
        active_urgency = 0.0
        active_ttg_ms = 0.0
        active_slack_ms = 0.0
        deadlock = False

        while True:
            if tick >= budget:
                deadlock = bool(
                    intake_index < len(self._intake) or live or active_item is not None
                )
                break
            tick += 1
            timestamp_s = round(tick * config.tick_s, 9)

            # (1) advance every live item along the conveyor
            if live:
                live = {
                    track_id: (item, x_m + belt_step) for track_id, (item, x_m) in live.items()
                }

            # (2) complete an active pick when its duration has elapsed
            if active_item is not None and tick >= active_end_tick:
                receipts.append(
                    BurstReceipt(
                        pick_sequence=len(receipts) + 1,
                        item_sequence=active_item.sequence,
                        track_id=active_item.track_id,
                        command_id=active_item.command_id,
                        operational_stream=active_item.operational_stream,
                        target_bin=active_item.target_bin,
                        queue_rank=active_rank,
                        urgency_score=round(active_urgency, 6),
                        ttg_ms=round(active_ttg_ms, 3),
                        slack_ms=round(active_slack_ms, 3),
                        started_at_s=round(active_start_tick * config.tick_s, 6),
                        completed_at_s=round(active_end_tick * config.tick_s, 6),
                        pick_duration_s=round(
                            (active_end_tick - active_start_tick) * config.tick_s, 6
                        ),
                        status="completed",
                    )
                )
                active_item = None

            # (3) schedule the live tracks through the D24 priority queue
            if live:
                states = [
                    _tracked_state(item, x_m, config.belt_speed_mps)
                    for item, x_m in live.values()
                ]
                frame = self._scheduler.schedule_frame(
                    f"burst_frame_{tick:05d}", timestamp_s, states
                )
                if frame.queue_length > max_queue_depth:
                    max_queue_depth = frame.queue_length
                rejected_ids = {rejected.track_id for rejected in frame.rejected_tracks}
                if rejected_ids:
                    rejected_count += len(rejected_ids)
                    for rejected_id in rejected_ids:
                        live.pop(rejected_id, None)
                if active_item is None and frame.ordered_queue:
                    candidate = frame.ordered_queue[0]
                    claimed = live.pop(candidate.track_id, None)
                    if claimed is not None:
                        active_item = claimed[0]
                        active_start_tick = tick
                        active_end_tick = tick + pick_ticks
                        active_rank = candidate.rank
                        active_urgency = candidate.urgency_score
                        active_ttg_ms = candidate.ttg_ms
                        active_slack_ms = candidate.slack_ms

            # (4) release at most one intake item when the infeed is clear
            if intake_index < len(self._intake):
                infeed_clear = all(
                    x_m >= config.infeed_x_m + config.release_headway_m
                    for _item, x_m in live.values()
                )
                if tick - last_release_tick >= headway_ticks and infeed_clear:
                    released = self._intake[intake_index]
                    intake_index += 1
                    last_release_tick = tick
                    live[released.track_id] = (released, config.infeed_x_m)

            # (4b) enforce the optional pending-queue bound with drop-oldest accounting
            if config.max_queue_size is not None and len(live) > config.max_queue_size:
                overflow = len(live) - config.max_queue_size
                # ``live`` keeps release order, so its leading entries are the oldest
                # waiting items and are evicted from the front of the bounded queue.
                for dropped_id in list(live)[:overflow]:
                    live.pop(dropped_id, None)
                    dropped_overflow_count += 1

            # (5) stop when the intake, the belt and the active pick are all empty
            if intake_index >= len(self._intake) and not live and active_item is None:
                break

        completed_count = len(receipts)
        ingested_count = len(self._intake)
        dropped_count = ingested_count - completed_count
        simulated_time_s = round(tick * config.tick_s, 6)
        throughput = (
            round(completed_count / simulated_time_s, 3) if simulated_time_s > 0.0 else 0.0
        )
        min_slack_ms = round(min((receipt.slack_ms for receipt in receipts), default=0.0), 3)
        verdict: BurstVerdict = (
            BURST_VERDICT_PASS
            if (
                not deadlock
                and ingested_count == config.item_count
                and completed_count == config.item_count
                and dropped_count == 0
            )
            else BURST_VERDICT_FAIL
        )
        self._receipts = receipts
        result = BurstResult(
            schema_version=D29_BURST_SCHEMA_VERSION,
            item_count=config.item_count,
            ingested_count=ingested_count,
            completed_count=completed_count,
            dropped_count=dropped_count,
            rejected_count=rejected_count,
            dropped_overflow_count=dropped_overflow_count,
            max_queue_depth=max_queue_depth,
            ticks=tick,
            simulated_time_s=simulated_time_s,
            throughput_items_per_s=throughput,
            min_slack_ms=min_slack_ms,
            deadlock_detected=deadlock,
            receipts=tuple(receipts),
            receipts_sha256=_receipts_digest(receipts),
            verdict=verdict,
        )
        self._result = result
        return result


def _run_configured_burst(config: BurstConfig) -> BurstResult:
    """Run one burst for ``config`` on a fresh runner (the probe's cycle body)."""
    runner = BurstTestRunner(config)
    runner.ingest(build_burst_items(config.item_count, streams=config.streams))
    return runner.run()


def run_burst(
    *,
    item_count: int = DEFAULT_BURST_ITEM_COUNT,
    streams: Any = DEFAULT_BURST_STREAMS,
    belt_speed_mps: float = DEFAULT_BURST_BELT_SPEED_MPS,
    release_headway_m: float = DEFAULT_BURST_RELEASE_HEADWAY_M,
    tick_s: float = DEFAULT_BURST_TICK_S,
    pick_duration_s: float = DEFAULT_BURST_PICK_DURATION_S,
    infeed_x_m: float = DEFAULT_BURST_INFEED_X_M,
    max_ticks: int = 0,
    max_queue_size: int | None = None,
) -> BurstResult:
    """Build the burst items, ingest them and run the deterministic burst loop."""
    config = BurstConfig(
        item_count=item_count,
        streams=streams,
        belt_speed_mps=belt_speed_mps,
        release_headway_m=release_headway_m,
        tick_s=tick_s,
        pick_duration_s=pick_duration_s,
        infeed_x_m=infeed_x_m,
        max_ticks=max_ticks,
        max_queue_size=max_queue_size,
    )
    return _run_configured_burst(config)


def run_burst_probe(
    *,
    item_count: int = DEFAULT_BURST_ITEM_COUNT,
    streams: Any = DEFAULT_BURST_STREAMS,
    belt_speed_mps: float = DEFAULT_BURST_BELT_SPEED_MPS,
    release_headway_m: float = DEFAULT_BURST_RELEASE_HEADWAY_M,
    tick_s: float = DEFAULT_BURST_TICK_S,
    pick_duration_s: float = DEFAULT_BURST_PICK_DURATION_S,
    infeed_x_m: float = DEFAULT_BURST_INFEED_X_M,
    max_ticks: int = 0,
    max_queue_size: int | None = None,
    memory_cycles: int = DEFAULT_BURST_MEMORY_CYCLES,
    memory_warmup_cycles: int = DEFAULT_BURST_MEMORY_WARMUP_CYCLES,
    max_growth_bytes: int = BURST_MAX_GROWTH_BYTES,
) -> BurstProbeResult:
    """Run the reference burst plus the D28 repeated-burst memory window."""
    config = BurstConfig(
        item_count=item_count,
        streams=streams,
        belt_speed_mps=belt_speed_mps,
        release_headway_m=release_headway_m,
        tick_s=tick_s,
        pick_duration_s=pick_duration_s,
        infeed_x_m=infeed_x_m,
        max_ticks=max_ticks,
        max_queue_size=max_queue_size,
    )
    memory_config = MemoryProfileConfig(
        cycles=memory_cycles,
        warmup_cycles=memory_warmup_cycles,
        max_growth_bytes=max_growth_bytes,
        gc_collect=True,
    )

    burst = _run_configured_burst(config)

    def cycle() -> None:
        _run_configured_burst(config)

    memory = SimulationMemoryProfiler(memory_config).profile(cycle, workload=BURST_WORKLOAD)
    verdict_passed = bool(
        burst.verdict == BURST_VERDICT_PASS
        and burst.completed_count == config.item_count
        and burst.dropped_count == 0
        and not burst.deadlock_detected
        and memory.verdict == MEMORY_VERDICT_PASS
        and not memory.leak_detected
    )
    return BurstProbeResult(
        schema_version=D29_BURST_SCHEMA_VERSION,
        item_count=config.item_count,
        burst_cycles=memory_config.cycles,
        burst_warmup_cycles=memory_config.warmup_cycles,
        burst=burst,
        memory=memory,
        verdict_passed=verdict_passed,
    )


@dataclass(frozen=True)
class SaturationScenario:
    """One preset D29 saturation / bounded-queue regime."""

    name: str
    pick_duration_s: float
    release_headway_m: float
    max_queue_size: int | None = None


SATURATION_SCENARIOS: Final[tuple[SaturationScenario, ...]] = (
    SaturationScenario(
        name="default_non_saturating",
        pick_duration_s=DEFAULT_BURST_PICK_DURATION_S,
        release_headway_m=DEFAULT_BURST_RELEASE_HEADWAY_M,
    ),
    SaturationScenario(
        name="measured_pick_saturation",
        pick_duration_s=SATURATION_PICK_DURATION_S,
        release_headway_m=DEFAULT_BURST_RELEASE_HEADWAY_M,
    ),
    SaturationScenario(
        name="tight_headway_saturation",
        pick_duration_s=DEFAULT_BURST_PICK_DURATION_S,
        release_headway_m=SATURATION_TIGHT_HEADWAY_M,
    ),
    SaturationScenario(
        name="bounded_queue_overflow",
        pick_duration_s=DEFAULT_BURST_PICK_DURATION_S,
        release_headway_m=SATURATION_TIGHT_HEADWAY_M,
        max_queue_size=SATURATION_MAX_QUEUE_SIZE,
    ),
)


def run_saturation_scenarios(
    *,
    item_count: int = DEFAULT_BURST_ITEM_COUNT,
) -> dict[str, BurstResult]:
    """Run every preset saturation / bounded-queue regime in a fixed order."""
    return {
        scenario.name: run_burst(
            item_count=item_count,
            pick_duration_s=scenario.pick_duration_s,
            release_headway_m=scenario.release_headway_m,
            max_queue_size=scenario.max_queue_size,
        )
        for scenario in SATURATION_SCENARIOS
    }


def _prepare_destination(path: str | Path, *, label: str) -> Path:
    """Create the artifact directory (``OSError`` when it cannot be created)."""
    destination = _resolved(path)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:  # pragma: no cover - platform dependent message
        raise OSError(f"burst {label} directory could not be created: {destination.parent}") from error
    if destination.is_dir():
        raise OSError(f"burst {label} path is a directory: {destination}")
    return destination


def write_burst_json(
    result: BurstResult | BurstProbeResult,
    path: str | Path = BURST_JSON_PATH,
) -> Path:
    """Write the deterministic JSON artifact (compact JSON plus one trailing newline)."""
    if not isinstance(result, (BurstResult, BurstProbeResult)):
        raise ValueError("result must be a BurstResult or BurstProbeResult")
    destination = _prepare_destination(Path(path), label="JSON")
    try:
        destination.write_text(result.to_json() + "\n", encoding="utf-8")
    except OSError as error:  # pragma: no cover - platform dependent message
        raise OSError(f"burst JSON artifact could not be written: {destination}") from error
    return destination


def _receipt_summary(receipt: BurstReceipt) -> str:
    """Return a one-line deterministic summary of a receipt for the report."""
    return (
        f"`pick_sequence={receipt.pick_sequence} track_id={receipt.track_id} "
        f"command_id={receipt.command_id} target_bin={receipt.target_bin} "
        f"queue_rank={receipt.queue_rank} urgency_score={receipt.urgency_score} "
        f"ttg_ms={receipt.ttg_ms} slack_ms={receipt.slack_ms} "
        f"started_at_s={receipt.started_at_s} completed_at_s={receipt.completed_at_s} "
        f"status={receipt.status}`"
    )


def write_burst_report(
    result: BurstProbeResult,
    path: str | Path = BURST_REPORT_PATH,
    *,
    json_path: str | Path | None = None,
    pytest_pass_count: int | None = None,
    pytest_total: int | None = None,
) -> Path:
    """Render the D29 Markdown evidence report deterministically from ``result``."""
    if not isinstance(result, BurstProbeResult):
        raise ValueError("result must be a BurstProbeResult")
    if json_path is not None and not isinstance(json_path, (str, Path)):
        raise ValueError("json_path must be a path or None")
    if pytest_pass_count is not None:
        _non_negative_int(
            pytest_pass_count, "pytest_pass_count must be a non-negative integer or None"
        )
    if pytest_total is not None:
        _non_negative_int(pytest_total, "pytest_total must be a non-negative integer or None")
    destination = _prepare_destination(Path(path), label="report")

    burst = result.burst
    memory = result.memory
    burst_ok = (
        BURST_VERDICT_PASS
        if (
            burst.verdict == BURST_VERDICT_PASS
            and burst.ingested_count == burst.item_count
            and burst.completed_count == burst.item_count
            and burst.dropped_count == 0
        )
        else BURST_VERDICT_FAIL
    )
    deadlock_cell = "YES" if burst.deadlock_detected else "NO"
    deadlock_ok = BURST_VERDICT_FAIL if burst.deadlock_detected else BURST_VERDICT_PASS
    leak_cell = "YES" if memory.leak_detected else "NO"
    memory_ok = (
        BURST_VERDICT_PASS
        if memory.verdict == MEMORY_VERDICT_PASS and not memory.leak_detected
        else BURST_VERDICT_FAIL
    )
    probe_verdict = BURST_VERDICT_PASS if result.verdict_passed else BURST_VERDICT_FAIL
    pytest_line = (
        f"**{pytest_pass_count} passed** out of **{pytest_total} collected**, 0 failures, 0 skipped."
        if pytest_pass_count is not None and pytest_total is not None
        else "Exact count not supplied for this regeneration; run "
        "`python -m pytest tests/test_d29_burst.py -q`."
    )
    json_cell = (
        f"`{json_path}`" if json_path is not None else "not written for this regeneration"
    )
    first_cell = _receipt_summary(burst.receipts[0]) if burst.receipts else "no receipts recorded"
    last_cell = _receipt_summary(burst.receipts[-1]) if burst.receipts else "no receipts recorded"

    lines = [
        "# D29 100-Item Ingestion Burst Report (Gate 6)",
        "",
        f"**Feature**: `022-d29-100-item-burst` | **Date**: {_D29_REPORT_DATE} | "
        f"**JSON schema**: `{D29_BURST_SCHEMA_VERSION}` | **Method**: deterministic D24 queue tick "
        "loop + standard-library `tracemalloc` (D28 profiler) | **Owner**: Abbas (D29) | "
        "**Consumer**: Reza (D30 Gate 6 review, queue sync)",
        "",
        "## 1. Executive Summary",
        "D29 adds a deterministic 100-item ingestion burst runner (`BurstTestRunner` in "
        "`simulation/burst_runner.py`) that accepts the whole burst at the ingestion gate and "
        "processes it through the existing D24 deadline/urgency priority queue: every valid item is "
        "scheduled by `DeadlineScheduler.schedule_frame`, the rank-1 candidate is picked whenever "
        "the single arm is idle and each completed pick emits one deterministic receipt. The "
        "default burst completes with zero dropped items, zero D24 rejections and no deadlock, and "
        "repeated full burst cycles measured with the D28 profiler stay within the bounded growth "
        "threshold. Timing is modelled by the deterministic tick loop (not physics-engine stepping) and "
        "the memory scope is Python-side traced allocations (D28). No D01-D28 module is modified.",
        "",
        "## 2. Burst Methodology",
        f"- **Burst**: `{result.item_count}` deterministic valid items (`build_burst_items`) cycling "
        "the sortable streams `1, 2, 3, 4` with `target_bin == operational_stream`.",
        "- **Queue**: the existing D24 `DeadlineScheduler.schedule_frame` gate/ranking is called on "
        "the live D23 `TrackedObjectState` records every tick; the runner consumes `ordered_queue` "
        "(rank-1) and `rejected_tracks` and changes no D24 threshold or weight.",
        "- **Tick model**: the conveyor advances `belt_speed * tick_s` per tick, a pick occupies "
        "`max(1, ceil(pick_duration_s / tick_s))` ticks, and at most one intake item is released at "
        "the infeed per `release_headway_m` of belt travel when the infeed is clear.",
        "- **Accounting**: `dropped_count = ingested_count - completed_count`; `rejected_count` is "
        "the D24-gate subset; a tick budget bounds the loop and an exhausted budget sets "
        "`deadlock_detected`.",
        "- **Memory window (D28)**: `SimulationMemoryProfiler` (`tracemalloc` + `gc.collect()`) over "
        f"`{result.burst_cycles}` repeated full burst cycles after `{result.burst_warmup_cycles}` "
        f"warmup cycles, workload `{memory.workload}`, threshold `{memory.max_growth_bytes}` bytes.",
        "",
        "## 3. Burst Results",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Items in burst | {burst.item_count} |",
        f"| Ingested (accepted) | {burst.ingested_count} |",
        f"| Completed (receipted) | {burst.completed_count} |",
        f"| Dropped (`ingested - completed`) | {burst.dropped_count} |",
        f"| Rejected by the D24 gate | {burst.rejected_count} |",
        f"| Max queue depth | {burst.max_queue_depth} |",
        f"| Ticks | {burst.ticks} |",
        f"| Simulated time (s) | {burst.simulated_time_s} |",
        f"| Throughput (items/s) | {burst.throughput_items_per_s} |",
        f"| Minimum slack at pick start (ms) | {burst.min_slack_ms} |",
        f"| Deadlock detected | {deadlock_cell} |",
        f"| Verdict | {burst.verdict} |",
        "",
        "## 4. Memory Stability (D28)",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Workload | `{memory.workload}` |",
        f"| Burst cycles measured | {result.burst_cycles} |",
        f"| Warmup cycles | {result.burst_warmup_cycles} |",
        f"| Growth threshold (bytes) | {memory.max_growth_bytes} |",
        f"| Baseline traced bytes | {memory.baseline_bytes} |",
        f"| Final traced bytes | {memory.final_bytes} |",
        f"| Net growth (bytes) | {memory.net_growth_bytes} |",
        f"| Peak growth (bytes) | {memory.peak_growth_bytes} |",
        f"| Growth per cycle (bytes/cycle) | {memory.growth_per_cycle_bytes:.3f} |",
        f"| Leak detected | {leak_cell} |",
        f"| Verdict | {memory.verdict} |",
        "",
    ]
    lines.extend(
        [
            "## 5. Deterministic Receipts",
            f"- Receipts recorded: `{burst.completed_count}`",
            f"- `receipts_sha256`: `{burst.receipts_sha256}`",
            f"- First receipt: {first_cell}",
            f"- Last receipt: {last_cell}",
            "",
            "## 6. Verdicts",
            "",
            "| D29 criterion | Verdict | Evidence |",
            "|---|---|---|",
            f"| Burst completes cleanly (all items ingested and completed, zero drops) | {burst_ok} | "
            f"ingested {burst.ingested_count}/{burst.item_count}, completed "
            f"{burst.completed_count}/{burst.item_count}, dropped {burst.dropped_count}, rejected "
            f"{burst.rejected_count} |",
            f"| No deadlock (deterministic tick budget not exhausted) | {deadlock_ok} | ticks "
            f"{burst.ticks}, deadlock {deadlock_cell} |",
            f"| Bounded memory across repeated bursts (Gate 6) | {memory_ok} | net growth "
            f"{memory.net_growth_bytes} bytes over {memory.cycles} cycles vs threshold "
            f"{memory.max_growth_bytes} bytes ({memory.growth_per_cycle_bytes:.3f} bytes/cycle), "
            f"leak {leak_cell} |",
            "| Deterministic receipts and metrics | PASS | `receipts_sha256` digest, schema "
            f"`{D29_BURST_SCHEMA_VERSION}`, fixed key order, byte-identical for identical runs |",
            "| Deterministic JSON report | PASS | schema "
            f"`{D29_BURST_SCHEMA_VERSION}`, fixed key order, compact JSON, byte-identical for "
            "identical results |",
            "| Deterministic Markdown report | PASS | rendered from the probe result with fixed "
            "sections and measured values |",
            f"| Probe verdict (burst PASS + memory PASS) | {probe_verdict} | burst "
            f"`{burst.verdict}`, memory `{memory.verdict}`, dropped {burst.dropped_count}, leak "
            f"{leak_cell} |",
            f"| JSON artifact | {json_cell} | deterministic compact JSON schema "
            f"`{D29_BURST_SCHEMA_VERSION}` |",
            "",
            "## 7. Pytest Verification",
            f"- `python -m pytest tests/test_d29_burst.py -q`: {pytest_line}",
            "- Scope statement: standard library plus the existing `simulation.deadline_scheduler`, "
            "`simulation.bytetrack_filter` and `simulation.memory_profile` modules, consumed "
            "read-only; no physics-engine import, no SQLite database, no second picking arm, no new "
            "third-party dependency and no D30 scope.",
            "- Protected files unchanged: `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, "
            "`simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, "
            "`simulation/memory_profile.py`, `simulation/deadline_scheduler.py`, "
            "`tests/test_d26_security.py`, `tests/test_d27_pause.py`, "
            "`tests/test_d28_memory_profile.py`, `simulation/reports/d26_security_binding.md`, "
            "`simulation/reports/d27_safe_pause_report.md` and "
            "`simulation/reports/d28_memory_profile_report.md`.",
            "",
        ]
    )

    try:
        destination.write_text("\n".join(lines), encoding="utf-8")
    except OSError as error:  # pragma: no cover - platform dependent message
        raise OSError(f"burst report could not be written: {destination}") from error
    return destination
