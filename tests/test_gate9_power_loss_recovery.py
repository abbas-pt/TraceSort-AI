"""Gate 9 power loss recovery tests.

Verifies SQLite PRAGMA configuration and trial state tracking
resilience after interrupted runs.
"""
import sqlite3
import sys
from pathlib import Path

# Add scripts to path so we can import the connect factory
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from run_gate9_closed_loop import connect

DB_PATH = Path(__file__).resolve().parent.parent / "backend" / "tracesort.db"


def test_praganda_synchronous_full():
    """PRAGMA synchronous must be FULL (value 2)."""
    conn = connect(DB_PATH)
    try:
        result = conn.execute("PRAGMA synchronous").fetchone()[0]
        assert result == 2, f"Expected synchronous=FULL (2), got {result}"
    finally:
        conn.close()


def test_praganda_foreign_keys():
    """PRAGMA foreign_keys must be enabled (value 1)."""
    conn = connect(DB_PATH)
    try:
        result = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        assert result == 1, f"Expected foreign_keys=ON (1), got {result}"
    finally:
        conn.close()


def test_running_trial_rejected():
    """A trial with status 'RUNNING' must not be eligible for Gate 9."""
    from backend.services.trial_state import is_eligible_for_gate9  # type: ignore

    conn = connect(DB_PATH)
    try:
        # Insert a trial in RUNNING state including required columns like label
        conn.execute(
            "INSERT INTO trials (trial_id, trial_name, label, config_json, status, completed_cycles, picked_items, "
            "total_items, started_at) VALUES (?, ?, 'default_label', '{}', 'RUNNING', 0, 0, 10, CURRENT_TIMESTAMP)",
            ("pl_test_running", "Test Running Trial"),
        )
        conn.execute(
            "INSERT INTO trial_metrics (trial_id, p95_latency_ms, p99_latency_ms, mean_latency_ms, oee) "
            "VALUES (?, 10.0, 20.0, 15.0, 95.0)",
            ("pl_test_running",),
        )
        conn.execute("COMMIT")

        eligible = is_eligible_for_gate9(conn, "pl_test_running")
        assert eligible is False, (
            "RUNNING trial should NOT be eligible for Gate 9"
        )
    finally:
        conn.execute("DELETE FROM trial_events WHERE trial_id = ?", ("pl_test_running",))
        conn.execute("DELETE FROM trial_metrics WHERE trial_id = ?", ("pl_test_running",))
        conn.execute("DELETE FROM trials WHERE trial_id = ?", ("pl_test_running",))
        conn.execute("COMMIT")
        conn.close()


def test_failed_trial_rejected():
    """A trial with status 'FAILED' must not be eligible for Gate 9."""
    from backend.services.trial_state import is_eligible_for_gate9  # type: ignore

    conn = connect(DB_PATH)
    try:
        conn.execute(
            "INSERT INTO trials (trial_id, trial_name, label, config_json, status, completed_cycles, picked_items, "
            "total_items, started_at) VALUES (?, ?, 'default_label', '{}', 'FAILED', 3, 5, 10, CURRENT_TIMESTAMP)",
            ("pl_test_failed", "Test Failed Trial"),
        )
        conn.execute(
            "INSERT INTO trial_metrics (trial_id, p95_latency_ms, p99_latency_ms, mean_latency_ms, oee) "
            "VALUES (?, 10.0, 20.0, 15.0, 95.0)",
            ("pl_test_failed",),
        )
        conn.execute("COMMIT")

        eligible = is_eligible_for_gate9(conn, "pl_test_failed")
        assert eligible is False, (
            "FAILED trial should NOT be eligible for Gate 9"
        )
    finally:
        conn.execute("DELETE FROM trial_events WHERE trial_id = ?", ("pl_test_failed",))
        conn.execute("DELETE FROM trial_metrics WHERE trial_id = ?", ("pl_test_failed",))
        conn.execute("DELETE FROM trials WHERE trial_id = ?", ("pl_test_failed",))
        conn.execute("COMMIT")
        conn.close()


def test_completed_trial_meets_cycle_requirements():
    """A completed trial is eligible ONLY IF completed_cycles == total_cycles."""
    from backend.services.trial_state import is_eligible_for_gate9  # type: ignore

    conn = connect(DB_PATH)
    try:
        total_cycles = 200

        conn.execute(
            "INSERT INTO trials (trial_id, trial_name, label, config_json, status, completed_cycles, picked_items, "
            "total_items, started_at) VALUES (?, ?, 'default_label', '{}', 'COMPLETED', ?, 10, ?, CURRENT_TIMESTAMP)",
            ("pl_test_completed", "Test Completed Trial", total_cycles, total_cycles),
        )
        conn.execute(
            "INSERT INTO trial_metrics (trial_id, p95_latency_ms, p99_latency_ms, mean_latency_ms, oee) "
            "VALUES (?, 10.0, 20.0, 15.0, 95.0)",
            ("pl_test_completed",),
        )
        conn.execute("COMMIT")

        eligible = is_eligible_for_gate9(conn, "pl_test_completed")
        assert eligible is True, (
            f"Completed trial with completed_cycles={total_cycles} "
            f"and total_items={total_cycles} SHOULD be eligible for Gate 9"
        )
    finally:
        conn.execute("DELETE FROM trial_events WHERE trial_id = ?", ("pl_test_completed",))
        conn.execute("DELETE FROM trial_metrics WHERE trial_id = ?", ("pl_test_completed",))
        conn.execute("DELETE FROM trials WHERE trial_id = ?", ("pl_test_completed",))
        conn.execute("COMMIT")
        conn.close()


def test_completed_trial_short_cycles_rejected():
    """A completed trial with completed_cycles < total_cycles must be rejected."""
    from backend.services.trial_state import is_eligible_for_gate9  # type: ignore

    conn = connect(DB_PATH)
    try:
        total_cycles = 300

        conn.execute(
            "INSERT INTO trials (trial_id, trial_name, label, config_json, status, completed_cycles, picked_items, "
            "total_items, started_at) VALUES (?, ?, 'default_label', '{}', 'COMPLETED', 50, 10, ?, CURRENT_TIMESTAMP)",
            ("pl_test_short_cycles", "Test Short Cycles", total_cycles),
        )
        conn.execute(
            "INSERT INTO trial_metrics (trial_id, p95_latency_ms, p99_latency_ms, mean_latency_ms, oee) "
            "VALUES (?, 10.0, 20.0, 15.0, 95.0)",
            ("pl_test_short_cycles",),
        )
        conn.execute("COMMIT")

        eligible = is_eligible_for_gate9(conn, "pl_test_short_cycles")
        assert eligible is False, (
            "Completed trial with completed_cycles < total_cycles "
            "should NOT be eligible for Gate 9"
        )
    finally:
        conn.execute("DELETE FROM trial_events WHERE trial_id = ?", ("pl_test_short_cycles",))
        conn.execute("DELETE FROM trial_metrics WHERE trial_id = ?", ("pl_test_short_cycles",))
        conn.execute("DELETE FROM trials WHERE trial_id = ?", ("pl_test_short_cycles",))
        conn.execute("COMMIT")
        conn.close()
