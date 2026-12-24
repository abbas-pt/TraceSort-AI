"""Shared five-stream enumeration for the v3.4 operational taxonomy."""

from __future__ import annotations

from enum import IntEnum


class OperationalStream(IntEnum):
    """Numeric stream IDs shared with the sorting workcell."""

    RESIDUE = 0
    RIGID_PLASTICS = 1
    SOFT_PLASTICS = 2
    CARDBOARD_PAPER = 3
    METALS = 4
