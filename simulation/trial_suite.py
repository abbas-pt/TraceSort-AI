"""
D41 Trial Suite Generator (Week 9 - 300-Cycle Validation Trials)
Generates the deterministic 100-item test suite across operational streams
for Reza's D41 Trial Logger and downstream validation trials (D42-D45).
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Sequence

from simulation.waste_items import WASTE_ITEM_SPECS, STREAM_IDS, STREAM_NAMES, items_by_stream

D41_SUITE_SCHEMA_VERSION: str = "3.1"
DEFAULT_TRIAL_SUITE_PATH: Path = Path("runs/trial_suite/d41_trial_suite_manifest.json")
DEFAULT_REPORT_PATH: Path = Path("simulation/reports/d41_trial_suite_report.md")
TOTAL_TRIAL_ITEMS: int = 100
ITEMS_PER_STREAM: int = 20


@dataclass(frozen=True)
class TrialItemRecord:
    trial_item_id: str
    sequence_index: int
    seed: int
    stream_id: int
    stream_name: str
    item_id: str
    name: str
    display_name: str
    condition: str
    shape: str
    dimensions_m: list[float]
    mass_kg: float
    target_bin: int
    planned_speed_ms: float
    scenario_tag: str
    suction_compatible: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "trial_item_id": self.trial_item_id,
            "sequence_index": self.sequence_index,
            "seed": self.seed,
            "stream_id": self.stream_id,
            "stream_name": self.stream_name,
            "item_id": self.item_id,
            "name": self.name,
            "display_name": self.display_name,
            "condition": self.condition,
            "shape": self.shape,
            "dimensions_m": self.dimensions_m,
            "mass_kg": self.mass_kg,
            "target_bin": self.target_bin,
            "planned_speed_ms": self.planned_speed_ms,
            "scenario_tag": self.scenario_tag,
            "suction_compatible": self.suction_compatible,
        }


def generate_trial_suite(seed: int = 42, total_items: int = TOTAL_TRIAL_ITEMS) -> dict[str, Any]:
    if total_items != 100:
        raise ValueError(f"Total trial items must be 100, got {total_items}")

    rng = random.Random(seed)
    raw_items: list[TrialItemRecord] = []
    items_per_stream = total_items // len(STREAM_IDS)

    for stream_id in STREAM_IDS:
        catalog_items = items_by_stream(stream_id)
        if not catalog_items:
            raise ValueError(f"No catalog items found for stream_id {stream_id}")
        
        sampled_specs = [rng.choice(catalog_items) for _ in range(items_per_stream)]
        
        for spec in sampled_specs:
            target_bin = int(stream_id)
            # [DEPRECATED METADATA]: Per-item scenario and planned_speed overrides are deprecated.
            # Operational scenarios (nominal, high_speed, clutter) and belt speeds (0.25 / 0.40 m/s)
            # are governed globally by the run configuration, not individual items.
            scenario_tag = rng.choice(["nominal", "high_speed", "clutter"])
            planned_speed = 0.40 if scenario_tag == "high_speed" else 0.25

            raw_items.append(
                TrialItemRecord(
                    trial_item_id="",
                    sequence_index=0,
                    seed=seed,
                    stream_id=int(stream_id),
                    stream_name=STREAM_NAMES[stream_id],
                    item_id=spec.item_id,
                    name=spec.name,
                    display_name=spec.display_name,
                    condition=spec.condition,
                    shape=spec.shape,
                    dimensions_m=list(spec.dimensions_m),
                    mass_kg=float(spec.mass_kg),
                    target_bin=target_bin,
                    planned_speed_ms=planned_speed,
                    scenario_tag=scenario_tag,
                    suction_compatible=bool(spec.suction_compatible),
                )
            )

    rng.shuffle(raw_items)

    final_items: list[dict[str, Any]] = []
    stream_counts = {str(sid): 0 for sid in STREAM_IDS}

    for idx, item in enumerate(raw_items):
        trial_id = f"T{idx+1:03d}"
        stream_counts[str(item.stream_id)] += 1
        item_seed = seed + idx + 1  # Deterministic derived seed per item
        
        updated_record = TrialItemRecord(
            trial_item_id=trial_id,
            sequence_index=idx,
            seed=item_seed,
            stream_id=item.stream_id,
            stream_name=item.stream_name,
            item_id=item.item_id,
            name=item.name,
            display_name=item.display_name,
            condition=item.condition,
            shape=item.shape,
            dimensions_m=item.dimensions_m,
            mass_kg=item.mass_kg,
            target_bin=item.target_bin,
            planned_speed_ms=item.planned_speed_ms,
            scenario_tag=item.scenario_tag,
            suction_compatible=item.suction_compatible,
        )
        final_items.append(updated_record.to_dict())

    manifest_bytes = json.dumps(final_items, separators=(",", ":"), sort_keys=False).encode("utf-8")
    manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()

    manifest = {
        "schema_version": D41_SUITE_SCHEMA_VERSION,
        "suite_id": f"d41_trial_suite_seed_{seed}",
        "seed": seed,
        "total_items": len(final_items),
        "stream_counts": stream_counts,
        "items": final_items,
        "manifest_sha256": manifest_sha256,
    }
    return manifest


def write_trial_manifest_json(manifest: dict[str, Any], path: Path | str = DEFAULT_TRIAL_SUITE_PATH) -> Path:
    target = Path(path)
    if not target.is_absolute():
        target = Path(__file__).resolve().parent.parent / target
    target.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(manifest, indent=2, sort_keys=False)
    target.write_bytes(content.encode("utf-8"))
    return target
