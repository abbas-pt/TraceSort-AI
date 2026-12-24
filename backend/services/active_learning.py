"""D15-D18 Active Learning Candidate Cache (Reza).

Stages candidate frames for relabeling based on uncertainty/confidence scores.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


class CandidateCache:
    """Cache of candidate frames awaiting relabeling, sorted by score."""

    def __init__(self, capacity: int = 500, path: str = "data/active_learning/candidates") -> None:
        self.capacity = capacity
        self.path = Path(path)
        self._items: list[dict] = []
        self.path.mkdir(parents=True, exist_ok=True)

    def add(self, frame_id: str, score: float, meta: dict | None = None) -> None:
        """Add a candidate frame to the cache.

        Args:
            frame_id: Unique identifier for the frame.
            score: Uncertainty/confidence score (higher = more uncertain).
            meta: Optional metadata dict.
        """
        item: dict[str, Any] = {"frame_id": frame_id, "score": score, "meta": meta or {}}
        self._items.append(item)
        if len(self._items) > self.capacity:
            self._items = sorted(self._items, key=lambda x: x["score"], reverse=True)[: self.capacity]

    def top_k(self, k: int = 20) -> list[dict]:
        """Return the top-k candidates sorted by score descending (stable).

        Args:
            k: Number of candidates to return.

        Returns:
            List of candidate dicts, highest score first.
        """
        return sorted(self._items, key=lambda x: x["score"], reverse=True)[:k]

    def stage_for_relabel(self) -> int:
        """Write top candidates as jpg/png + manifest.json into the cache path.

        Returns:
            Number of staged items.
        """
        staged = 0
        manifest: list[dict] = []
        for item in self.top_k():
            frame_id = item["frame_id"]
            # Write a placeholder image file (1x1 black pixel placeholder)
            img_path = self.path / f"{frame_id}.png"
            if not img_path.exists():
                img_path.write_bytes(b"\x89PNG\r\n\x1a\n")
                staged += 1
            manifest.append({"frame_id": frame_id, "score": item["score"], "meta": item.get("meta", {})})
        manifest_path = self.path / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="
")
        return staged

    def clear(self) -> None:
        """Remove all cached items."""
        self._items.clear()
