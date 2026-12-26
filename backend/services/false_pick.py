"""D44 False-Pick Suppression (Reza).

Rules and helpers for detecting and suppressing false-pick events.
"""

from __future__ import annotations

RULES = {"min_confidence": 0.55, "min_area_px": 400}


def is_false_pick(item: dict) -> bool:
    """Return True if an item should be classified as a false pick.

    Args:
        item: Dict with ``confidence`` and ``area_px`` keys (and optional
        ``rejection_reason``).

    Returns:
        True if the item is a false pick.
    """
    confidence = item.get("confidence", 1.0)
    area = item.get("area_px", 0)
    if confidence < RULES["min_confidence"]:
        return True
    if area < RULES["min_area_px"]:
        return True
    return False


def suppress(items: list[dict]) -> list[dict]:
    """Return items that are NOT false picks.

    Args:
        items: List of item dicts.

    Returns:
        List of kept (non-false-pick) item dicts.
    """
    return [item for item in items if not is_false_pick(item)]


def stats(items: list[dict]) -> dict:
    """Return suppression statistics for a list of items.

    Args:
        items: List of item dicts.

    Returns:
        Dict with ``suppressed``, ``kept`` and ``reasons`` keys.
    """
    suppressed = 0
    kept = 0
    reasons: dict[str, int] = {}
    for item in items:
        if is_false_pick(item):
            suppressed += 1
            conf = item.get("confidence", 1.0)
            area = item.get("area_px", 0)
            if conf < RULES["min_confidence"]:
                reasons["low_confidence"] = reasons.get("low_confidence", 0) + 1
            if area < RULES["min_area_px"]:
                reasons["small_area"] = reasons.get("small_area", 0) + 1
        else:
            kept += 1
    return {"suppressed": suppressed, "kept": kept, "reasons": reasons}
