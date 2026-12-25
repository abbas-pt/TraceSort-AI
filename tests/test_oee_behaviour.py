"""Behavioural tests for compute_oee (backend/services/oee.py).

These tests exercise the real OEE computation with numeric assertions
(pytest.approx) rather than substring checks, closing the verification
gap left by the deliverable-existence audit harness.
"""

from __future__ import annotations

import inspect
import pathlib
import sys

import pytest

# Resolve repo root from __file__ and insert into sys.path so the module
# imports correctly no matter what the current working directory is.
_REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.services.oee import compute_oee  # noqa: E402

# Read the real signature so every call uses the actual parameter names
# and order rather than guessing.
_sig = inspect.signature(compute_oee)
_PARAM_NAMES = list(_sig.parameters)


def test_oee_signature():
    """compute_oee uses the expected parameter names and order."""
    assert _PARAM_NAMES == [
        "total_cycles",
        "good_cycles",
        "planned_time_s",
        "downtime_s",
        "design_rate",
    ], f"unexpected compute_oee signature: {_PARAM_NAMES}"


def _invoke(total_cycles, good_cycles, planned_time_s, downtime_s, design_rate):
    return compute_oee(
        total_cycles=total_cycles,
        good_cycles=good_cycles,
        planned_time_s=planned_time_s,
        downtime_s=downtime_s,
        design_rate=design_rate,
    )


def test_oee_nominal():
    """(a) Nominal: planned 3600, downtime 600, total 300, good 270, rate 0.1.

    availability = 3000/3600 = 5/6, performance = 300/(3000*0.1) = 1.0,
    quality = 270/300 = 0.9, oee = 5/6 * 1.0 * 0.9 = 0.75.
    """
    r = _invoke(
        total_cycles=300,
        good_cycles=270,
        planned_time_s=3600,
        downtime_s=600,
        design_rate=0.1,
    )
    # compute_oee rounds each component to 4 decimals, so availability is 0.8333.
    assert r["availability"] == pytest.approx(5 / 6, abs=1e-4)
    assert r["performance"] == pytest.approx(1.0)
    assert r["quality"] == pytest.approx(0.9)
    assert r["oee"] == pytest.approx(0.75)


def test_oee_full_downtime():
    """(b) Full downtime: downtime == planned -> availability 0.0, oee 0.0, no ZeroDivisionError."""
    r = _invoke(
        total_cycles=300,
        good_cycles=270,
        planned_time_s=3600,
        downtime_s=3600,
        design_rate=0.1,
    )
    assert r["availability"] == pytest.approx(0.0)
    assert r["oee"] == pytest.approx(0.0)


def test_oee_design_rate_is_required():
    """(c) design_rate has no default -> TypeError when omitted."""
    with pytest.raises(TypeError):
        compute_oee(300, 270, 3600, 600)


def test_oee_design_rate_rejected():
    """(d) design_rate = 0 or negative is rejected (ValueError)."""
    for bad in (0.0, -0.1, -1.0):
        with pytest.raises(ValueError):
            _invoke(
                total_cycles=300,
                good_cycles=270,
                planned_time_s=3600,
                downtime_s=600,
                design_rate=bad,
            )


def test_oee_zero_downtime():
    """(e) downtime = 0 -> availability 1.0."""
    r = _invoke(
        total_cycles=300,
        good_cycles=270,
        planned_time_s=3600,
        downtime_s=0,
        design_rate=0.1,
    )
    assert r["availability"] == pytest.approx(1.0)


def test_oee_performance_uses_runtime_not_planned():
    """(f) performance computed from run_time (planned - downtime), not planned_time_s.

    planned 3600, downtime 1800, design_rate 0.1, total 180, good 180.
    run_time = 1800, ideal_cycles = 180, performance = 180/180 = 1.0,
    oee = 0.5 * 1.0 * 1.0 = 0.5.

    A double-penalised implementation (using planned_time_s for performance)
    would give performance 0.5 and oee 0.25, so this case catches that regression.
    """
    r = _invoke(
        total_cycles=180,
        good_cycles=180,
        planned_time_s=3600,
        downtime_s=1800,
        design_rate=0.1,
    )
    assert r["availability"] == pytest.approx(0.5)
    assert r["performance"] == pytest.approx(1.0)
    assert r["quality"] == pytest.approx(1.0)
    assert r["oee"] == pytest.approx(0.5)


def test_oee_good_count_greater_than_total_count():
    """(g) good_count > total_count is a defined, non-silent outcome (ValueError)."""
    with pytest.raises(ValueError):
        _invoke(
            total_cycles=100,
            good_cycles=150,
            planned_time_s=3600,
            downtime_s=600,
            design_rate=0.1,
        )


def test_oee_total_count_zero():
    """(g) total_count == 0 is a defined, non-silent outcome (quality 0.0, no crash)."""
    r = _invoke(
        total_cycles=0,
        good_cycles=0,
        planned_time_s=3600,
        downtime_s=0,
        design_rate=0.1,
    )
    assert r["quality"] == pytest.approx(0.0)
    assert r["performance"] == pytest.approx(0.0)
