"""
Unit tests for D41 Trial Suite Generator (Week 9).
Verifies total count == 100, stream balance, determinism, SHA-256 integrity, and JSON serialization.
"""

from pathlib import Path
import json
import pytest

from simulation.trial_suite import (
    generate_trial_suite,
    write_trial_manifest_json,
    TOTAL_TRIAL_ITEMS,
    ITEMS_PER_STREAM,
)
from simulation.waste_items import STREAM_IDS


def test_d41_total_count_and_balance() -> None:
    manifest = generate_trial_suite(seed=42)
    assert manifest["total_items"] == TOTAL_TRIAL_ITEMS
    assert len(manifest["items"]) == TOTAL_TRIAL_ITEMS

    stream_counts = manifest["stream_counts"]
    for sid in STREAM_IDS:
        count = stream_counts.get(str(sid), 0)
        assert count == ITEMS_PER_STREAM
    counts_list = list(stream_counts.values())
    assert max(counts_list) - min(counts_list) <= 1


def test_d41_determinism() -> None:
    manifest_a = generate_trial_suite(seed=123)
    manifest_b = generate_trial_suite(seed=123)
    manifest_c = generate_trial_suite(seed=456)

    assert manifest_a["manifest_sha256"] == manifest_b["manifest_sha256"]
    assert manifest_a["manifest_sha256"] != manifest_c["manifest_sha256"]
    assert manifest_a["items"] == manifest_b["items"]
    assert manifest_a["items"] != manifest_c["items"]


def test_d41_item_metadata_and_uniqueness() -> None:
    manifest = generate_trial_suite(seed=42)
    items = manifest["items"]

    trial_ids = set()
    for idx, item in enumerate(items):
        assert item["sequence_index"] == idx
        assert item["trial_item_id"] == f"T{idx+1:03d}"
        trial_ids.add(item["trial_item_id"])
        assert item["stream_id"] in STREAM_IDS
        assert isinstance(item["item_id"], str)
        assert item["item_id"].startswith("W")
        assert isinstance(item["dimensions_m"], list)
        assert len(item["dimensions_m"]) == 3
        assert item["mass_kg"] > 0.0

    assert len(trial_ids) == TOTAL_TRIAL_ITEMS


def test_d41_manifest_writer_and_json(tmp_path: Path) -> None:
    manifest = generate_trial_suite(seed=42)
    out_path = tmp_path / "d41_trial_suite_manifest.json"
    written = write_trial_manifest_json(manifest, out_path)

    assert written.is_file()
    loaded = json.loads(written.read_text(encoding="utf-8"))
    assert loaded["total_items"] == TOTAL_TRIAL_ITEMS
    assert loaded["manifest_sha256"] == manifest["manifest_sha256"]
