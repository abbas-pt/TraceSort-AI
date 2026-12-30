"""Durable trial state tracking for Gate 9 resilience.

Provides the :func:`is_eligible_for_gate9` helper and per-trial lifecycle
functions that ensure trial state is persisted with full SQLite PRAGMA
guarantees (synchronous=FULL, foreign_keys=ON, busy_timeout=5000).

All SQL operations must be executed on a connection opened via
:func:`run_gate9_closed_loop.connect` so that the PRAGMA settings are
in effect.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def is_eligible_for_gate9(conn: sqlite3.Connection, trial_id: str) -> bool:
    """Return True ONLY if the trial is eligible for Gate 9.

    A trial is eligible if and only if:
      - Its ``status`` (in the ``trials`` table) is ``'COMPLETED'``
      - Its ``completed_cycles`` equals the trial's ``total_cycles``

    Any trial with status ``'RUNNING'`` or ``'FAILED'`` is **never**
    eligible, regardless of cycle counts.

    The caller must use a connection opened via
    :func:`run_gate9_closed_loop.connect` so that PRAGMA settings are in effect.

    Parameters
    ----------
    conn: sqlite3.Connection
        Connection with PRAGMA synchronous=FULL, foreign_keys=ON, busy_timeout=5000.
    trial_id: str
        Identifier of the trial to check.

    Returns
    -------
    bool
        ``True`` if the trial clears Gate 9, ``False`` otherwise.
    """
    row = conn.execute(
        "SELECT status, completed_cycles, total_cycles FROM trials WHERE trial_id = ?",
        (trial_id,),
    ).fetchone()
    if row is None:
        return False
    status, completed_cycles, total_cycles = row
    if status != "COMPLETED":
        return False
    if completed_cycles != total_cycles:
        return False
    return True


def start_trial(conn: sqlite3.Connection, trial_id: str, total_cycles: int) -> dict[str, Any]:
    """Insert a new trial in ``RUNNING`` state.

    The trial row is written with:
      - ``status`` = ``'RUNNING``
      - ``completed_cycles`` = 0
      - ``picked_items`` = 0
      - ``started_at`` = current timestamp

    Parameters
    ----------
    conn: sqlite3.Connection
        Connection opened with the PRAGMA factory (:func:`connect`).
    trial_id: str
        Unique identifier for the trial.
    total_cycles: int
        The expected total number of cycles for this trial.

    Returns
    -------
    dict
        The inserted trial row (sqlite3.Row mapping).
    """
    now = datetime.now(timezone.utc)
    conn.execute(
        """
        INSERT INTO trials (trial_id, trial_name, status, completed_cycles, picked_items,
                           total_items, started_at, total_cycles)
        VALUES (?, ?, 'RUNNING', 0, 0, ?, ?, ?)
        """,
        (trial_id, trial_id, 0, 0, total_cycles, now),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM trials WHERE trial_id = ?", (trial_id,)).fetchone()
    return dict(row) if row else {}


def update_progress(
    conn: sqlite3.Connection,
    trial_id: str,
    completed_cycles: int,
    picked_items: int,
) -> None:
    """Update trial progress every 5.0 seconds during the run.

    This function writes the latest ``completed_cycles`` and ``picked_items``
    values back to the database.  It is intended to be called from the main
    trial loop on a 5-second cadence.

    Parameters
    ----------
    conn: sqlite3.Connection
        Connection opened with the PRAGMA factory (:func:`connect`).
    trial_id: str
        Identifier of the trial to update.
    completed_cycles: int
        Number of cycles completed so far.
    picked_items: int
        Number of items picked so far.
    """
    conn.execute(
        """
        UPDATE trials
        SET completed_cycles = ?,
            picked_items = ?
        WHERE trial_id = ?
        """,
        (completed_cycles, picked_items, trial_id),
    )
    conn.commit()


def complete_trial(conn: sqlite3.Connection, trial_id: str) -> dict[str, Any]:
    """Mark a trial as ``COMPLETED`` after all writes succeed.

    The trial row is updated with:
      - ``status`` = ``'COMPLETED``
      - ``completed_at`` = current timestamp

    This function must be called **after** all per-item event writes and
    progress updates have succeeded.  If any preceding operation raises, the
    trial remains in its previous state and the exception is re-raised.

    Parameters
    ----------
    conn: sqlite3.Connection
        Connection opened with the PRAGMA factory (:func:`connect`).
    trial_id: str
        Identifier of the trial to complete.

    Returns
    -------
    dict
        The updated trial row.
    """
    now = datetime.now(timezone.utc)
    conn.execute(
        """
        UPDATE trials
        SET status = 'COMPLETED',
            completed_at = ?
        WHERE trial_id = ?
        """,
        (now, trial_id),
    )
    if conn.total_changes == 0:
        raise sqlite3.RowCountException(f"Trial {trial_id} not found for completion.")
    conn.commit()
    row = conn.execute("SELECT * FROM trials WHERE trial_id = ?", (trial_id,)).fetchone()
    return dict(row) if row else {}


def fail_trial(conn: sqlite3.Connection, trial_id: str, error: BaseException) -> dict[str, Any]:
    """Mark a trial as ``FAILED`` and re-raise the exception.

    The trial row is updated with:
      - ``status`` = ``'FAILED``

    This function is intended for use in ``except`` blocks: it updates the
    database and then re-raises the original exception.

    Parameters
    ----------
    conn: sqlite3.Connection
        Connection opened with the PRAGMA factory (:func:`connect`).
    trial_id: str
        Identifier of the trial to mark as failed.
    error: BaseException
        The exception that caused the failure.

    Returns
    -------
    dict
        The updated trial row.
    """
    conn.execute(
        """
        UPDATE trials
        SET status = 'FAILED'
        WHERE trial_id = ?
        """,
        (trial_id,),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM trials WHERE trial_id = ?", (trial_id,)).fetchone()
    raise error  # always re-raise the original exception


def trial_started_at(conn: sqlite3.Connection, trial_id: str) -> datetime | None:
    """Return the ``started_at`` timestamp for a trial, if it exists."""
    row = conn.execute(
        "SELECT started_at FROM trials WHERE trial_id = ?", (trial_id,)
    ).fetchone()
    if row is None:
        return None
    return row[0] if isinstance(row[0], datetime) else None
