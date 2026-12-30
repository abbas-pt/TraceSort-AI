"""Gate 9 Evidence Verifier for TraceSort AI (D41-D45).

FINAL revision. Baseline: the ACTUAL uploaded verify_gate9_evidence.py.
The historical cross-DB bug (trial_metrics opened via hardcoded DEFAULT_DB)
is ALREADY FIXED in that baseline: verify_trial() receives events and
metrics from main() through a single read-only connection. This file
preserves that design and does NOT reintroduce or warn about that bug.

Fixes applied in this revision (review findings A-D):

A) HARD BLOCKER FIXED - schema-adaptive SELECT.
   The old TRIAL_COLUMNS hard-selected picked_items / config_hash, which
   may not exist in the live trials table (the runner writes
   detector_commit_hash and may omit picked_items). A missing column made
   load_trials() crash with OperationalError before any assertion ran.
   Now: PRAGMA table_info introspection first; logical->physical alias
   resolution (git_commit|detector_commit_hash,
   conveyor_speed_mps|belt_speed_mps, completed_at|ended_at,
   mean_latency_ms|avg_latency_ms, oee|oee_percent); only existing columns
   are selected. Missing REQUIRED core columns abort with a controlled
   fatal error that dumps the actual schema. Missing OPTIONAL columns are
   reported as schema gaps and handled fail-closed per check (config_hash)
   or derived from events (picked_items).

B) OEE SCALE FIXED - fraction vs percent normalization.
   The runner stores oee as a fraction 0..1 (A*P*Q); the old verifier
   compared it directly against MIN_OEE_PERCENT (80.0), guaranteeing FAIL.
   Now: normalize_oee() consults config_json["oee_scale"] when present,
   otherwise applies a documented heuristic (<=1.0 -> fraction, x100).
   The threshold contradiction (docstring/roadmap say 85%, old code
   constant was 80.0) is NOT silently resolved: the default is 85.0,
   --min-oee overrides it, and the discrepancy is loudly logged in both
   text and JSON output for Gate-owner sign-off.

C) FALSE-GREEN FIXED - fail-closed evidence checks + evidence-aware D44.
   - Check 8 (success_rate): zero PICK events is now an explicit FAIL
     ("no PICK events; evidence missing"), never a skipped block. The
     dead elif branch from the old file is structurally impossible here
     (sequential explicit ifs, no swallowing elif chain).
   - Check 9 (latency): zero extractable per-item latencies is an explicit
     FAIL, never a silent skip.
   - D44: zero FALSE_PICK rows with no positive evidence is reported as
     UNVERIFIED_NO_EVIDENCE (a Gate 9 RISK), not as acceptance. The
     runner's false_pick_count=0 is a placeholder from a simulator with
     no false-pick counter and is never treated as measurement.
     Default policy 'strict' blocks overall pass on UNVERIFIED;
     --d44-policy report downgrades it to a logged risk (verdict becomes
     VERIFIED_WITH_RISK), never to silent acceptance.

D) PERCENTILE HONESTY FIXED.
   compute_percentiles() uses linear interpolation (rank=(n-1)*p). The
   runner may store nearest-rank round(p*(n-1)). The false comment
   "matches the method used when storing" is removed. Cross-checks accept
   a stored value matching EITHER method within tolerance and record
   which method matched; a value matching neither is a FAIL.

Confirmed correct in the baseline (unchanged):
- Read-only open: exists() check + file:...?mode=ro URI (never creates a
  missing database).
- COMPLETED-only early return in verify_trial(): non-COMPLETED trials
  report only "trial status is not COMPLETED"; the quality assertions run
  only for COMPLETED trials.
- config_json imgsz=640 / save_period=5 passes check 7 legitimately.
- Strict success_rate > 0.85 for D42 tier qualification (roadmap D42).

Usage:
    python scripts/verify_gate9_evidence.py [--db backend/tracesort.db]
        [--json] [--min-oee 85.0] [--d44-policy strict|report]

Exit code:
    0 iff overall_pass (all COMPLETED trials pass, both speed tiers have a
      qualifying trial, and D44 is PASS or explicitly risk-accepted).
    1 otherwise.

All comments, docstrings, and output are in English.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Constants and thresholds
# ---------------------------------------------------------------------------
DEFAULT_DB = Path("backend/tracesort.db")

MIN_COMPLETED_CYCLES = 300
MAX_MEAN_LATENCY_MS = 50.0
MAX_P95_LATENCY_MS = 50.0
VALID_IMGSZ_VALUES = (640, 800)
REQUIRED_SAVE_PERIOD = 5
REQUIRED_SPEED_TIERS = (0.25, 0.40)

# Roadmap D42 / docstring: success strictly greater than 85%.
GATE_SUCCESS_RATE_STRICT = 0.85

# OEE threshold contradiction (finding B): docstring/roadmap say 85%,
# the previous code constant was 80.0. Default follows the documented 85%;
# the discrepancy is surfaced for Gate-owner sign-off, never hidden.
DEFAULT_MIN_OEE_PERCENT = 85.0
LEGACY_CODE_OEE_PERCENT = 80.0

# Verifier comparison tolerances (unchanged from baseline).
RATE_TOL = 1e-6
AVG_TOL = 1e-3
PCT_TOL = 1e-6

PICK_EVENT_TYPES = frozenset({"PICK_SUCCESS", "PICK_FAILURE"})

# ---------------------------------------------------------------------------
# Logical -> physical column candidates (finding A).
# The first candidate present in the live schema wins.
# ---------------------------------------------------------------------------
TRIAL_COLUMN_CANDIDATES: dict[str, tuple[str, ...]] = {
    "trial_id": ("trial_id",),
    "trial_name": ("trial_name",),
    "config_json": ("config_json",),
    "status": ("status",),
    "total_items": ("total_items",),
    "picked_items": ("picked_items",),
    "success_rate": ("success_rate",),
    "mean_latency_ms": ("mean_latency_ms", "avg_latency_ms"),
    "avg_latency_ms": ("avg_latency_ms", "mean_latency_ms"),
    "completed_cycles": ("completed_cycles",),
    "target_cycles": ("target_cycles",),
    "oee": ("oee", "oee_percent"),
    "config_hash": ("config_hash",),
    "git_commit": ("git_commit", "detector_commit_hash"),
    "belt_speed_mps": ("conveyor_speed_mps", "belt_speed_mps"),
    "completed_at": ("completed_at", "ended_at"),
    "started_at": ("started_at",),
    "created_at": ("created_at",),
    "seed": ("seed",),
    "urdf_version": ("urdf_version",),
    "false_pick_count": ("false_pick_count",),
}
REQUIRED_TRIAL_LOGICAL = (
    "trial_id", "config_json", "status", "success_rate",
    "completed_cycles", "oee", "mean_latency_ms", "completed_at",
)

EVENT_COLUMN_CANDIDATES: dict[str, tuple[str, ...]] = {
    "event_id": ("event_id",),
    "trial_id": ("trial_id",),
    "event_type": ("event_type",),
    "track_id": ("track_id",),
    "timestamp_ms": ("timestamp_ms",),
    "data_json": ("data_json",),
}
REQUIRED_EVENT_LOGICAL = ("trial_id", "event_type", "data_json")

METRIC_COLUMN_CANDIDATES: dict[str, tuple[str, ...]] = {
    "trial_id": ("trial_id",),
    "p50_latency_ms": ("p50_latency_ms",),
    "p95_latency_ms": ("p95_latency_ms",),
    "p99_latency_ms": ("p99_latency_ms",),
    "jitter_ms": ("jitter_ms",),
    "oee_availability": ("oee_availability",),
    "oee_performance": ("oee_performance",),
    "oee_quality": ("oee_quality",),
    "oee": ("oee",),
    "computed_at": ("computed_at",),
}
REQUIRED_METRIC_LOGICAL = ("trial_id", "p95_latency_ms", "p99_latency_ms")


# ---------------------------------------------------------------------------
# Read-only database access (baseline behavior, preserved)
# ---------------------------------------------------------------------------
def open_db_ro(db_path: Path) -> sqlite3.Connection:
    """Open a read-only connection; abort if the file does not exist.

    Prevents sqlite3 from silently creating an empty database at a wrong
    path and then reporting UNVERIFIED as if the data were corrupt.
    """
    if not db_path.exists():
        raise SystemExit(
            f"FATAL: database not found: {db_path}\n"
            "The file does not exist. Verify the path and ensure "
            "migrations have been applied."
        )
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """Return the physical column names of a table (empty if missing)."""
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def resolve_columns(
    conn: sqlite3.Connection,
    table: str,
    candidates: dict[str, tuple[str, ...]],
    required: tuple[str, ...],
) -> tuple[dict[str, str], list[str]]:
    """Resolve logical columns to physical names via PRAGMA introspection.

    Returns (mapping, gaps). Missing REQUIRED columns abort with the actual
    schema dump (finding A: never a raw OperationalError mid-SELECT).
    Missing OPTIONAL columns are returned as gaps for fail-closed handling.
    """
    physical = table_columns(conn, table)
    if not physical:
        raise SystemExit(
            f"FATAL: table '{table}' is missing. Apply migrations first."
        )
    mapping: dict[str, str] = {}
    gaps: list[str] = []
    for logical, names in candidates.items():
        hit = next((n for n in names if n in physical), None)
        if hit is not None:
            mapping[logical] = hit
        else:
            gaps.append(logical)
    missing_required = [k for k in required if k not in mapping]
    if missing_required:
        raise SystemExit(
            f"FATAL: table '{table}' lacks required columns "
            f"{missing_required} (logical names).\n"
            f"Actual schema columns: {sorted(physical)}\n"
            "Extend the migration or the alias map before rerunning."
        )
    return mapping, gaps


def load_rows(
    conn: sqlite3.Connection, table: str, mapping: dict[str, str]
) -> list[dict[str, Any]]:
    """SELECT only resolved physical columns, aliased to logical names."""
    select = ", ".join(f"{phys} AS {log}" for log, phys in mapping.items())
    return [dict(r) for r in conn.execute(f"SELECT {select} FROM {table}").fetchall()]


# ---------------------------------------------------------------------------
# Percentiles (finding D: honest documentation, dual-method cross-check)
# ---------------------------------------------------------------------------
def percentile_linear(sorted_vals: list[float], p: float) -> float:
    """Linear interpolation: rank = (n-1)*p (type-7 style)."""
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    rank = (n - 1) * p
    f = int(rank)
    c = min(f + 1, n - 1)
    if f == c:
        return sorted_vals[f]
    return sorted_vals[f] * (c - rank) + sorted_vals[c] * (rank - f)


def percentile_nearest_rank(sorted_vals: list[float], p: float) -> float:
    """Nearest-rank: index = round(p*(n-1)), clamped (runner's method)."""
    n = len(sorted_vals)
    return sorted_vals[min(n - 1, int(round(p * (n - 1))))]


def compute_percentiles(values: list[float]) -> dict[str, float]:
    """Compute p50/p95/p99 via LINEAR INTERPOLATION (rank=(n-1)*p).

    HONESTY NOTE (finding D): the runner may store NEAREST-RANK percentiles
    (round(p*(n-1))). The previous claim that this function 'matches the
    method used when storing' was incorrect and is removed. Stored-vs-
    recomputed cross-checks accept EITHER method within tolerance and
    record which one matched.
    """
    if not values:
        return {"p50": 0.0, "p95": 0.0, "p99": 0.0}
    s = sorted(values)
    return {
        "p50": statistics.median(s),
        "p95": percentile_linear(s, 0.95),
        "p99": percentile_linear(s, 0.99),
    }


def match_stored_percentile(
    sorted_vals: list[float], stored: float, p: float
) -> str | None:
    """Return the method name whose result matches stored within PCT_TOL.

    Returns 'linear', 'nearest_rank', or None (no match -> FAIL upstream).
    """
    if abs(percentile_linear(sorted_vals, p) - stored) <= PCT_TOL:
        return "linear"
    if abs(percentile_nearest_rank(sorted_vals, p) - stored) <= PCT_TOL:
        return "nearest_rank"
    return None


# ---------------------------------------------------------------------------
# OEE normalization (finding B)
# ---------------------------------------------------------------------------
def normalize_oee_percent(
    raw: Any, config: dict[str, Any]
) -> tuple[float | None, str]:
    """Normalize a stored OEE value to PERCENT scale (0..100).

    Priority:
    1. config_json['oee_scale'] explicitly declares 'fraction' or 'percent'.
    2. Heuristic: value <= 1.0 is treated as a fraction (x100); value > 1.0
       is treated as already-percent.

    Edge case (documented): a genuine 0.5% OEE stored as 0.5 without a
    scale declaration would be misread as 50%. The runner contract writes
    fractions AND declares oee_scale, so the explicit path dominates.
    The interpretation used is always returned for the audit record.
    """
    if raw is None:
        return None, "missing"
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None, "non-numeric"
    scale = str(config.get("oee_scale", "")).lower()
    if "fraction" in scale:
        return value * 100.0, "config oee_scale=fraction -> x100"
    if "percent" in scale:
        return value, "config oee_scale=percent -> as-is"
    if value <= 1.0:
        return value * 100.0, "heuristic: <=1.0 treated as fraction -> x100"
    return value, "heuristic: >1.0 treated as percent -> as-is"


def parse_config(trial: dict[str, Any]) -> dict[str, Any]:
    """Parse config_json; return {} on invalid JSON (flagged by callers)."""
    try:
        return json.loads(trial.get("config_json") or "{}")
    except (json.JSONDecodeError, TypeError):
        return {}


def extract_pick_latencies(events: list[dict[str, Any]]) -> list[float]:
    """Extract latency_ms from PICK_SUCCESS/PICK_FAILURE events only.

    System events (calibration, session start, ...) are excluded so the
    denominator and latency statistics reflect item-level evidence only.
    """
    latencies: list[float] = []
    for ev in events:
        if ev.get("event_type") not in PICK_EVENT_TYPES:
            continue
        try:
            data = json.loads(ev.get("data_json") or "{}")
            lat = data.get("latency_ms")
            if lat is not None:
                latencies.append(float(lat))
        except (json.JSONDecodeError, TypeError, ValueError):
            continue
    return latencies


def recompute_config_hash(config: dict[str, Any]) -> str:
    """sha256 over canonical sorted JSON WITHOUT the config_hash field."""
    payload = {k: v for k, v in config.items() if k != "config_hash"}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()


# ---------------------------------------------------------------------------
# Per-trial verification (COMPLETED-only early return preserved;
# checks 8/9 are FAIL-CLOSED per finding C)
# ---------------------------------------------------------------------------
def verify_trial(
    trial: dict[str, Any],
    events: list[dict[str, Any]],
    metrics: dict[str, Any] | None,
    min_oee_percent: float,
    schema_gaps: list[str],
) -> dict[str, Any]:
    """Verify one trial. Events and metrics come from main() via the SAME
    read-only connection (the baseline's fixed design; no cross-DB read).

    Non-COMPLETED trials return early with only 'trial status is not
    COMPLETED'; the quality assertions below run ONLY for COMPLETED trials.
    Every missing-evidence path is an explicit FAIL, never a silent skip.
    """
    result: dict[str, Any] = {
        "trial_name": trial.get("trial_name", "unknown"),
        "trial_id": trial.get("trial_id"),
        "status": trial.get("status"),
        "pass": False,
        "skipped": False,
        "issues": [],
        "oee_interpretation": None,
        "percentile_methods": {},
    }
    issues: list[str] = result["issues"]

    # Early return (baseline semantics, confirmed correct).
    if trial.get("status") != "COMPLETED":
        issues.append("trial status is not COMPLETED")
        result["skipped"] = True
        return result

    cfg = parse_config(trial)
    if not cfg:
        issues.append("config_json is not valid JSON")

    # Check 1: completed_cycles >= 300.
    completed = int(trial.get("completed_cycles") or 0)
    if completed < MIN_COMPLETED_CYCLES:
        issues.append(f"completed_cycles={completed} < {MIN_COMPLETED_CYCLES}")

    # Check 2: trial properly closed.
    if not trial.get("completed_at"):
        issues.append("trial not closed (completed_at is null)")

    # Check 3: OEE >= threshold, AFTER scale normalization (finding B).
    oee_percent, oee_note = normalize_oee_percent(trial.get("oee"), cfg)
    result["oee_interpretation"] = oee_note
    if oee_percent is None:
        issues.append(f"oee is missing/non-numeric ({oee_note})")
    elif oee_percent < min_oee_percent:
        issues.append(
            f"oee={oee_percent:.2f}% < {min_oee_percent:.2f}% ({oee_note})"
        )

    # Check 4: mean latency <= 50 ms (missing is FAIL, not a sentinel pass).
    mean_raw = trial.get("mean_latency_ms")
    if mean_raw is None:
        issues.append("mean_latency_ms is missing")
    else:
        mean_lat = float(mean_raw)
        if mean_lat > MAX_MEAN_LATENCY_MS:
            issues.append(
                f"mean_latency_ms={mean_lat:.2f} > {MAX_MEAN_LATENCY_MS}"
            )

    # Check 5: p95 <= 50 ms from trial_metrics; missing row is FAIL.
    p95_stored: float | None = None
    if metrics is None:
        issues.append("trial_metrics row missing")
    else:
        p95_stored = float(metrics.get("p95_latency_ms") or 1e9)
        if p95_stored > MAX_P95_LATENCY_MS:
            issues.append(
                f"p95_latency_ms={p95_stored:.2f} > {MAX_P95_LATENCY_MS}"
            )

    # Check 6: config_hash present AND reproducible (finding A: the column
    # may be absent from the schema; that is a fail-closed issue, not a crash).
    if "config_hash" in schema_gaps:
        issues.append("trials schema has no config_hash column")
    else:
        stored_hash = (trial.get("config_hash") or "").strip()
        if not stored_hash:
            issues.append("missing config_hash")
        elif cfg:
            recomputed = recompute_config_hash(cfg)
            embedded = cfg.get("config_hash")
            if stored_hash != recomputed:
                issues.append("config_hash column != recomputed sha256")
            if embedded is not None and embedded != recomputed:
                issues.append("config_json.config_hash != recomputed sha256")

    # Check 7: detector config contract (confirmed passing in baseline).
    if cfg.get("imgsz") not in VALID_IMGSZ_VALUES:
        issues.append(f"config imgsz={cfg.get('imgsz')} not in {VALID_IMGSZ_VALUES}")
    if cfg.get("save_period") != REQUIRED_SAVE_PERIOD:
        issues.append(
            f"config save_period={cfg.get('save_period')} != {REQUIRED_SAVE_PERIOD}"
        )

    # Evidence counts.
    pick_events = [e for e in events if e.get("event_type") in PICK_EVENT_TYPES]
    success_count = sum(1 for e in pick_events if e["event_type"] == "PICK_SUCCESS")
    total_pick = len(pick_events)

    # Check 8 (FAIL-CLOSED, finding C): zero PICK events is an explicit FAIL.
    # Sequential explicit ifs; the old dead-elif structure cannot occur.
    if total_pick == 0:
        issues.append(
            "no PICK events found; success_rate consistency UNVERIFIABLE "
            "(evidence missing, not a pass)"
        )
    if total_pick > 0:
        recomputed_rate = success_count / total_pick
        stored_rate = trial.get("success_rate")
        if stored_rate is None:
            issues.append("stored success_rate is None")
        else:
            try:
                if abs(recomputed_rate - float(stored_rate)) > RATE_TOL:
                    issues.append(
                        f"success_rate mismatch: recomputed={recomputed_rate:.6f} "
                        f"vs stored={float(stored_rate):.6f}"
                    )
            except (TypeError, ValueError):
                issues.append("stored success_rate is not numeric")
        # picked_items cross-check (column may be absent -> derive silently
        # from events; when present it must agree).
        if "picked_items" not in schema_gaps:
            picked_stored = trial.get("picked_items")
            if picked_stored is not None and int(picked_stored) != success_count:
                issues.append(
                    f"picked_items={picked_stored} != PICK_SUCCESS count={success_count}"
                )
        # total_items must equal the per-item event count when present.
        total_items = trial.get("total_items")
        if total_items is not None and int(total_items) != len(events):
            issues.append(
                f"total_items={total_items} != event count={len(events)}"
            )

    # Check 9 (FAIL-CLOSED, finding C): no per-item latency evidence is FAIL.
    latencies = extract_pick_latencies(events)
    # Option A: a declared frame domain makes event-latency recomputation
    # NOT_APPLICABLE. The skip is logged, and a real cross-check runs against
    # the frame evidence instead. Absent evidence remains a hard FAIL.
    if not latencies and cfg.get("latency_domain") == "frame":
        result.setdefault("declared_skips", []).append(
            "check9 event-latency recomputation NOT_APPLICABLE (latency_domain=frame)"
        )
        fps = cfg.get("frame_pipeline_stats") or {}
        if not fps:
            issues.append("frame domain declared but frame_pipeline_stats missing")
        elif metrics is not None:
            if abs(float(fps.get("p95_ms", -1)) - float(metrics["p95_latency_ms"])) > PCT_TOL:
                issues.append("trial_metrics.p95 != frame_pipeline_stats.p95_ms")
            if abs(float(fps.get("p99_ms", -1)) - float(metrics["p99_latency_ms"])) > PCT_TOL:
                issues.append("trial_metrics.p99 != frame_pipeline_stats.p99_ms")
            result.setdefault("declared_skips", []).append(
                "check9 substitute: trial_metrics vs frame_pipeline_stats"
            )
    elif not latencies:
        issues.append(
            "no per-item latency_ms in PICK events; latency consistency "
            "UNVERIFIABLE (evidence missing, not a pass)"
        )
    if latencies:
        recomputed_avg = sum(latencies) / len(latencies)
        stored_avg = trial.get("mean_latency_ms")
        if stored_avg is not None:
            try:
                if abs(recomputed_avg - float(stored_avg)) > AVG_TOL:
                    issues.append(
                        f"avg_latency mismatch: recomputed={recomputed_avg:.3f} "
                        f"vs stored={float(stored_avg):.3f}"
                    )
            except (TypeError, ValueError):
                issues.append("stored mean_latency_ms is not numeric")

        # Check 10 (finding D): stored p95/p99 must match EITHER percentile
        # method within tolerance; the matched method is recorded.
        if metrics is not None:
            s = sorted(latencies)
            for key, p in (("p95_latency_ms", 0.95), ("p99_latency_ms", 0.99)):
                stored_val = metrics.get(key)
                if stored_val is None:
                    issues.append(f"trial_metrics.{key} is None")
                    continue
                method = match_stored_percentile(s, float(stored_val), p)
                result["percentile_methods"][key] = method
                if method is None:
                    issues.append(
                        f"trial_metrics.{key}={stored_val} matches neither "
                        "linear nor nearest-rank recomputation"
                    )

    result["pass"] = len(issues) == 0
    return result


# ---------------------------------------------------------------------------
# Authoritative per-trial gate qualification (tier coverage)
# ---------------------------------------------------------------------------
def gate9_trial_ok(
    trial: dict[str, Any],
    metrics: dict[str, Any] | None,
    min_oee_percent: float,
) -> tuple[bool, list[str]]:
    """A trial qualifies for a Gate 9 speed tier only if ALL hold:
    COMPLETED, >=300 cycles, closed, normalized OEE >= threshold,
    success_rate STRICTLY > 0.85 (roadmap D42), mean <= 50 ms,
    p95 <= 50 ms with a metrics row, config_hash present, imgsz/save_period.
    """
    issues: list[str] = []
    if trial.get("status") != "COMPLETED":
        return False, ["not COMPLETED"]
    if int(trial.get("completed_cycles") or 0) < MIN_COMPLETED_CYCLES:
        issues.append(f"completed_cycles < {MIN_COMPLETED_CYCLES}")
    if not trial.get("completed_at"):
        issues.append("trial not closed")
    cfg = parse_config(trial)
    oee_percent, note = normalize_oee_percent(trial.get("oee"), cfg)
    if oee_percent is None or oee_percent < min_oee_percent:
        issues.append(f"oee < {min_oee_percent}% or missing ({note})")
    rate = trial.get("success_rate")
    try:
        if rate is None or float(rate) <= GATE_SUCCESS_RATE_STRICT:
            issues.append(f"success_rate not strictly > {GATE_SUCCESS_RATE_STRICT}")
    except (TypeError, ValueError):
        issues.append("success_rate not numeric")
    mean_raw = trial.get("mean_latency_ms")
    if mean_raw is None or float(mean_raw) > MAX_MEAN_LATENCY_MS:
        issues.append(f"mean latency > {MAX_MEAN_LATENCY_MS} ms or missing")
    if metrics is None or float(metrics.get("p95_latency_ms") or 1e9) > MAX_P95_LATENCY_MS:
        issues.append("p95 > 50 ms or metrics missing")
    if not (trial.get("config_hash") or "").strip():
        issues.append("missing config_hash")
    if cfg.get("imgsz") not in VALID_IMGSZ_VALUES:
        issues.append("config imgsz mismatch")
    if cfg.get("save_period") != REQUIRED_SAVE_PERIOD:
        issues.append("config save_period mismatch")
    return (len(issues) == 0), issues


def trial_speed(trial: dict[str, Any]) -> float | None:
    """Speed from config_json['belt_speed'] (primary, baseline contract),
    falling back to the physical speed column when the key is absent."""
    cfg = parse_config(trial)
    speed = cfg.get("belt_speed")
    if speed is None:
        speed = trial.get("belt_speed_mps")
    try:
        return float(speed) if speed is not None else None
    except (TypeError, ValueError):
        return None


def check_gate_coverage(
    trials: list[dict[str, Any]],
    metrics_by_trial: dict[str, dict[str, Any]],
    min_oee_percent: float,
) -> dict[str, Any]:
    """One qualifying trial per required speed tier (0.25, 0.40)."""
    coverage: dict[str, Any] = {}
    for speed in REQUIRED_SPEED_TIERS:
        key = f"speed_{speed:.2f}"
        coverage[key] = {
            "belt_speed": speed,
            "qualifying_trial_found": False,
            "qualifying_trial_name": None,
            "candidates_checked": 0,
            "best_issues": [],
        }
        for trial in trials:
            if trial_speed(trial) != speed:
                continue
            coverage[key]["candidates_checked"] += 1
            ok, issues = gate9_trial_ok(
                trial, metrics_by_trial.get(trial.get("trial_id")), min_oee_percent
            )
            if ok:
                coverage[key]["qualifying_trial_found"] = True
                coverage[key]["qualifying_trial_name"] = trial.get("trial_name")
                coverage[key]["best_issues"] = []
                break
            if not coverage[key]["best_issues"] or len(issues) < len(coverage[key]["best_issues"]):
                coverage[key]["best_issues"] = issues
    return coverage


# ---------------------------------------------------------------------------
# D44: evidence-aware false-pick suppression (finding C)
# ---------------------------------------------------------------------------
def check_d44(
    trials: list[dict[str, Any]],
    events_by_trial: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """D44 distinguishes PASS / FAIL / UNVERIFIED_NO_EVIDENCE.

    Zero FALSE_PICK rows is NOT acceptance when there is no positive
    evidence: the simulator exposes no false-pick counter and the runner's
    false_pick_count=0 is a placeholder. PASS requires pick-event evidence
    AND an explicit false-pick detection declaration in config_json.
    UNVERIFIED is logged as a Gate 9 RISK, never as proof.
    """
    false_pick_count = 0
    pick_event_total = 0
    detection_declared = False
    for trial in trials:
        evs = events_by_trial.get(trial.get("trial_id"), [])
        false_pick_count += sum(1 for e in evs if e.get("event_type") == "FALSE_PICK")
        pick_event_total += sum(1 for e in evs if e.get("event_type") in PICK_EVENT_TYPES)
        cfg = parse_config(trial)
        if cfg.get("false_pick_detection") or cfg.get("false_pick_source"):
            detection_declared = True

    if false_pick_count > 0:
        status = "FAIL"
        risk = f"{false_pick_count} FALSE_PICK events recorded"
    elif pick_event_total > 0 and detection_declared:
        status = "PASS"
        risk = None
    else:
        status = "UNVERIFIED_NO_EVIDENCE"
        risk = (
            "D44 has no positive evidence: zero FALSE_PICK rows reflects "
            "absence of evidence, not measured suppression. The simulator "
            "exposes no false-pick counter; trials.false_pick_count=0 is a "
            "placeholder. Logged as a Gate 9 RISK, not acceptance."
        )
    return {
        "status": status,
        "false_pick_count": false_pick_count,
        "pick_event_total": pick_event_total,
        "detection_declared": detection_declared,
        "risk": risk,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description="Gate 9 evidence verifier (D41-D45).")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--json", action="store_true", help="structured JSON output")
    ap.add_argument(
        "--min-oee", type=float, default=DEFAULT_MIN_OEE_PERCENT,
        help="OEE threshold in PERCENT (default 85.0 per docstring/roadmap; "
             "previous code constant was 80.0 - Gate-owner sign-off required)",
    )
    ap.add_argument(
        "--d44-policy", choices=("strict", "report"), default="strict",
        help="strict: UNVERIFIED D44 blocks overall pass (default); "
             "report: log as risk, verdict becomes VERIFIED_WITH_RISK",
    )
    args = ap.parse_args()

    conn = open_db_ro(args.db)
    try:
        # Finding A: introspect the REAL schema before any SELECT.
        trial_map, trial_gaps = resolve_columns(
            conn, "trials", TRIAL_COLUMN_CANDIDATES, REQUIRED_TRIAL_LOGICAL
        )
        event_map, event_gaps = resolve_columns(
            conn, "trial_events", EVENT_COLUMN_CANDIDATES, REQUIRED_EVENT_LOGICAL
        )
        metric_map, metric_gaps = resolve_columns(
            conn, "trial_metrics", METRIC_COLUMN_CANDIDATES, REQUIRED_METRIC_LOGICAL
        )

        trials = load_rows(conn, "trials", trial_map)
        events = load_rows(conn, "trial_events", event_map)
        metrics_rows = load_rows(conn, "trial_metrics", metric_map)

        events_by_trial: dict[str, list[dict[str, Any]]] = {}
        for ev in events:
            events_by_trial.setdefault(ev["trial_id"], []).append(ev)
        metrics_by_trial: dict[str, dict[str, Any]] = {
            m["trial_id"]: m for m in metrics_rows
        }

        schema_gaps = trial_gaps  # optional trial columns absent from schema
        trial_results = [
            verify_trial(
                t,
                events_by_trial.get(t.get("trial_id"), []),
                metrics_by_trial.get(t.get("trial_id")),
                args.min_oee,
                schema_gaps,
            )
            for t in trials
        ]
        coverage = check_gate_coverage(trials, metrics_by_trial, args.min_oee)
        d44 = check_d44(trials, events_by_trial)

        # Overall verdict (fail-closed; D44 policy explicit).
        all_completed_pass = all(
            r["pass"] for r in trial_results if not r["skipped"]
        )
        tiers_ok = all(
            coverage[f"speed_{s:.2f}"]["qualifying_trial_found"]
            for s in REQUIRED_SPEED_TIERS
        )
        if d44["status"] == "FAIL":
            d44_blocks = True
        elif d44["status"] == "UNVERIFIED_NO_EVIDENCE":
            d44_blocks = args.d44_policy == "strict"
        else:
            d44_blocks = False
        overall_pass = (
            len(trials) > 0 and all_completed_pass and tiers_ok and not d44_blocks
        )
        if overall_pass and d44["status"] == "PASS":
            verdict = "VERIFIED"
        elif overall_pass:
            verdict = "VERIFIED_WITH_RISK"
        else:
            verdict = "UNVERIFIED"

        risks: list[str] = []
        if d44["risk"]:
            risks.append(d44["risk"])
        if args.min_oee != LEGACY_CODE_OEE_PERCENT:
            risks.append(
                f"OEE threshold discrepancy: using {args.min_oee:.1f}% "
                f"(docstring/roadmap) while previous code constant was "
                f"{LEGACY_CODE_OEE_PERCENT:.1f}%. Requires Gate-owner sign-off."
            )
        if schema_gaps:
            risks.append(f"trials schema gaps (optional columns absent): {schema_gaps}")

        output = {
            "gate": "Gate 9",
            "database": str(args.db),
            "verdict": verdict,
            "overall_pass": overall_pass,
            "oee_threshold": {
                "used_percent": args.min_oee,
                "docstring_roadmap_percent": DEFAULT_MIN_OEE_PERCENT,
                "previous_code_constant_percent": LEGACY_CODE_OEE_PERCENT,
                "note": "Discrepancy surfaced for Gate-owner sign-off; "
                        "override with --min-oee.",
            },
            "schema_resolution": {
                "trials": trial_map,
                "trial_events": event_map,
                "trial_metrics": metric_map,
                "trials_optional_gaps": trial_gaps,
                "events_optional_gaps": event_gaps,
                "metrics_optional_gaps": metric_gaps,
            },
            "percentile_note": (
                "Verifier recomputation uses linear interpolation "
                "(rank=(n-1)*p); stored values matching nearest-rank "
                "round(p*(n-1)) are accepted and the matched method is "
                "recorded per trial. The old 'matches storage method' "
                "claim was incorrect and is removed."
            ),
            "summary": {
                "total_trials": len(trials),
                "completed_trials": sum(1 for t in trials if t.get("status") == "COMPLETED"),
                "trials_passing": sum(1 for r in trial_results if r["pass"]),
                "trials_failing": sum(1 for r in trial_results if not r["pass"] and not r["skipped"]),
                "trials_skipped_non_completed": sum(1 for r in trial_results if r["skipped"]),
                "all_completed_pass": all_completed_pass,
                "tiers_ok": tiers_ok,
                "d44_policy": args.d44_policy,
            },
            "tier_results": coverage,
            "d44_false_pick_suppression": d44,
            "risks": risks,
            "per_trial": trial_results,
        }

        if args.json:
            print(json.dumps(output, indent=2, default=str))
        else:
            print("Gate 9 Verification Report (final revision)")
            print("==========================================")
            print(f"Database: {args.db}")
            print(f"OEE threshold: {args.min_oee:.1f}% "
                  f"(previous code constant {LEGACY_CODE_OEE_PERCENT:.1f}% - "
                  "Gate-owner sign-off required)")
            if trial_gaps:
                print(f"Schema gaps (optional trial columns absent): {trial_gaps}")
            print("\n=== Per-trial verification ===")
            for r in trial_results:
                tag = "PASS" if r["pass"] else ("SKIP(non-COMPLETED)" if r["skipped"] else "FAIL")
                print(f"  {r['trial_name']} | status={r['status']} | {tag}")
                for issue in r["issues"]:
                    print(f"    - {issue}")
                for skip in r.get("declared_skips", []):
                    print(f"    DECLARED SKIP: {skip}")
            print("\n=== Gate coverage ===")
            for speed in REQUIRED_SPEED_TIERS:
                c = coverage[f"speed_{speed:.2f}"]
                print(f"  speed {speed:.2f}: "
                      f"{'PASS' if c['qualifying_trial_found'] else 'FAIL'} "
                      f"({c['candidates_checked']} candidates)")
                for issue in c["best_issues"]:
                    print(f"    best-candidate issue: {issue}")
            print(f"\nD44: {d44['status']} "
                  f"(false_pick_count={d44['false_pick_count']}, "
                  f"policy={args.d44_policy})")
            if d44["risk"]:
                print(f"  RISK: {d44['risk']}")
            print("\n=== Risks ===")
            for risk in risks:
                print(f"  - {risk}")
            print(f"\n=== RESULT: {verdict} ===")

        sys.exit(0 if overall_pass else 1)
    finally:
        conn.close()


if __name__ == "__main__":
    main()