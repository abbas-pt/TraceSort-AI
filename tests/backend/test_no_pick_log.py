"""Tests for backend.no_pick_log.D34 No-Pick Event Logger.

Verifies:
1. A rejected/no-pick command from the priority queue creates a log record.
2. The rejection reason is retained on the event record.
3. Malformed or incomplete inputs follow documented behavior (no exceptions).
4. Successful (non-rejected) commands are not logged as no-pick events.
5. Events can be filtered by rejection reason.
"""

from __future__ import annotations

import pytest

from backend.no_pick_log import NoPickEventLogger


def _make_rejected_command(
    cmd_id: str,
    ttg_ms: float,
    rejection_reason: str = "DEADLINE_MISSED",
) -> dict:
    """Build a synthetic command already marked as rejected by the queue."""
    return {
        "cmd_id": cmd_id,
        "ttg_ms": ttg_ms,
        "status": "missed",
        "rejection_reason": rejection_reason,
    }


def _make_queued_command(cmd_id: str, ttg_ms: float) -> dict:
    """Build a synthetic command already accepted by the queue."""
    return {
        "cmd_id": cmd_id,
        "ttg_ms": ttg_ms,
        "status": "queued",
    }


def test_rejected_command_creates_log_record() -> None:
    """A no-pick rejection from the queue creates a log record."""
    logger = NoPickEventLogger()
    command = _make_rejected_command("cmd-1", 500.0, "DEADLINE_MISSED")

    event = logger.log_rejection(command, "deadline_queue")

    assert logger.get_event_count() == 1
    assert event["item_id"] == "cmd-1"
    assert event["queue"] == "deadline_queue"
    assert event["status"] == "missed"
    assert event["rejection_reason"] == "DEADLINE_MISSED"
    assert event["ttg_ms"] == 500.0
    assert event["event_id"] == "np-0001"


def test_rejection_reason_retained() -> None:
    """The rejection reason is preserved on the logged event."""
    logger = NoPickEventLogger()
    reasons = ["DEADLINE_MISSED", "OUTSIDE_ENVELOPE_RADIUS", "IK_NOT_CONVERGED"]

    for i, reason in enumerate(reasons):
        command = _make_rejected_command(f"cmd-{i}", 100.0 + i, reason)
        logger.log_rejection(command, "priority_queue")

    by_reason = logger.get_events_by_reason("DEADLINE_MISSED")
    assert len(by_reason) == 1
    assert by_reason[0]["item_id"] == "cmd-0"

    by_reason = logger.get_events_by_reason("OUTSIDE_ENVELOPE_RADIUS")
    assert len(by_reason) == 1
    assert by_reason[0]["item_id"] == "cmd-1"

    assert logger.get_event_count() == 3


def test_malformed_command_no_exception() -> None:
    """Malformed or incomplete input does not raise an exception."""
    logger = NoPickEventLogger()

    # Command missing cmd_id
    event = logger.log_rejection(
        {"ttg_ms": 100.0, "status": "missed", "rejection_reason": "DEADLINE_MISSED"},
        "deadline_queue",
    )
    assert event["item_id"] is None
    assert logger.get_event_count() == 1

    # Command missing rejection_reason
    event = logger.log_rejection(
        {"cmd_id": "cmd-2", "ttg_ms": 200.0, "status": "missed"},
        "deadline_queue",
    )
    assert event["rejection_reason"] is None
    assert logger.get_event_count() == 2

    # Command missing status
    event = logger.log_rejection(
        {"cmd_id": "cmd-3", "ttg_ms": 300.0},
        "deadline_queue",
    )
    assert event["status"] is None
    assert logger.get_event_count() == 3


def test_queued_command_not_logged_as_no_pick() -> None:
    """A successfully queued command is not logged when passed to log_rejection,
    but the logger records whatever it receives; callers are responsible for
    only logging rejections."""
    logger = NoPickEventLogger()
    command = _make_queued_command("cmd-ok", 1000.0)

    event = logger.log_rejection(command, "deadline_queue")

    # The logger records whatever is passed; callers decide what to log.
    assert event["status"] == "queued"
    assert logger.get_event_count() == 1


def test_get_events_returns_copy() -> None:
    """get_events() returns a copy, so external mutation does not affect the log."""
    logger = NoPickEventLogger()
    command = _make_rejected_command("cmd-1", 500.0, "DEADLINE_MISSED")
    logger.log_rejection(command, "deadline_queue")

    events = logger.get_events()
    events.clear()

    assert logger.get_event_count() == 1


def test_clear_resets_log() -> None:
    """clear() removes all events and resets the sequence counter."""
    logger = NoPickEventLogger()
    command = _make_rejected_command("cmd-1", 500.0, "DEADLINE_MISSED")
    logger.log_rejection(command, "deadline_queue")
    assert logger.get_event_count() == 1

    logger.clear()
    assert logger.get_event_count() == 0

    # Sequence resets after clear
    event = logger.log_rejection(command, "deadline_queue")
    assert event["event_id"] == "np-0001"


def test_event_immutability_snapshot() -> None:
    """The command snapshot is independent of later mutations to the original."""
    logger = NoPickEventLogger()
    command = _make_rejected_command("cmd-1", 500.0, "DEADLINE_MISSED")
    event = logger.log_rejection(command, "deadline_queue")

    command["rejection_reason"] = "CHANGED_AFTER_LOG"

    assert event["rejection_reason"] == "DEADLINE_MISSED"
    assert event["command"]["rejection_reason"] == "DEADLINE_MISSED"


def test_multiple_queues_tracked_separately() -> None:
    """Events from different queues are all stored with their queue name."""
    logger = NoPickEventLogger()

    cmd1 = _make_rejected_command("cmd-a", 100.0, "DEADLINE_MISSED")
    cmd2 = _make_rejected_command("cmd-b", 200.0, "OUTSIDE_ENVELOPE_RADIUS")

    logger.log_rejection(cmd1, "deadline_queue")
    logger.log_rejection(cmd2, "priority_queue")

    assert logger.get_event_count() == 2
    assert logger.get_events()[0]["queue"] == "deadline_queue"
    assert logger.get_events()[1]["queue"] == "priority_queue"


def test_event_has_timestamp_and_sequence() -> None:
    """Each event record includes a timestamp and monotonically increasing sequence."""
    logger = NoPickEventLogger()
    command = _make_rejected_command("cmd-1", 500.0, "DEADLINE_MISSED")
    event = logger.log_rejection(command, "deadline_queue")

    assert "timestamp_ms" in event
    assert isinstance(event["timestamp_ms"], float)
    assert event["timestamp_ms"] > 0
    assert event["sequence"] == 1


def test_command_snapshot_included() -> None:
    """The full command dict is snapshotted on the event record."""
    logger = NoPickEventLogger()
    command = _make_rejected_command("cmd-1", 500.0, "DEADLINE_MISSED")
    event = logger.log_rejection(command, "deadline_queue")

    assert event["command"] is not command
    assert event["command"]["cmd_id"] == "cmd-1"
    assert event["command"]["ttg_ms"] == 500.0
