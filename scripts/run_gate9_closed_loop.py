"""Gate 9 closed-loop runner: D42 (0.25 m/s) and D43 (0.40 m/s).

Aligned with the ACTUAL verify_gate9_evidence.py code (three corrected findings):

1. COMPLETED-only semantics: verify_trial() checks status FIRST and returns
   immediately if status != "COMPLETED" (only "trial not COMPLETED" is
   reported; the five assertions never run for unfinished trials). The
   mirror below reproduces this early return exactly. Since the verifier
   iterates ALL trials in the table, any leftover unfinished/inconsistent
   row makes it fail -> the runner mirrors the WHOLE table after writing,
   not just the new passes.

2. KNOWN VERIFIER BUG (risk, not a footnote): verify_trial() opens the
   trial_metrics connection via hardcoded DEFAULT_DB, NOT via the db_path
   passed through --db. With --db <custom>, trials/events are read from the
   custom DB but p95/p99 from the project default DB -> a VERIFIED verdict
   from that combination is unreliable. The runner cannot patch the
   verifier; it prints an explicit WARNING whenever --db deviates from the
   default path, records the risk in config_json, and recommends writing
   gate evidence to the default DB (omit --db) or patching verify_trial to
   use the passed db_path. The runner's own mirror reads metrics from the
   SAME connection (correct behavior), never reproducing the bug.

3. Full exit condition: main() requires
      all_pass AND gate_ok AND d42_verified AND d43_verified AND d45_verified
   where check_gate_coverage() returns only trial_025_good,
   trial_040_exists, pick_threshold_300, and main() defines
      d42_verified = gate["trial_025_good"]
      d43_verified = gate["trial_040_exists"]
      d45_verified = gate["pick_threshold_300"]
   i.e. the d-variables are ALIASES of the three gate flags (redundant but
   present). The mirror computes and prints every component separately so
   the reader sees exactly where each variable comes from.

Verifier read contract (unchanged, confirmed):
- belt speed ONLY from config_json["belt_speed"]; D42 strict float > 0.85;
  D43 existence-only; D45 total PICK_SUCCESS+PICK_FAILURE events >= 300.
- Tolerances: success_rate 1e-6, avg_latency_ms 1e-3, p95/p99 1e-6.
- Percentiles: p50 = statistics.median; p95/p99 linear interpolation
  rank = (n-1)*k. Recorded verbatim in config_json.
- false_picks / oee_metrics / batch_evaluations are never read -> no writes.

Roadmap v3.5 (35-page final edition):
- Gate 9: 300 cycles; D42 success > 85%; mean E2E latency <= 50 ms.
- DEV-03: imgsz in {640,800}, save_period=5 from ACTUAL sim config; a
  mismatch ABORTS (fix config, never fake the field).
- Step 0-A / J.1: real commit_hash, seed, urdf_version provenance.
- Review-strict p95 <= 50 ms enforced IN ADDITION, clearly labeled. The
  ~76 ms tail is a REAL pipeline failure (OBB transform scheduling /
  processing queue); never bypassed, never excluded.

Schema mapping (no ALTER TABLE): TRIAL_COLUMN_ALIASES applied BEFORE the
required-column check and PRAGMA filter (belt_speed_mps->conveyor_speed_mps,
detector_commit_hash->git_commit, ended_at->completed_at).
config_hash: sha256 over canonical sorted JSON without the hash, written
into config_json AND trials.config_hash, self-verified.
trial_events: exactly one row per spawned item; stored aggregates derive
from the SAME latencies; total_items == event count.
Cleanup: four audited DELETEs, FK-safe children-first, by id AND name,
orphan purge, fabricated false_picks purge, VACUUM. PRAGMA foreign_keys=ON.
Spawn guard: assert spawned >= items BEFORE any DB write;
seconds = max(480, items*1.3).

All comments and docstrings are in English.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import statistics
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(PROJECT_ROOT))

from simulation.closed_loop import run_closed_loop_simulation

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
DEFAULT_DB = PROJECT_ROOT / "backend" / "tracesort.db"
DEFAULT_ITEMS = 300
MIN_SECONDS = 480.0
SECONDS_PER_ITEM = 1.3
MOCK = False
WEIGHTS = PROJECT_ROOT / "models" / "yolo11n_obb_v34" / "best.pt"
URDF_PATH = PROJECT_ROOT / "simulation" / "assets" / "ur5" / "ur5.urdf"
SEED = 42
NOMINAL_FRAME_RATE = 25.0
DECLARED_IMGSZ = 640
REQUIRED_SAVE_PERIOD = 5
VALID_IMGSZ = (640, 800)

# Gate thresholds.
GATE_SUCCESS_RATE = 0.85        # enforced STRICT '>' (verifier D42)
GATE_MEAN_LATENCY_MS = 50.0     # roadmap mean E2E
GATE_P95_LATENCY_MS = 50.0      # review-strict tail

# Exact verifier tolerances.
RATE_TOL = 1e-6
AVG_TOL = 1e-3
PCT_TOL = 1e-6

GARBAGE_TRIAL_IDS = (
    "af1dbc36-1e71-4526-b1bf-bb8284c09a9e",
    "f72c26a6-3333-4b4e-b801-48ca1dd859ad",
)
GARBAGE_TRIAL_NAMES = ("D41_test_trial", "D42_D42_trial1_trial")

TRIAL_COLUMN_ALIASES: dict[str, str] = {
    "belt_speed_mps": "conveyor_speed_mps",
    "detector_commit_hash": "git_commit",
    "ended_at": "completed_at",
}

SUCCESS_TOKENS = {"picked", "pick_success", "success", "pick", "placed_bin"}
BYPASS_TOKENS = {"bypass", "bypass_residue", "residue", "residue_bin_0"}
FLOOR_TOKENS = {"floor", "floor_reject", "rejected_floor", "pick_failed"}
INCOMPLETE_TOKENS = {"incomplete", "timeout", "expired", "none"}
OUTCOME_KEYS = ("outcome", "decision", "result", "status", "final_state")
LATENCY_KEYS = ("latency_ms", "cycle_time_ms", "item_latency_ms", "latency")
ITEM_EVENT_TYPES = {"item", "item_decision", "decision", "pick", "pick_result"}

PERCENTILE_RECIPE = (
    "p50=statistics.median(sorted); p95/p99=linear interpolation "
    "rank=(n-1)*k, f=floor(rank), c=min(f+1,n-1), "
    "value=s[f]*(c-rank)+s[c]*(rank-f) (s[f] if f==c)"
)

VERIFIER_KNOWN_BUG = (
    "verify_trial() opens trial_metrics via hardcoded DEFAULT_DB instead of "
    "the --db path; with a custom --db, percentiles are compared against the "
    "wrong database and VERIFIED is unreliable. Patch verify_trial to use "
    "db_path, or run the verifier against the default DB."
)


# ---------------------------------------------------------------------------
# Provenance
# ---------------------------------------------------------------------------
def get_git_commit_hash() -> str:
    """Real git HEAD short hash; exit if unavailable."""
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, cwd=str(PROJECT_ROOT), timeout=5,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    raise SystemExit("FATAL: cannot resolve git commit hash; run inside the repo.")


def get_urdf_version() -> str:
    """SHA-256 prefix of the actual URDF file."""
    if not URDF_PATH.exists():
        raise SystemExit(f"FATAL: URDF not found: {URDF_PATH}")
    return f"ur5-{hashlib.sha256(URDF_PATH.read_bytes()).hexdigest()[:12]}"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------
def connect(db_path: Path) -> sqlite3.Connection:
    """Open with FK enforcement; never create a missing file."""
    if not db_path.exists():
        raise SystemExit(f"FATAL: database not found: {db_path}")
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    return conn


def table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if not cols:
        raise SystemExit(f"FATAL: table '{table}' missing. Apply migrations first.")
    return cols
def not_null_required_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """Return NOT NULL columns that have no default and are not PK-managed.

    These must be present and non-NULL in any inserted row. Converts an opaque
    sqlite3.IntegrityError into a fail-fast, named-column SystemExit.
    """
    out = set()
    for r in conn.execute(f"PRAGMA table_info({table})").fetchall():
        # PRAGMA table_info: 0=cid 1=name 2=type 3=notnull 4=dflt_value 5=pk
        if r[3] and r[4] is None and not r[5]:
            out.add(r[1])
    return out


def insert_row(
    conn: sqlite3.Connection,
    table: str,
    row: dict,
    required: set[str],
    aliases: dict[str, str] | None = None,
) -> None:
    """Insert one row: alias-map first, then fail-fast on the schema contract.

    Order: resolve logical->physical aliases; verify required physical columns
    exist; verify required values present; verify every NOT NULL-without-default
    column is present AND non-NULL; then insert. Unknown optional fields are
    reported, never silently dropped.
    """
    aliases = aliases or {}
    mapped: dict = {}
    for key, value in row.items():
        target = aliases.get(key, key)
        if target in mapped and mapped[target] is not None:
            continue
        mapped[target] = value

    cols = table_columns(conn, table)
    required_physical = {aliases.get(k, k) for k in required}

    missing_schema = required_physical - cols
    if missing_schema:
        raise SystemExit(
            f"FATAL: {table} missing required columns: {sorted(missing_schema)}. "
            "Extend the migration before rerunning."
        )

    used = {k: v for k, v in mapped.items() if k in cols}

    missing_values = required_physical - set(used)
    if missing_values:
        raise SystemExit(
            f"FATAL: {table} row missing required values: {sorted(missing_values)}"
        )

    not_null = not_null_required_columns(conn, table)
    missing_not_null = not_null - set(used)
    if missing_not_null:
        raise SystemExit(
            f"FATAL: {table} row missing NOT NULL columns without defaults: "
            f"{sorted(missing_not_null)}. Do not insert NULL."
        )
    null_not_null = sorted(k for k in used if k in not_null and used[k] is None)
    if null_not_null:
        raise SystemExit(
            f"FATAL: {table} row has NULL for NOT NULL columns: {null_not_null}"
        )

    skipped = sorted(set(mapped) - set(used))
    if skipped:
        print(f"  INFO: {table} skipped non-schema fields: {skipped}")

    names = ", ".join(used)
    marks = ", ".join("?" for _ in used)
    conn.execute(
        f"INSERT INTO {table} ({names}) VALUES ({marks})", tuple(used.values())
    )


def warn_cross_db_metrics_bug(db_path: Path) -> bool:
    """Finding #2: warn if --db deviates from the verifier's hardcoded DEFAULT_DB.

    Returns True if the cross-DB risk is active.
    """
    if db_path.resolve() == DEFAULT_DB.resolve():
        return False
    print("WARNING (known verifier bug): verify_gate9_evidence.py reads")
    print(f"  trials/events from --db ({db_path}),")
    print(f"  but trial_metrics p95/p99 from hardcoded DEFAULT_DB ({DEFAULT_DB}).")
    print("  A VERIFIED verdict from that combination is UNRELIABLE.")
    print("  Mitigation: omit --db (write gate evidence to the default DB)")
    print("  or patch verify_trial() to use the passed db_path.")
    return True


def cleanup_legacy(conn: sqlite3.Connection) -> None:
    """Four audited DELETEs, FK-safe children-first, by id AND name, + VACUUM."""
    print("=== LEGACY CLEANUP (foreign_keys=ON, children-first) ===")
    ids = set(GARBAGE_TRIAL_IDS)
    ph_names = ", ".join("?" for _ in GARBAGE_TRIAL_NAMES)
    ids.update(r[0] for r in conn.execute(
        f"SELECT trial_id FROM trials WHERE trial_name IN ({ph_names})",
        GARBAGE_TRIAL_NAMES,
    ))
    ids = tuple(sorted(ids))
    ph = ", ".join("?" for _ in ids)
    for tbl in ("trial_events", "trial_metrics"):
        n = conn.execute(f"DELETE FROM {tbl} WHERE trial_id IN ({ph})", ids).rowcount
        print(f"  {tbl}: deleted {n} rows belonging to garbage trials")
    n = conn.execute(
        "DELETE FROM trial_events WHERE trial_id NOT IN (SELECT trial_id FROM trials)"
    ).rowcount
    print(f"  trial_events: deleted {n} orphan rows")
    n = conn.execute(
        "DELETE FROM trial_metrics WHERE trial_id NOT IN (SELECT trial_id FROM trials)"
    ).rowcount
    print(f"  trial_metrics: deleted {n} orphan rows")
    n = conn.execute("DELETE FROM false_picks WHERE reason = 'simulation_run'").rowcount
    print(f"  false_picks: deleted {n} fabricated rows")
    n = conn.execute(f"DELETE FROM trials WHERE trial_id IN ({ph})", ids).rowcount
    print(f"  trials: deleted {n} garbage rows")
    conn.commit()
    conn.execute("VACUUM")
    print("  VACUUM complete.")


def replace_prior_gate9(conn: sqlite3.Connection, speeds: list[float]) -> None:
    """Delete prior gate9_* trials for the given speeds (children first)."""
    for speed in speeds:
        rows = conn.execute(
            "SELECT trial_id FROM trials "
            "WHERE trial_name LIKE 'gate9_%' AND conveyor_speed_mps = ?",
            (speed,),
        ).fetchall()
        for r in rows:
            tid = r[0]
            conn.execute("DELETE FROM trial_events WHERE trial_id = ?", (tid,))
            conn.execute("DELETE FROM trial_metrics WHERE trial_id = ?", (tid,))
            conn.execute("DELETE FROM trials WHERE trial_id = ?", (tid,))
            print(f"  --replace: removed prior trial {tid[:8]}... (speed={speed})")
    conn.commit()


# ---------------------------------------------------------------------------
# Statistics: exact verifier recipe
# ---------------------------------------------------------------------------
def compute_percentiles(values: list[float]) -> dict[str, float]:
    """p50 = median; p95/p99 = linear interpolation rank=(n-1)*k."""
    s = sorted(values)
    n = len(s)

    def lin(p: float) -> float:
        if n == 1:
            return s[0]
        rank = (n - 1) * p
        f = int(rank)
        c = min(f + 1, n - 1)
        return s[f] if f == c else s[f] * (c - rank) + s[c] * (rank - f)

    return {"p50": statistics.median(s), "p95": lin(0.95), "p99": lin(0.99)}


# ---------------------------------------------------------------------------
# Per-item records (real source, loud failure on drift)
# ---------------------------------------------------------------------------
def classify(value) -> str:
    if isinstance(value, bool):
        return "picked" if value else "incomplete"
    v = str(value).strip().lower()
    if v in SUCCESS_TOKENS:
        return "picked"
    if v in BYPASS_TOKENS:
        return "bypass"
    if v in FLOOR_TOKENS:
        return "floor"
    if v in INCOMPLETE_TOKENS:
        return "incomplete"
    raise SystemExit(f"FATAL: unknown item outcome value: {value!r}")


def extract_latency(item: dict) -> float | None:
    for key in LATENCY_KEYS:
        val = item.get(key)
        if val is not None:
            try:
                return float(val)
            except (TypeError, ValueError):
                continue
    return None


def collect_item_records(summary: dict, telemetry: list[dict]) -> list[dict]:
    """One record per spawned item with outcome AND latency_ms; never guesses."""
    source_name, items = None, None
    for key in ("stream_decisions", "items"):
        cand = summary.get(key)
        if isinstance(cand, list) and cand and isinstance(cand[0], dict):
            source_name, items = f"summary['{key}']", cand
            break
    if items is None:
        items = [r for r in telemetry if r.get("event") in ITEM_EVENT_TYPES]
        source_name = "telemetry item events"
    if not items:
        raise SystemExit(
            "FATAL: no per-item outcome source found. "
            f"summary keys={sorted(summary.keys())}; "
            f"telemetry events={sorted({r.get('event') for r in telemetry})}."
        )
    records, missing_latency = [], 0
    for idx, item in enumerate(items):
        raw = next((item[k] for k in OUTCOME_KEYS if item.get(k) is not None), None)
        if raw is None and "success" in item:
            raw = item["success"]
        if raw is None:
            raise SystemExit(
                f"FATAL: item {idx} from {source_name} has no outcome key. "
                f"Keys: {sorted(item.keys())}"
            )
        lat = extract_latency(item)
        if lat is None:
            missing_latency += 1
        records.append({
            "category": classify(raw), "latency_ms": lat,
            "track_id": item.get("track_id", item.get("id", idx + 1)),
            "timestamp_ms": item.get("timestamp_ms", item.get("t_ms")),
            "target_bin": item.get("target_bin"), "index": idx,
        })
    if missing_latency:
        print(
            f"NOTE: {missing_latency}/{len(records)} items lack a per-item latency key (not fabricated). "
            f"First item keys: {sorted(items[0].keys())}. Do not fabricate."
        )
    counts = {c: sum(1 for r in records if r["category"] == c)
              for c in ("picked", "bypass", "floor", "incomplete")}
    expected = {
        "picked": summary["pick_success_count"], "bypass": summary["bypass_count"],
        "floor": summary["floor_count"], "incomplete": summary["incomplete_count"],
    }
    if len(records) != summary["items_spawned"] or counts != expected:
        raise SystemExit(
            f"FATAL: item records disagree with counters. items={len(records)} "
            f"vs spawned={summary['items_spawned']}; {counts} vs {expected}"
        )
    print(f"  Item records from {source_name}: {counts}")
    return records


# ---------------------------------------------------------------------------
# One simulation pass (exactly ONE run per speed)
# ---------------------------------------------------------------------------
def run_pass(speed, items, seconds, commit_hash, urdf_version) -> dict:
    gate = "D42" if speed == 0.25 else "D43"
    print(f"\n=== {gate}: belt_speed={speed} m/s, items={items}, seconds={seconds:.0f} ===")
    started_at = now_iso()
    summary = run_closed_loop_simulation(
        headless=True, fast=True, mock=MOCK, weights=str(WEIGHTS), device="cpu",
        num_items=items, seconds=seconds, belt_speed=speed,
    )
    ended_at = now_iso()

    # Summary dict IS the result; direct indexing fails loudly on drift.
    spawned    = summary["items_spawned"]
    frames     = summary["frames_executed"]
    picked     = summary["pick_success_count"]
    bypassed   = summary["bypass_count"]
    floor      = summary["floor_count"]
    incomplete = summary["incomplete_count"]
    status     = summary["status"]
    print(f"  spawned={spawned} frames={frames} picked={picked} "
          f"bypassed={bypassed} floor={floor} incomplete={incomplete} status={status}")

    # Guard BEFORE any DB write.
    assert spawned >= items, f"stream too short: {spawned}/{items}"

    # DEV-03: actual detector config; abort on mismatch, never fake.
    imgsz = summary.get("imgsz", DECLARED_IMGSZ)
    save_period = summary.get("save_period", REQUIRED_SAVE_PERIOD)
    if imgsz not in VALID_IMGSZ:
        raise SystemExit(f"FATAL: imgsz={imgsz} not in {VALID_IMGSZ}; fix the config.")
    if save_period != REQUIRED_SAVE_PERIOD:
        raise SystemExit(f"FATAL: save_period={save_period} != {REQUIRED_SAVE_PERIOD}.")

    tel = Path(summary["telemetry_path"])
    if not tel.exists():
        raise SystemExit(f"FATAL: telemetry file not found: {tel}")
    telemetry = [json.loads(l) for l in tel.read_text(encoding="utf-8").splitlines() if l.strip()]
    frame_ms = [float(r["frame_ms"]) for r in telemetry
                if r.get("event") == "frame" and r.get("frame_ms") is not None]

    item_records = collect_item_records(summary, telemetry)
    # Option A: per-item records expose no latency key (ttg_ms is time-to-go,
    # NOT latency, and is never substituted). Declare the measurement domain.
    item_lats = [float(r["latency_ms"]) for r in item_records
                 if r["latency_ms"] is not None]
    if item_lats:
        latencies = item_lats
        latency_domain = "item"
        latency_source_used = "per-item latency_ms from simulation item records"
    else:
        latencies = [float(v) for v in frame_ms]
        latency_domain = "frame"
        latency_source_used = (
            "telemetry frame_ms (per-frame pipeline); per-item records expose no "
            "latency key (ttg_ms is time-to-go, not latency); not fabricated"
        )
        print(f"  latency domain=frame: {len(latencies)} telemetry frame_ms samples")
    if not latencies:
        raise SystemExit(f"FATAL: no latency samples (per-item or frame_ms) for {tel}")
    pv = compute_percentiles(latencies)
    mean_lat = statistics.fmean(latencies)
    jitter = statistics.stdev(latencies) if len(latencies) > 1 else 0.0

    frame_stats = None
    if frame_ms:
        fv = compute_percentiles(frame_ms)
        frame_stats = {
            "count": len(frame_ms),
            "mean_ms": round(statistics.fmean(frame_ms), 6),
            "p50_ms": round(fv["p50"], 6), "p95_ms": round(fv["p95"], 6),
            "p99_ms": round(fv["p99"], 6), "max_ms": round(max(frame_ms), 6),
            "frames_over_50ms": sum(1 for v in frame_ms if v > GATE_P95_LATENCY_MS),
        }

    # OEE = A*P*Q; bypass excluded from Q (never pick candidates).
    availability = 1.0 if status == "completed" else min(
        1.0, frames / (seconds * NOMINAL_FRAME_RATE))
    items_processed = summary.get("items_processed", picked + bypassed + floor + incomplete)
    performance = min(1.0, items_processed / max(items, 1))
    quality = picked / max(picked + floor + incomplete, 1)
    oee = availability * performance * quality
    success_rate = picked / max(spawned, 1)  # D42 strict pick-only, unchanged
    pick_only_rate = success_rate
    pick_plus_diversion_rate = (picked + bypassed) / max(spawned, 1)  # audit-only

    print(f"  item latency mean={mean_lat:.2f} p50={pv['p50']:.2f} "
          f"p95={pv['p95']:.2f} p99={pv['p99']:.2f} ms")
    if frame_stats:
        print(f"  frame pipeline mean={frame_stats['mean_ms']:.2f} "
              f"p95={frame_stats['p95_ms']:.2f} ms "
              f"({frame_stats['frames_over_50ms']} frames >50 ms)")
    print(f"  success_rate={success_rate:.3f} OEE={oee:.3f} "
          f"(A={availability:.3f} P={performance:.3f} Q={quality:.3f})")

    return {
        "gate": gate, "speed": speed, "items": items, "seconds": seconds,
        "started_at": started_at, "ended_at": ended_at,
        "spawned": spawned, "frames": frames, "picked": picked,
        "bypassed": bypassed, "floor": floor, "incomplete": incomplete,
        "items_processed": items_processed, "status": status,
        "success_rate": success_rate, "mean_lat": mean_lat,
        "pick_only_rate": pick_only_rate,
        "pick_plus_diversion_rate": pick_plus_diversion_rate,
        "latency_domain": latency_domain,
        "latency_source_used": latency_source_used,
        "p50": pv["p50"], "p95": pv["p95"], "p99": pv["p99"], "jitter": jitter,
        "availability": availability, "performance": performance,
        "quality": quality, "oee": oee, "imgsz": imgsz, "save_period": save_period,
        "commit_hash": commit_hash, "urdf_version": urdf_version,
        "telemetry_path": str(tel), "frame_stats": frame_stats,
        "item_records": item_records,
    }


# ---------------------------------------------------------------------------
# DB writes: 1 trials + 1 trial_metrics + N trial_events. No false_picks.
# ---------------------------------------------------------------------------
def write_pass(conn: sqlite3.Connection, m: dict) -> str:
    trial_id = str(uuid.uuid4())
    config = {
        "belt_speed": m["speed"],            # the ONLY speed key the verifier reads
        "items_requested": m["items"], "seed": SEED, "seconds": m["seconds"],
        "mock": MOCK, "weights": WEIGHTS.name,
        "imgsz": m["imgsz"], "save_period": m["save_period"],
        "nominal_frame_rate": NOMINAL_FRAME_RATE,
        "commit_hash": m["commit_hash"], "urdf_version": m["urdf_version"],
        "telemetry_path": m["telemetry_path"],
        "oee_scale": "fraction 0..1; oee = A*P*Q; same value in trials.oee",
        "raw_summary": {
            "items_spawned": m["spawned"], "frames_executed": m["frames"],
            "pick_success_count": m["picked"], "bypass_count": m["bypassed"],
            "floor_count": m["floor"], "incomplete_count": m["incomplete"],
            "items_processed": m["items_processed"], "status": m["status"],
        },
        "oee_formula": {
            "definition": "OEE = A * P * Q",
            "availability": "1.0 if status=='completed' else frames/(seconds*25), capped 1.0",
            "performance": "items_processed / items_requested, capped 1.0",
            "quality": "picked/(picked+floor+incomplete); bypass excluded",
        },
        "latency_source": m["latency_source_used"],
        "latency_domain": m["latency_domain"],
        "latency_evidence_contract": (
            "domain=item: events carry per-item latency_ms; aggregates recomputable. "
            "domain=frame: events carry latency_ms=null (no per-item latency exists); "
            "aggregates derive from telemetry frame_ms, stored in trial_metrics AND "
            "frame_pipeline_stats. Event-latency recomputation is DECLARED "
            "NOT_APPLICABLE (logged, never a silent skip). Percentiles are cross-checked "
            "two-tier: raw telemetry frame_ms when the file exists, else embedded "
            "frame_pipeline_stats; the tier used is always logged."
        ),
        "success_rate_definitions": {
            "pick_only_rate": m["pick_only_rate"],
            "pick_plus_diversion_rate": m["pick_plus_diversion_rate"],
            "counts": {"picked": m["picked"], "bypassed": m["bypassed"],
                       "spawned": m["spawned"]},
            "pick_only_formula": "picked / spawned",
            "pick_plus_diversion_formula": "(picked + bypassed) / spawned; "
                                           "bypass = Stream 0 residue to Bin 0 by design",
            "verdict_uses": "pick_only_rate (strict; pending Gate owner ruling on D42)",
        },
        "percentile_method": PERCENTILE_RECIPE,
        "trial_events_contract": "one row per spawned item; PICK_SUCCESS=picked; "
                                 "PICK_FAILURE=bypass/floor/incomplete (true category "
                                 "in data_json.outcome); total_items == event count",
        "config_hash_recipe": "sha256(json.dumps(config_without_config_hash, "
                              "sort_keys=True).encode('utf-8')).hexdigest()",
        "verifier_semantics": {
            "completed_only": "five assertions run ONLY for status=='COMPLETED'; "
                              "other trials fail early with 'trial not COMPLETED'",
            "exit_condition": "all_pass AND gate_ok AND d42 AND d43 AND d45; "
                              "d42/d43/d45 are aliases of trial_025_good/"
                              "trial_040_exists/pick_threshold_300",
            "known_bug": VERIFIER_KNOWN_BUG,
        },
        "frame_pipeline_stats": m["frame_stats"],
        "db_schema_metadata": {
            "label": "gate9_closed_loop",
            "scenario_map": "0.25->nominal, 0.40->high_speed, else->clutter",
            "source": "simulation",
            "planned_ms": int(m["seconds"] * 1000),
            "items_total": m["spawned"],
            "note": (
                "Metadata required by the live trials schema CHECK constraints. "
                "These describe the evidence batch, not performance measurements."
            ),
        },
    }
    config_hash = hashlib.sha256(
        json.dumps(config, sort_keys=True).encode("utf-8")).hexdigest()
    config["config_hash"] = config_hash

    # Live schema CHECK constraints (PRAGMA/sqlite_master dump):
    #   scenario IN ('nominal','high_speed','clutter'); source IN ('simulation','hardware')
    # Gate 9 tiers: D42 = 0.25 m/s nominal, D43 = 0.40 m/s high_speed.
    if abs(m["speed"] - 0.25) < 1e-9:
        scenario = "nominal"
    elif abs(m["speed"] - 0.40) < 1e-9:
        scenario = "high_speed"
    else:
        scenario = "clutter"  # defensive; not exercised by D42/D43
    source = "simulation"
    label = "gate9_closed_loop"

    trials_row = {
        "trial_id": trial_id,
        "trial_name": f"gate9_{m['gate']}_{m['speed']}mps",
        "config_json": json.dumps(config, sort_keys=True),
        "status": "COMPLETED",
        # measured item counts
        "total_items": m["spawned"],
        "picked_items": m["picked"],
        "items_total": m["spawned"],
        "target_cycles": m["items"],
        "completed_cycles": m["spawned"],
        # measured success / quality
        "success_rate": m["success_rate"],
        "false_pick_count": 0,
        # measured latency aggregates (frame domain when per-item latency absent)
        "mean_latency_ms": m["mean_lat"],
        "avg_latency_ms": m["mean_lat"],
        "p95_latency_ms": m["p95"],
        "p99_latency_ms": m["p99"],
        # OEE: fraction in oee, percent in oee_percent (scale in config_json)
        "oee": m["oee"],
        "oee_percent": m["oee"] * 100.0,
        # speed: both physical variants (belt_speed_mps is NOT NULL)
        "belt_speed_mps": m["speed"],
        "conveyor_speed_mps": m["speed"],
        # provenance: both physical variants
        "git_commit": m["commit_hash"],
        "detector_commit_hash": m["commit_hash"],
        "config_hash": config_hash,
        "urdf_version": m["urdf_version"],
        "seed": SEED,
        # timestamps: both physical variants
        "started_at": m["started_at"],
        "completed_at": m["ended_at"],
        "ended_at": m["ended_at"],
        # schema-required metadata (NOT NULL + CHECK), not performance evidence
        "label": label,
        "scenario": scenario,
        "source": source,
        "planned_ms": int(m["seconds"] * 1000),
    }
    insert_row(conn, "trials", trials_row, required={
        "trial_id", "trial_name", "config_json", "status",
        "total_items", "picked_items", "items_total",
        "target_cycles", "completed_cycles",
        "success_rate", "false_pick_count",
        "mean_latency_ms", "avg_latency_ms", "p95_latency_ms", "p99_latency_ms",
        "oee", "oee_percent",
        "belt_speed_mps", "conveyor_speed_mps",
        "git_commit", "detector_commit_hash",
        "config_hash", "urdf_version", "seed",
        "started_at", "completed_at", "ended_at",
        "label", "scenario", "source", "planned_ms",
    }, aliases=None)

    insert_row(conn, "trial_metrics", {
        "trial_id": trial_id, "p50_latency_ms": m["p50"],
        "p95_latency_ms": m["p95"], "p99_latency_ms": m["p99"],
        "jitter_ms": m["jitter"], "oee_availability": m["availability"],
        "oee_performance": m["performance"], "oee_quality": m["quality"],
        "oee": m["oee"], "computed_at": m["ended_at"],
    }, required={"trial_id", "p50_latency_ms", "p95_latency_ms", "p99_latency_ms",
                 "jitter_ms", "oee_availability", "oee_performance",
                 "oee_quality", "oee"})

    # --- trial_events: one row per spawned item ---
    # The simulator exposes no per-item timestamp and no per-item latency key
    # (items carry ttg_ms = time-to-go, never used as latency). To satisfy the
    # live trial_events NOT NULL contract (timestamp_ms, ts) without fabricating
    # per-item time, every item event is stamped at trial completion and the
    # semantics are declared in data_json.timestamp_semantics / latency_domain.
    try:
        ended_dt = datetime.fromisoformat(m["ended_at"])
    except ValueError:
        ended_dt = datetime.now(timezone.utc)
    ended_ts_ms = int(ended_dt.timestamp() * 1000)
    for r in m["item_records"]:
        event_type = "PICK_SUCCESS" if r["category"] == "picked" else "PICK_FAILURE"
        conn.execute(
            "INSERT INTO trial_events "
            "(event_id, trial_id, event_type, track_id, timestamp_ms, data_json, ts) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()), trial_id, event_type, int(r["track_id"]),
                ended_ts_ms,
                json.dumps({
                    "latency_ms": None,
                    "latency_domain": m.get("latency_domain", "frame"),
                    "outcome": r["category"],
                    "belt_speed": m["speed"],
                    "target_bin": r["target_bin"],
                    "cycle": r["index"] + 1,
                    "timestamp_semantics": (
                        "trial_completion_time; simulator exposes no per-item "
                        "timestamp; not a measured per-item latency"
                    ),
                }),
                m["ended_at"],
            ),
        )

    # NO false_picks insert (verifier never reads it; zero = zero rows).
    conn.commit()
    print(f"  Persisted {trial_id[:8]}...: 1 trials, 1 trial_metrics, "
          f"{len(m['item_records'])} trial_events rows.")
    return trial_id


# ---------------------------------------------------------------------------
# Verifier mirror: EXACT semantics of verify_gate9_evidence.py
# ---------------------------------------------------------------------------
def mirror_verify_trial(conn: sqlite3.Connection, t: sqlite3.Row) -> dict:
    """Mirror verify_trial(): COMPLETED-only early return + five assertions.

    Metrics are read from the SAME connection (correct behavior). The real
    verifier's DEFAULT_DB bug is warned about separately, not reproduced.
    """
    res = {"trial_name": t["trial_name"], "trial_id": t["trial_id"],
           "status": t["status"], "pass": True, "failures": []}
    try:
        cfg = json.loads(t["config_json"] or "{}")
    except (json.JSONDecodeError, TypeError):
        cfg = {}
    res["belt_speed"] = cfg.get("belt_speed")

    # Finding #1: early return BEFORE any of the five assertions.
    if t["status"] != "COMPLETED":
        res["pass"] = False
        res["failures"].append("trial not COMPLETED")
        return res

    ev = conn.execute(
        "SELECT event_type, data_json FROM trial_events WHERE trial_id = ?",
        (t["trial_id"],)).fetchall()

    # Assertion 1: total_items == event count.
    if t["total_items"] != len(ev):
        res["pass"] = False
        res["failures"].append(f"total_items={t['total_items']} != event_count={len(ev)}")

    # Assertion 2: picked_items == PICK_SUCCESS count.
    succ = sum(1 for e in ev if e["event_type"] == "PICK_SUCCESS")
    if t["picked_items"] != succ:
        res["pass"] = False
        res["failures"].append(f"picked_items={t['picked_items']} != PICK_SUCCESS={succ}")

    # Assertion 3: success_rate within 1e-6 (0.0 when no events, like verifier).
    rate = succ / len(ev) if ev else 0.0
    stored_rate = t["success_rate"]
    if stored_rate is None:
        res["pass"] = False
        res["failures"].append("stored success_rate is None")
    elif abs(rate - float(stored_rate)) > RATE_TOL:
        res["pass"] = False
        res["failures"].append(f"success_rate {rate:.6f} != stored {float(stored_rate):.6f}")

    # Option A: the latency domain selects the evidence path. A skip is DECLARED
    # and LOGGED, never a silent elif. Two-tier cross-check, tier always logged.
    domain = cfg.get("latency_domain", "item")
    res["latency_domain"] = domain
    res["declared_skips"] = []
    # Recompute per-item event latencies; needed by both item and frame branches.
    # Restores the extraction loop that patch F accidentally dropped, fixing the
    # NameError: name 'lats' is not defined at the frame-domain guard. In frame
    # domain events carry latency_ms=null, so lats stays empty and the
    # "frame domain but events carry samples" guard correctly does not fire.
    lats = []
    for e in ev:
        try:
            v = json.loads(e["data_json"]).get("latency_ms")
            if v is not None:
                lats.append(float(v))
        except (json.JSONDecodeError, TypeError, ValueError):
            continue
    stored_avg = t["avg_latency_ms"]
    mm = conn.execute(
        "SELECT p95_latency_ms, p99_latency_ms FROM trial_metrics WHERE trial_id = ?",
        (t["trial_id"],)).fetchone()
    if stored_avg is None:
        res["pass"] = False
        res["failures"].append("stored avg_latency_ms is None")
    if mm is None:
        res["pass"] = False
        res["failures"].append("trial_metrics row missing")

    if domain == "frame":
        res["declared_skips"].append(
            "event-latency recomputation NOT_APPLICABLE (latency_domain=frame)"
        )
        # Tier 1: raw telemetry recompute (strongest). Tier 2: embedded stats.
        ref, tier = None, None
        tel_path = cfg.get("telemetry_path")
        if tel_path and Path(tel_path).exists():
            recs = [json.loads(l) for l in
                    Path(tel_path).read_text(encoding="utf-8").splitlines() if l.strip()]
            fm = [float(r["frame_ms"]) for r in recs
                  if r.get("event") == "frame" and r.get("frame_ms") is not None]
            if fm:
                fpv = compute_percentiles(fm)
                ref = {"mean_ms": statistics.fmean(fm),
                       "p95_ms": fpv["p95"], "p99_ms": fpv["p99"]}
                tier = f"tier1 raw telemetry frame_ms (n={len(fm)})"
        if ref is None:
            fps = cfg.get("frame_pipeline_stats") or {}
            if fps:
                ref = fps
                tier = "tier2 embedded frame_pipeline_stats (telemetry unavailable)"
        if ref is None:
            res["pass"] = False
            res["failures"].append("frame domain declared but no frame evidence available")
        else:
            res["declared_skips"].append(f"frame cross-check source: {tier}")
            if stored_avg is not None and abs(
                    float(ref["mean_ms"]) - float(stored_avg)) > AVG_TOL:
                res["pass"] = False
                res["failures"].append("avg_latency_ms != frame evidence mean")
            if mm is not None:
                if abs(float(ref["p95_ms"]) - float(mm["p95_latency_ms"])) > PCT_TOL:
                    res["pass"] = False
                    res["failures"].append("trial_metrics.p95 != frame evidence p95")
                if abs(float(ref["p99_ms"]) - float(mm["p99_latency_ms"])) > PCT_TOL:
                    res["pass"] = False
                    res["failures"].append("trial_metrics.p99 != frame evidence p99")
        if lats:
            res["pass"] = False
            res["failures"].append("frame domain declared but events carry latency samples")
    elif lats:
        avg = statistics.fmean(lats)
        if stored_avg is not None and abs(avg - float(stored_avg)) > AVG_TOL:
            res["pass"] = False
            res["failures"].append(f"avg {avg:.6f} != stored {float(stored_avg):.6f}")
        if mm is not None:
            pv = compute_percentiles(lats)
            if abs(pv["p95"] - float(mm["p95_latency_ms"])) > PCT_TOL:
                res["pass"] = False
                res["failures"].append("p95 mismatch vs trial_metrics")
            if abs(pv["p99"] - float(mm["p99_latency_ms"])) > PCT_TOL:
                res["pass"] = False
                res["failures"].append("p99 mismatch vs trial_metrics")
    else:
        res["pass"] = False
        res["failures"].append("no latency data in events and latency_domain != frame")
    return res


def mirror_gate_coverage(conn: sqlite3.Connection) -> dict:
    """Mirror check_gate_coverage(): belt_speed ONLY from config_json."""
    trials = conn.execute(
        "SELECT config_json, success_rate FROM trials").fetchall()
    trial_025_good = False
    trial_040_exists = False
    for t in trials:
        try:
            speed = json.loads(t["config_json"] or "{}").get("belt_speed")
        except (json.JSONDecodeError, TypeError):
            continue
        if speed == 0.25:
            try:
                if float(t["success_rate"]) > 0.85:   # STRICT, like verifier
                    trial_025_good = True
            except (TypeError, ValueError):
                pass
        if speed == 0.40:
            trial_040_exists = True
    pick_count = conn.execute(
        "SELECT COUNT(*) FROM trial_events "
        "WHERE event_type IN ('PICK_SUCCESS','PICK_FAILURE')").fetchone()[0]
    return {
        "trial_025_good": trial_025_good,
        "trial_040_exists": trial_040_exists,
        "pick_event_total": pick_count,
        "pick_threshold_300": pick_count >= 300,
    }


def verifier_mirror(conn: sqlite3.Connection, db_path: Path) -> bool:
    """Mirror the FULL verifier exit condition over the WHOLE trials table.

    Finding #3: exit = all_pass AND gate_ok AND d42 AND d43 AND d45, where
    d42/d43/d45 are aliases of the three gate flags (defined in main() of
    the verifier). Every component is printed separately.
    """
    print("\n=== VERIFIER MIRROR (whole trials table, exact semantics) ===")
    cross_db_risk = warn_cross_db_metrics_bug(db_path)
    trials = conn.execute("SELECT * FROM trials ORDER BY created_at").fetchall()
    results = [mirror_verify_trial(conn, t) for t in trials]
    for r in results:
        verdict = "PASS" if r["pass"] else "FAIL"
        failures = "; ".join(r["failures"]) if r["failures"] else "-"
        for skip in r.get("declared_skips", []):
            print(f"    DECLARED SKIP: {skip}")
        print(f"  {r['trial_name']} | belt_speed={r['belt_speed']} | "
              f"status={r['status']} | {verdict} | {failures}")
    if not results:
        print("  (trials table is EMPTY)")

    gate = mirror_gate_coverage(conn)
    # Finding #3: explicit alias definitions, exactly as in verifier main().
    d42_verified = gate["trial_025_good"]
    d43_verified = gate["trial_040_exists"]
    d45_verified = gate["pick_threshold_300"]
    all_pass = all(r["pass"] for r in results)
    gate_ok = (gate["trial_025_good"] and gate["trial_040_exists"]
               and gate["pick_threshold_300"])
    compatible = all_pass and gate_ok and d42_verified and d43_verified and d45_verified

    print(f"  all_pass (per-trial assertions, COMPLETED-only): {all_pass}")
    print(f"  gate.trial_025_good: {gate['trial_025_good']}")
    print(f"  gate.trial_040_exists: {gate['trial_040_exists']}")
    print(f"  gate.pick_event_total: {gate['pick_event_total']} "
          f"(>=300: {gate['pick_threshold_300']})")
    print(f"  gate_ok: {gate_ok}")
    print(f"  d42_verified (= trial_025_good): {d42_verified}")
    print(f"  d43_verified (= trial_040_exists): {d43_verified}")
    print(f"  d45_verified (= pick_threshold_300): {d45_verified}")
    print(f"  VERIFIER-COMPATIBLE (predicts exit 0): {compatible}")
    if cross_db_risk:
        print("  NOTE: prediction assumes the verifier's DEFAULT_DB metrics bug")
        print("        is patched or the default DB is used; otherwise unreliable.")
    if not compatible:
        print("  HINT: leftover legacy trials fail the verifier even if the new")
        print("        passes are perfect. Use --cleanup / --replace or resolve")
        print("        the rows listed as FAIL above.")
    return compatible


def self_audit(conn: sqlite3.Connection, trial_id: str, m: dict) -> None:
    """Immediate per-pass mirror + runner-internal integrity checks."""
    t = conn.execute("SELECT * FROM trials WHERE trial_id = ?", (trial_id,)).fetchone()
    if t is None:
        raise SystemExit("FATAL self-audit: trials row missing")
    r = mirror_verify_trial(conn, t)
    problems = list(r["failures"])
    for skip in r.get("declared_skips", []):
        print(f"  DECLARED SKIP: {skip}")
    ev_count = conn.execute(
        "SELECT COUNT(*) FROM trial_events WHERE trial_id = ?", (trial_id,)).fetchone()[0]
    if ev_count != m["spawned"]:
        problems.append(f"event count {ev_count} != spawned {m['spawned']}")
    cfg = json.loads(t["config_json"])
    stored_hash = cfg.pop("config_hash", None)
    recomputed = hashlib.sha256(
        json.dumps(cfg, sort_keys=True).encode("utf-8")).hexdigest()
    if stored_hash != recomputed or t["config_hash"] != recomputed:
        problems.append("config_hash mismatch (json/column/recomputed)")
    if cfg.get("belt_speed") != t["conveyor_speed_mps"]:
        problems.append("config belt_speed != conveyor_speed_mps column")
    if not (t["git_commit"] or "").strip():
        problems.append("git_commit empty")
    if not t["completed_at"]:
        problems.append("completed_at NULL")
    if int(t["completed_cycles"]) < m["items"]:
        problems.append("completed_cycles < items")
    if problems:
        raise SystemExit("FATAL self-audit: " + "; ".join(problems))
    print(f"  SELF-AUDIT PASS: {trial_id[:8]}... mirrors verifier assertions.")


# ---------------------------------------------------------------------------
# Honest layered verdict: roadmap vs review-strict
# ---------------------------------------------------------------------------
def gate_verdict(m: dict) -> tuple[bool, bool, list[str]]:
    """Return (roadmap_ok, review_strict_ok, issues). Layers are labeled."""
    roadmap = [
        ("cycles >= items", m["spawned"] >= m["items"], f"{m['spawned']}/{m['items']}"),
        ("success_rate > 0.85 (strict)", m["success_rate"] > GATE_SUCCESS_RATE,
         f"{m['success_rate']:.4f}"),
        ("mean item E2E <= 50 ms", m["mean_lat"] <= GATE_MEAN_LATENCY_MS,
         f"{m['mean_lat']:.2f} ms"),
    ]
    review = [
        ("p95 item <= 50 ms", m["p95"] <= GATE_P95_LATENCY_MS, f"{m['p95']:.2f} ms"),
    ]
    fs = m["frame_stats"]
    if fs:
        roadmap.append(("mean frame pipeline <= 50 ms",
                        fs["mean_ms"] <= GATE_MEAN_LATENCY_MS, f"{fs['mean_ms']:.2f} ms"))
        review.append(("p95 frame <= 50 ms",
                       fs["p95_ms"] <= GATE_P95_LATENCY_MS, f"{fs['p95_ms']:.2f} ms"))
    issues = [f"[roadmap] {n}: {d}" for n, ok, d in roadmap if not ok]
    issues += [f"[review-strict] {n}: {d}" for n, ok, d in review if not ok]
    if issues:
        issues.append("NOTE: latency failures are REAL (OBB transform scheduling / "
                      "processing queue). Never raise thresholds; the verifier must "
                      "enforce mean<=50 and p95<=50 itself.")
    roadmap_ok = all(ok for _, ok, _ in roadmap)
    review_ok = all(ok for _, ok, _ in review)
    return roadmap_ok, review_ok, issues


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description="Gate 9 closed-loop runner (D42/D43).")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--items", type=int, default=DEFAULT_ITEMS)
    ap.add_argument("--seconds", type=float, default=0.0, help="0 = max(480, items*1.3)")
    ap.add_argument("--speeds", type=float, nargs="+", default=[0.25, 0.40])
    ap.add_argument("--cleanup", action="store_true")
    ap.add_argument("--cleanup-only", action="store_true")
    ap.add_argument("--replace", action="store_true")
    ap.add_argument("--audit-db", action="store_true",
                    help="run the whole-table verifier mirror (read-only), then exit")
    args = ap.parse_args()
    seconds = args.seconds if args.seconds > 0 else max(MIN_SECONDS, args.items * SECONDS_PER_ITEM)

    conn = connect(args.db)
    try:
        if args.cleanup or args.cleanup_only:
            cleanup_legacy(conn)
        if args.cleanup_only:
            return
        if args.audit_db:
            compatible = verifier_mirror(conn, args.db)
            sys.exit(0 if compatible else 1)
        if args.replace:
            replace_prior_gate9(conn, args.speeds)
        warn_cross_db_metrics_bug(args.db)
        if not WEIGHTS.exists():
            raise SystemExit(f"FATAL: weights not found: {WEIGHTS}")
        commit_hash = get_git_commit_hash()
        urdf_version = get_urdf_version()
        print(f"Git commit: {commit_hash} | URDF: {urdf_version} | Weights: {WEIGHTS.name}")
        results = []
        for speed in args.speeds:
            m = run_pass(speed, args.items, seconds, commit_hash, urdf_version)
            m["trial_id"] = write_pass(conn, m)
            self_audit(conn, m["trial_id"], m)
            results.append(m)
        # Whole-table mirror: the verifier iterates ALL trials, so legacy rows
        # matter even when the new passes are perfect.
        verifier_compatible = verifier_mirror(conn, args.db)
    finally:
        conn.close()

    print("\n" + "=" * 60)
    print("GATE 9 SUMMARY (three layers, honest)")
    print("=" * 60)
    roadmap_all, review_all = True, True
    for m in results:
        roadmap_ok, review_ok, issues = gate_verdict(m)
        roadmap_all = roadmap_all and roadmap_ok
        review_all = review_all and review_ok
        print(f"  {m['gate']} (vb={m['speed']} m/s) trial={m['trial_id'][:8]}...: "
              f"roadmap={'PASS' if roadmap_ok else 'FAIL'} "
              f"review-strict={'PASS' if review_ok else 'FAIL'}")
        print(f"    cycles={m['spawned']}/{m['items']} picked={m['picked']} "
              f"rate={m['success_rate']:.3f} mean={m['mean_lat']:.2f}ms "
              f"p95={m['p95']:.2f}ms OEE={m['oee']:.3f}")
        for i in issues:
            print(f"    FAIL: {i}")
    print(f"  Layer 1 verifier-compatible (predicts verifier exit 0): {verifier_compatible}")
    print(f"  Layer 2 roadmap Gate 9 criteria: {'PASS' if roadmap_all else 'FAIL'}")
    print(f"  Layer 3 review-strict p95 tail:  {'PASS' if review_all else 'FAIL'}")
    print("  false_picks/oee_metrics/batch_evaluations: untouched (verifier ignores them).")
    print("=" * 60)
    sys.exit(0 if (verifier_compatible and roadmap_all and review_all) else 1)


if __name__ == "__main__":
    main()