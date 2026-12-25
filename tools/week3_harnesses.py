"""Week 3 Reza-side harnesses (D11-D15, K.4) - Engineering Roadmap v3.4.

Every public function returns a JSON-serialisable dict with ``task``, ``status``,
``reason``, ``owner`` and ``evidence``. Missing Abbas-owned inputs return
``BLOCKED`` or ``NO_DATA``; synthetic inputs return ``FIXTURE_BASED``.

This module never fabricates leakage certificates, inference latency, confusion
matrices, or active-learning candidate accumulation. SHA-256 alone is NOT
sufficient for the D11 zero-leakage certificate; perceptual hashing is optional
and dependency-guarded.

Safety contract honoured here:
  * Read-only on every Abbas-owned artifact (integration dir + external handoff).
  * The only write path is an explicitly supplied active-learning output dir.
  * No network access, no package installation, no git operations, no pushes.
  * Cross-owner failures are reported honestly (owner=Abbas) and do not masquerade
    as Reza-side logic failures.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ABBAS_HANDOFF_DIR = Path(r"D:\Machine learning\TraceSort\handoff_to_reza")
INTEGRATION_DIR = PROJECT_ROOT / "data" / "abbas_handoff"
HARNESS_VERSION = "3.4.1"

OK = "PASS"
BAD = "FAIL"
MISSING = "BLOCKED"
EMPTY = "NO_DATA"
SAMPLE = "FIXTURE_BASED"
REVIEW = "REVIEW"
REZA = "Reza"
ABBAS = "Abbas"

_SPLIT_NAMES = ("train", "val", "test")
_EXPECTED_CLASS_COUNT = 18
_INTERIM_MAP_THRESHOLD = 80.0
_FINAL_MAP_THRESHOLD = 82.0

MEASUREMENT_BOUNDARY = (
    "Single forward pass of the provided callable or artifact. Excludes image "
    "pre/post-processing, IPC transport, and end-to-end pipeline latency (D25)."
)

# Unverified candidate alias map - NEVER used for PASS, only for diagnostics.
# An authoritative source (class_stream_alias.json) is required.
UNVERIFIED_ALIAS_CANDIDATE: dict[str, str] = {
    "Aluminium foil": "residue_debris",
    "Broken glass": "residue_debris",
    "Can": "rigid_plastics",
    "Carton": "cardboard_paper",
    "Cup": "rigid_plastics",
    "Glass bottle": "rigid_plastics",
    "Metal bottle cap": "metals",
    "Other": "residue_debris",
    "Paper": "cardboard_paper",
    "Plastic bottle": "rigid_plastics",
    "Plastic bottle cap": "rigid_plastics",
    "Plastic container": "rigid_plastics",
    "Plastic film": "soft_plastics",
    "Plastic lid": "rigid_plastics",
    "Pop tab": "residue_debris",
    "Straw": "soft_plastics",
    "Styrofoam piece": "residue_debris",
    "Wrapper": "residue_debris",
}

STREAM_TO_REZA: dict[str, str] = {
    "residue_debris": "RESIDUE",
    "rigid_plastics": "RIGID_PLASTICS",
    "soft_plastics": "SOFT_PLASTICS",
    "cardboard_paper": "CARDBOARD_PAPER",
    "metals": "METALS",
}

_CANONICAL_STREAMS: dict[int, tuple[str, str]] = {
    0: ("RESIDUE", "residue_debris"),
    1: ("RIGID_PLASTICS", "rigid_plastics"),
    2: ("SOFT_PLASTICS", "soft_plastics"),
    3: ("CARDBOARD_PAPER", "cardboard_paper"),
    4: ("METALS", "metals"),
}


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #
def _result(
    task: str,
    status: str,
    reason: str,
    owner: str,
    evidence: Sequence[str] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build the uniform harness result dict.

    ``generated_at_unix`` is real wall-clock metadata and never influences a gate
    decision. Set ``TRACESORT_DETERMINISTIC=1`` to emit ``None`` for byte-stable
    golden-file comparisons.
    """
    deterministic = os.environ.get("TRACESORT_DETERMINISTIC", "") == "1"
    payload: dict[str, Any] = {
        "task": task,
        "status": status,
        "reason": reason,
        "owner": owner,
        "evidence": list(evidence) if evidence else [],
        "fixture_based": status == SAMPLE,
        "generated_at_unix": None if deterministic else int(time.time()),
        "harness_version": HARNESS_VERSION,
    }
    payload.update(extra)
    return payload


def _module_available(name: str) -> bool:
    """Return whether a module can be resolved without importing it."""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, AttributeError, ValueError):
        return False


def _sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of a file, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> tuple[Any | None, str | None]:
    """Read a JSON document, returning (payload, error_message)."""
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, str(exc)


def _record_path(record: dict[str, Any]) -> str:
    """Return the image path stored in a manifest record, if any."""
    for key in ("path", "file", "image", "filename"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _iter_manifest_files(
    manifest: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    """Extract per-split file records, tolerating two documented shapes.

    Both ``{"splits": {"train": [...]}}`` and the flat ``{"train": [...]}`` form
    are accepted. All three split keys must be present; a missing key is a schema
    defect and never silently treated as an empty (and therefore "clean") split.
    """
    if not isinstance(manifest, dict):
        raise ValueError("manifest root must be a JSON object")
    raw = manifest.get("splits", manifest)
    if not isinstance(raw, dict):
        raise ValueError("manifest 'splits' must be an object")
    absent = [name for name in _SPLIT_NAMES if name not in raw]
    if absent:
        raise ValueError(f"manifest is missing required split keys: {absent}")
    splits: dict[str, list[dict[str, Any]]] = {}
    for name in _SPLIT_NAMES:
        entries = raw.get(name, [])
        if not isinstance(entries, list):
            raise ValueError(f"split '{name}' must be a list")
        records: list[dict[str, Any]] = []
        for entry in entries:
            if isinstance(entry, str):
                records.append({"path": entry})
            elif isinstance(entry, dict):
                records.append(entry)
            else:
                raise ValueError("split entry must be a path string or object")
        splits[name] = records
    return splits


def _resolve_under_root(root: Path, rel: str) -> Path | None:
    """Resolve ``rel`` under ``root``; return None if it escapes containment."""
    try:
        root_resolved = root.resolve()
        candidate = (root / rel).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if not candidate.is_relative_to(root_resolved):
        return None
    return candidate


def _default_perceptual_hash(image_path: Path) -> str:
    """Hash one image with imagehash; the caller guards dependency presence."""
    imagehash = importlib.import_module("imagehash")
    pil_image = importlib.import_module("PIL.Image")
    with pil_image.open(image_path) as handle:
        return str(imagehash.phash(handle))


def _cross_split_duplicates(groups: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Return groups whose members span more than one split."""
    duplicates: list[dict[str, Any]] = []
    for digest, members in groups.items():
        split_names = {member.split(":", 1)[0] for member in members}
        if len(split_names) > 1:
            duplicates.append({"digest": digest, "members": sorted(members)})
    return duplicates


def _intra_split_duplicates(groups: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Return duplicate groups confined to a single split (informational)."""
    duplicates: list[dict[str, Any]] = []
    for digest, members in groups.items():
        split_names = {member.split(":", 1)[0] for member in members}
        if len(members) > 1 and len(split_names) == 1:
            duplicates.append(
                {
                    "digest": digest,
                    "split": next(iter(split_names)),
                    "members": sorted(members),
                }
            )
    return duplicates


# --------------------------------------------------------------------------- #
# D11a - local re-hash path
# --------------------------------------------------------------------------- #
def verify_split_manifest(
    manifest_path: Path | None = None,
    *,
    image_root: Path | None = None,
    check_perceptual: bool = True,
    perceptual_hash_fn: Callable[[Path], str] | None = None,
    fixture_label: str | None = None,
) -> dict[str, Any]:
    """Verify scene-disjoint splits with SHA-256 AND perceptual hashing.

    This is the LOCAL re-hash path (D11a). Without manifest.json and images in the
    Reza environment it returns BLOCKED/NO_DATA. A certificate is issued only when
    every referenced image was re-hashed locally with both hash families and no
    cross-split collision was found.
    """
    path = manifest_path or PROJECT_ROOT / "data" / "splits" / "manifest.json"
    if not path.exists():
        return _result(
            "D11",
            MISSING,
            "split manifest not found; Abbas-owned split creation output missing",
            ABBAS,
            [str(path)],
            missing_inputs=[
                "data/splits/manifest.json",
                "dataset images referenced by the manifest",
            ],
            sha256_only_sufficient=False,
            certificate_issued=False,
            local_rehash_performed=False,
        )

    manifest, error = _read_json(path)
    if error is not None:
        return _result(
            "D11",
            MISSING,
            f"manifest unreadable: {error}",
            ABBAS,
            [str(path)],
            sha256_only_sufficient=False,
            certificate_issued=False,
            local_rehash_performed=False,
        )
    try:
        splits = _iter_manifest_files(manifest)
    except ValueError as exc:
        return _result(
            "D11",
            MISSING,
            f"manifest does not follow the documented schema: {exc}",
            ABBAS,
            [str(path)],
            sha256_only_sufficient=False,
            certificate_issued=False,
            local_rehash_performed=False,
        )

    split_counts = {name: len(records) for name, records in splits.items()}
    file_count = sum(split_counts.values())
    empty_splits = [name for name, count in split_counts.items() if count == 0]
    if empty_splits:
        return _result(
            "D11",
            EMPTY,
            f"manifest declares empty splits {empty_splits}; an empty split can "
            "never satisfy the zero-leakage criterion",
            ABBAS,
            [str(path)],
            manifest_path=str(path),
            split_counts=split_counts,
            file_count=file_count,
            sha256_only_sufficient=False,
            certificate_issued=False,
            local_rehash_performed=False,
        )

    root = image_root or path.parent
    missing_images: list[str] = []
    declared_hash_only: list[str] = []
    invalid_records: list[str] = []
    hash_groups: dict[str, list[str]] = {}
    existing: dict[str, Path] = {}

    for split_name, records in splits.items():
        for position, record in enumerate(records):
            rel = _record_path(record)
            if not rel:
                invalid_records.append(f"{split_name}:[record {position}: no path]")
                continue
            label = f"{split_name}:{rel}"
            image_path = _resolve_under_root(root, rel)
            if image_path is None:
                invalid_records.append(f"{label} (escapes image_root containment)")
                continue
            if image_path.is_file():
                digest = _sha256_file(image_path)
                existing[label] = image_path
            else:
                digest = str(record.get("sha256") or "").strip()
                if not digest:
                    missing_images.append(label)
                    continue
                # Hash declared by Abbas, NOT re-computed here: cannot certify.
                declared_hash_only.append(label)
            hash_groups.setdefault(digest, []).append(label)

    exact_duplicates = _cross_split_duplicates(hash_groups)
    intra_duplicates = _intra_split_duplicates(hash_groups)

    perceptual_status = MISSING
    perceptual_note = "perceptual check disabled by caller"
    perceptual_duplicates: list[dict[str, Any]] = []
    perceptual_hashed = 0
    if not check_perceptual:
        perceptual_status = "DISABLED"
    else:
        if perceptual_hash_fn is not None:
            perceptual_note = "caller-supplied perceptual hash function"
        elif _module_available("imagehash") and _module_available("PIL"):
            perceptual_hash_fn = _default_perceptual_hash
            perceptual_note = "imagehash.phash over manifest images"
        else:
            perceptual_note = (
                "perceptual hashing dependencies (imagehash, Pillow) unavailable"
            )
        if perceptual_hash_fn is not None:
            perceptual_status = "COMPLETED"
            perceptual_groups: dict[str, list[str]] = {}
            for label, image_path in existing.items():
                try:
                    digest = perceptual_hash_fn(image_path)
                except Exception as exc:  # noqa: BLE001 - third-party hash fn
                    perceptual_status = MISSING
                    perceptual_note = f"perceptual hashing failed: {exc}"
                    perceptual_groups = {}
                    break
                perceptual_hashed += 1
                perceptual_groups.setdefault(digest, []).append(label)
            else:
                perceptual_duplicates = _cross_split_duplicates(perceptual_groups)

    full_local_rehash = file_count > 0 and len(existing) == file_count
    common: dict[str, Any] = {
        "manifest_path": str(path),
        "image_root": str(root),
        "split_counts": split_counts,
        "file_count": file_count,
        "files_present": len(existing),
        "missing_images": missing_images,
        "declared_hash_only_images": declared_hash_only,
        "invalid_records": invalid_records,
        "exact_duplicates": exact_duplicates,
        "intra_split_duplicates": intra_duplicates,
        "perceptual_status": perceptual_status,
        "perceptual_note": perceptual_note,
        "perceptual_images_hashed": perceptual_hashed,
        "perceptual_duplicates": perceptual_duplicates,
        "sha256_only_sufficient": False,
        "local_rehash_performed": len(existing) > 0,
        "full_local_rehash": full_local_rehash,
        "certificate_issued": False,
    }

    if exact_duplicates:
        return _result(
            "D11",
            SAMPLE if fixture_label else BAD,
            "exact SHA-256 duplicates found across splits",
            ABBAS,
            [str(path)],
            **common,
        )
    if perceptual_duplicates:
        return _result(
            "D11",
            SAMPLE if fixture_label else BAD,
            "perceptual near-duplicates found across splits",
            ABBAS,
            [str(path)],
            **common,
        )
    if invalid_records:
        return _result(
            "D11",
            MISSING,
            "manifest contains records without a usable path or paths escaping "
            "image_root containment",
            ABBAS,
            [str(path)],
            missing_inputs=invalid_records,
            **common,
        )
    if missing_images or declared_hash_only:
        return _result(
            "D11",
            MISSING,
            "manifest references images that are absent from disk; declared "
            "SHA-256 values cannot substitute for a local re-hash",
            ABBAS,
            [str(path)],
            missing_inputs=missing_images + declared_hash_only,
            **common,
        )
    if perceptual_status != "COMPLETED":
        return _result(
            "D11",
            MISSING,
            "SHA-256 completed but perceptual verification is unavailable or "
            "disabled; SHA-256 alone is not sufficient for the D11 certificate",
            REZA,
            [str(path)],
            **common,
        )
    if fixture_label:
        return _result(
            "D11",
            SAMPLE,
            f"fixture-based dry run ({fixture_label}); no certificate issued",
            REZA,
            [str(path)],
            **common,
        )

    common["certificate_issued"] = True
    return _result(
        "D11",
        OK,
        "no exact or perceptual duplicates across splits; dual-hash complete "
        "over every referenced image",
        REZA,
        [str(path)],
        **common,
    )


# --------------------------------------------------------------------------- #
# D11b - consumed Abbas audit path
# --------------------------------------------------------------------------- #
def _confirm_intra_split_duplicate() -> tuple[bool, str | None]:
    """Confirm Abbas's d11 addendum documents the single duplicate as intra-split.

    Reads (never re-hashes image bytes) ``d11_dataset_split_audit.md`` and checks
    it explicitly states the duplicate pair is intra-split (train/train) and not
    cross-split. Returns ``(confirmed, file_sha256)``.
    """
    for path in (
        INTEGRATION_DIR / "d11_dataset_split_audit.md",
        ABBAS_HANDOFF_DIR / "d11_dataset_split_audit.md",
    ):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        low = text.lower()
        intra_split = "intra-split" in low and (
            "train / train" in low or "train/train" in low
        )
        not_cross = "not cross-split" in low or "zero cross-split" in low
        if intra_split and not_cross:
            return True, _sha256_file(path)
    return False, None


def consume_split_leakage_audit(
    audit_path: Path | None = None,
) -> dict[str, Any]:
    """Consume Abbas's precomputed split_leakage_report.json (D11b).

    PASS only if the audit shows clean cross-split leakage AND clean data hygiene
    (or the single duplicate is documented as intra-split). REVIEW if cross-split
    clean but duplicate/missing images lack provenance. FAIL if cross-split
    leakage is reported or the report schema is invalid.

    No local certificate is ever issued on this path: image bytes are not
    re-hashed here. ``upstream_audit_accepted`` records that Abbas's evidence was
    accepted; ``certificate_issued`` stays False.
    """
    path = audit_path or INTEGRATION_DIR / "split_leakage_report.json"
    if not path.is_file():
        ext_path = ABBAS_HANDOFF_DIR / "split_leakage_report.json"
        if ext_path.is_file():
            path = ext_path
        else:
            return _result(
                "D11",
                MISSING,
                "split_leakage_report.json not found in integration dir or "
                "external handoff",
                ABBAS,
                [str(INTEGRATION_DIR / "split_leakage_report.json")],
                missing_inputs=["split_leakage_report.json"],
                certificate_issued=False,
                upstream_audit_accepted=False,
                local_rehash_performed=False,
            )

    audit, error = _read_json(path)
    if error is not None or not isinstance(audit, dict):
        return _result(
            "D11",
            BAD,
            f"split_leakage_report.json unreadable: {error or 'root is not an object'}",
            ABBAS,
            [str(path)],
            certificate_issued=False,
            upstream_audit_accepted=False,
            local_rehash_performed=False,
        )

    file_sha256 = _sha256_file(path)
    evidence = [str(path)]

    required_ints = (
        "sha256_overlap_count",
        "dhash_overlap_count",
        "duplicate_image_count",
        "missing_image_count",
    )
    schema_defects: list[str] = []
    if not isinstance(audit.get("zero_cross_split_leakage"), bool):
        schema_defects.append("zero_cross_split_leakage (bool required)")
    for key in required_ints:
        value = audit.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            schema_defects.append(f"{key} (non-negative int required)")
    if schema_defects:
        return _result(
            "D11",
            BAD,
            "split_leakage_report.json is missing required fields or has invalid "
            f"types: {schema_defects}",
            ABBAS,
            evidence,
            schema_valid=False,
            schema_defects=schema_defects,
            audit_file_sha256=file_sha256,
            certificate_issued=False,
            upstream_audit_accepted=False,
            local_rehash_performed=False,
        )

    zero_cross = audit["zero_cross_split_leakage"]
    sha256_overlaps = audit["sha256_overlap_count"]
    dhash_overlaps = audit["dhash_overlap_count"]
    duplicate_count = audit["duplicate_image_count"]
    missing_count = audit["missing_image_count"]

    cross_split_clean = (
        zero_cross is True and sha256_overlaps == 0 and dhash_overlaps == 0
    )
    data_hygiene_clean = duplicate_count == 0 and missing_count == 0

    intra_split_confirmed = False
    d11_addendum_sha: str | None = None
    if cross_split_clean and duplicate_count == 1 and missing_count == 0:
        intra_split_confirmed, d11_addendum_sha = _confirm_intra_split_duplicate()

    provenance = (
        "consumed Abbas-provided SHA-256 + dHash audit; "
        "image bytes NOT re-hashed locally"
    )
    if intra_split_confirmed:
        provenance = (
            "consumed Abbas-provided SHA-256 + dHash audit plus intra-split "
            "duplicate clarification; image bytes NOT re-hashed locally"
        )

    base_details: dict[str, Any] = {
        "schema_valid": True,
        "zero_cross_split_leakage": zero_cross,
        "sha256_overlap_count": sha256_overlaps,
        "dhash_overlap_count": dhash_overlaps,
        "duplicate_image_count": duplicate_count,
        "missing_image_count": missing_count,
        "split_counts": audit.get("split_counts", {}),
        "unique_image_count": audit.get("unique_image_count", 0),
        "source_image_count": audit.get("source_image_count", 0),
        "seed": audit.get("seed"),
        "schema_version": audit.get("schema_version"),
        "audit_file_sha256": file_sha256,
        "certificate_issued": False,
        "upstream_audit_accepted": False,
        "local_rehash_performed": False,
        "duplicate_provenance": (
            "intra-split (train/train) confirmed via consumed d11 addendum"
            if intra_split_confirmed
            else "intra-split NOT confirmed"
        ),
        "d11_addendum_sha256": d11_addendum_sha,
        "provenance": provenance,
    }

    if not cross_split_clean:
        return _result(
            "D11",
            BAD,
            "Abbas audit reports cross-split leakage (SHA-256 and/or dHash overlaps)",
            ABBAS,
            evidence,
            **base_details,
        )
    if data_hygiene_clean:
        base_details["upstream_audit_accepted"] = True
        return _result(
            "D11",
            OK,
            "Consumed Abbas-provided SHA-256 + dHash audit on real dataset; "
            "zero cross-split leakage and clean hygiene; image bytes NOT "
            "re-hashed locally, so no local certificate is issued",
            ABBAS,
            evidence,
            **base_details,
        )
    if duplicate_count == 1 and missing_count == 0 and intra_split_confirmed:
        base_details["upstream_audit_accepted"] = True
        return _result(
            "D11",
            OK,
            "Consumed Abbas audit plus intra-split duplicate clarification; zero "
            "cross-split leakage confirmed; image bytes NOT re-hashed locally; "
            "no local certificate issued",
            ABBAS,
            evidence,
            **base_details,
        )
    return _result(
        "D11",
        REVIEW,
        "Abbas audit reports zero cross-split leakage, but duplicate/missing "
        "image counts require provenance clarification; no local image bytes "
        "were re-hashed",
        ABBAS,
        evidence,
        **base_details,
    )


# --------------------------------------------------------------------------- #
# D03 / D12 - class map reconciliation
# --------------------------------------------------------------------------- #
def _flat_alias_from_authoritative(payload: dict[str, Any]) -> dict[str, str] | None:
    """Project the rich authoritative alias artifact onto {target: dataset_label}.

    The authoritative ``class_stream_alias.json`` stores a nested
    ``class_to_stream`` table. This converts it to the flat
    ``{target_class: dataset_label}`` form the D03 reconciler consumes. Returns
    ``None`` on any structural or semantic defect so an invalid file can never be
    promoted to PASS.
    """
    class_to_stream = payload.get("class_to_stream")
    if not isinstance(class_to_stream, dict):
        return None
    if len(class_to_stream) != _EXPECTED_CLASS_COUNT:
        return None
    flat: dict[str, str] = {}
    for name, rec in class_to_stream.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(rec, dict):
            return None
        stream_id = rec.get("stream_id")
        if isinstance(stream_id, bool) or not isinstance(stream_id, int):
            return None
        if stream_id not in _CANONICAL_STREAMS:
            return None
        op_name, label = _CANONICAL_STREAMS[stream_id]
        if rec.get("operational_stream") != op_name:
            return None
        if rec.get("dataset_label") != label:
            return None
        if stream_id == 0:
            bin_ok = rec.get("target_bin") is None
            bypass_ok = rec.get("residue_bypass") is True
        else:
            bin_ok = rec.get("target_bin") == stream_id
            bypass_ok = rec.get("residue_bypass") is False
        if not (bin_ok and bypass_ok):
            return None
        flat[name] = label
    return flat


def _load_authoritative_alias() -> tuple[dict[str, str] | None, str | None, str | None]:
    """Load the authoritative alias map from the FAR-approved integration dir.

    Returns ``(alias_map, source_label, source_sha256)`` or ``(None, None, None)``
    if the authoritative file is absent or invalid. Without a valid authoritative
    file the embedded candidate is NOT used for PASS.
    """
    alias_file = INTEGRATION_DIR / "class_stream_alias.json"
    if not alias_file.is_file():
        return None, None, None
    payload, error = _read_json(alias_file)
    if error is not None or not isinstance(payload, dict) or not payload:
        return None, None, None
    sha256 = _sha256_file(alias_file)
    if "class_to_stream" in payload:
        flat = _flat_alias_from_authoritative(payload)
        if flat is None:
            return None, None, None
        return flat, "authoritative_class_stream_alias_json", sha256
    # Legacy flat {target: label} mapping, accepted only if every value is canonical.
    if all(
        isinstance(k, str) and k.strip() and isinstance(v, str) and v in STREAM_TO_REZA
        for k, v in payload.items()
    ):
        return dict(payload), "authoritative_class_stream_alias_json", sha256
    return None, None, None


def consume_class_map(
    class_map_path: Path | None = None,
    alias_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Reconcile Abbas class_map.json with Reza OperationalStream (D03).

    Uses an authoritative alias source if available. Never uses the hardcoded
    UNVERIFIED_ALIAS_CANDIDATE for PASS decisions. A caller-supplied alias map is
    a fixture and can reach at most FIXTURE_BASED, never PASS.
    """
    path = class_map_path or INTEGRATION_DIR / "class_map.json"
    if not path.is_file():
        ext_path = ABBAS_HANDOFF_DIR / "class_map.json"
        if ext_path.is_file():
            path = ext_path
        else:
            return _result(
                "D03",
                MISSING,
                "class_map.json not found in integration dir or external handoff",
                ABBAS,
                [str(INTEGRATION_DIR / "class_map.json")],
                missing_inputs=["class_map.json"],
            )

    class_map, error = _read_json(path)
    if error is not None or not isinstance(class_map, dict):
        return _result(
            "D03",
            BAD,
            f"class_map.json unreadable: {error or 'root is not an object'}",
            ABBAS,
            [str(path)],
        )

    target_classes_raw = class_map.get("target_classes", [])
    category_to_target = class_map.get("category_to_target", {})
    if not isinstance(target_classes_raw, list) or not all(
        isinstance(item, str) and item.strip() for item in target_classes_raw
    ):
        return _result(
            "D03",
            BAD,
            "class_map.json 'target_classes' must be a non-empty list of strings",
            ABBAS,
            [str(path)],
        )
    if not isinstance(category_to_target, dict):
        return _result(
            "D03",
            BAD,
            "class_map.json 'category_to_target' must be an object",
            ABBAS,
            [str(path)],
        )

    target_classes = [str(item) for item in target_classes_raw]
    auth_alias, auth_source, auth_sha256 = _load_authoritative_alias()

    if alias_map is not None:
        alias = {str(k): str(v) for k, v in alias_map.items()}
        used_source = "caller_provided_fixture"
        used_sha256 = None
    elif auth_alias is not None:
        alias = auth_alias
        used_source = auth_source
        used_sha256 = auth_sha256
    else:
        alias = UNVERIFIED_ALIAS_CANDIDATE
        used_source = "unverified_candidate_not_authoritative"
        used_sha256 = None

    mapped_streams: set[str] = set()
    unmapped: list[str] = []
    unknown_labels: set[str] = set()
    for target in target_classes:
        stream = alias.get(target)
        if stream is None:
            unmapped.append(target)
            continue
        if stream not in STREAM_TO_REZA:
            unknown_labels.add(stream)
            continue
        mapped_streams.add(stream)

    expected_streams = set(STREAM_TO_REZA)
    missing_streams = expected_streams - mapped_streams
    reza_streams = {STREAM_TO_REZA[s] for s in mapped_streams}
    expected_reza = set(STREAM_TO_REZA.values())
    missing_reza = expected_reza - reza_streams

    orphan_categories = sorted(
        {
            str(value)
            for value in category_to_target.values()
            if str(value) not in set(target_classes)
        }
    )
    duplicate_targets = sorted(
        {t for t in target_classes if target_classes.count(t) > 1}
    )
    class_count_ok = len(set(target_classes)) == _EXPECTED_CLASS_COUNT

    evidence = [str(path)]
    details: dict[str, Any] = {
        "abbas_target_classes": target_classes,
        "target_class_count": len(target_classes),
        "expected_class_count": _EXPECTED_CLASS_COUNT,
        "class_count_matches": class_count_ok,
        "duplicate_target_classes": duplicate_targets,
        "alias_map_used": alias,
        "alias_source": used_source,
        "alias_source_sha256": used_sha256,
        "mapped_streams": sorted(mapped_streams),
        "unmapped_target_classes": unmapped,
        "unknown_dataset_labels": sorted(unknown_labels),
        "missing_streams": sorted(missing_streams),
        "reza_operational_streams_covered": sorted(reza_streams),
        "missing_reza_streams": sorted(missing_reza),
        "orphan_category_targets": orphan_categories,
        "category_to_target": category_to_target,
        "class_map_sha256": _sha256_file(path),
    }

    if alias_map is None and auth_alias is None:
        return _result(
            "D03",
            REVIEW,
            "Abbas class_map target classes are not authoritatively mapped to "
            "Reza OperationalStream; required: confirmed class_stream_alias.json "
            "or a complete target_class->stream table in d12_obb_mapping_audit.md",
            REZA,
            evidence,
            **details,
        )

    incomplete = (
        unmapped
        or missing_streams
        or missing_reza
        or unknown_labels
        or orphan_categories
        or duplicate_targets
        or not class_count_ok
    )
    if incomplete:
        return _result(
            "D03",
            BAD,
            "Authoritative alias mapping is incomplete or inconsistent "
            f"(unmapped={len(unmapped)}, missing_streams={sorted(missing_streams)}, "
            f"unknown_labels={sorted(unknown_labels)}, "
            f"orphan_categories={orphan_categories}, "
            f"class_count={len(set(target_classes))}/{_EXPECTED_CLASS_COUNT})",
            REZA,
            evidence,
            **details,
        )

    if alias_map is not None:
        return _result(
            "D03",
            SAMPLE,
            "Full bijection verified with a CALLER-SUPPLIED alias fixture; "
            "not an authoritative reconciliation",
            REZA,
            evidence,
            **details,
        )

    return _result(
        "D03",
        OK,
        f"Full bijection via authoritative source: all {len(target_classes)} Abbas "
        f"target classes map to {len(mapped_streams)} streams, all "
        f"{len(reza_streams)} Reza OperationalStreams covered",
        REZA,
        evidence,
        **details,
    )


# --------------------------------------------------------------------------- #
# D14 - consumed evaluation tables
# --------------------------------------------------------------------------- #
def _safe_percent(text: str) -> float | None:
    """Parse a percentage token defensively (rejects '88.3.2' style defects)."""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0.0 or value > 100.0:
        return None
    return value


def _extract_map_from_gate4_report(
    report_path: Path,
) -> tuple[float | None, dict[str, Any] | None, dict[str, Any]]:
    """Extract mAP@0.5, per-class AP and stated provenance from the report."""
    meta: dict[str, Any] = {
        "weights_artifact": None,
        "is_mock": None,
        "provenance_stated_in_report": False,
    }
    try:
        content = report_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        meta["error"] = f"report unreadable: {exc}"
        return None, None, meta

    mock_match = re.search(r"is_mock\s*[:=]\s*`?(true|false)`?", content, re.IGNORECASE)
    if mock_match:
        meta["is_mock"] = mock_match.group(1).lower() == "true"
    weights_match = re.search(r"([A-Za-z0-9_.\-]+\.pt)\b", content)
    if weights_match:
        meta["weights_artifact"] = weights_match.group(1)
    meta["provenance_stated_in_report"] = bool(
        meta["weights_artifact"] or meta["is_mock"] is not None
    )

    overall_map: float | None = None
    map_match = re.search(r"Overall\s+mAP@0\.5[:\s]*\*\*([\d.]+)%\*\*", content)
    if not map_match:
        map_match = re.search(r"mAP@0\.5\s*[:=]\s*([\d.]+)\s*%", content)
    if map_match:
        overall_map = _safe_percent(map_match.group(1))

    class_aps: dict[str, Any] = {}
    class_pattern = re.compile(
        r"\|\s*(\d+):\s*([^|]+?)\s*\|\s*([\d.]+)%\s*\|\s*(\d+)\s*"
        r"\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|"
    )
    for match in class_pattern.finditer(content):
        ap = _safe_percent(match.group(3))
        if ap is None:
            continue
        class_aps[match.group(2).strip()] = {
            "class_id": int(match.group(1)),
            "ap": ap,
            "gt": int(match.group(4)),
            "predictions": int(match.group(5)),
            "tp": int(match.group(6)),
            "fp": int(match.group(7)),
        }
    return overall_map, class_aps or None, meta


def consume_evaluation_tables(
    eval_path: Path | None = None,
) -> dict[str, Any]:
    """Consume Abbas evaluation tables from d20_gate4_report.md (D14).

    Reads read-only from ABBAS_HANDOFF_DIR by default. Sub-statuses:
      * D14(a) render_status  = PASS when the per-class AP table parses.
      * D14(b) threshold_status = FAIL when mAP@0.5 < 80% interim (82% final).
    The overall status follows the evidence: FAIL below the interim threshold,
    PASS when both sub-checks pass, REVIEW when the threshold passes but the
    per-class table is missing, BLOCKED when the report is mock-flagged/absent.
    """
    path = eval_path or ABBAS_HANDOFF_DIR / "d20_gate4_report.md"
    if not path.is_file():
        int_path = INTEGRATION_DIR / "d20_gate4_report.md"
        if int_path.is_file():
            path = int_path
        else:
            return _result(
                "D14",
                MISSING,
                "d20_gate4_report.md not found in external handoff or integration dir",
                ABBAS,
                [str(ABBAS_HANDOFF_DIR / "d20_gate4_report.md")],
                missing_inputs=["d20_gate4_report.md"],
                real_evaluation=False,
            )

    overall_map, class_aps, meta = _extract_map_from_gate4_report(path)
    evidence = [str(path)]
    file_sha256 = _sha256_file(path)

    if meta.get("is_mock") is True:
        return _result(
            "D14",
            MISSING,
            "report is flagged is_mock=true; mock self-check metrics are rejected "
            "as model evidence (no fabrication)",
            ABBAS,
            evidence,
            eval_file_sha256=file_sha256,
            mock_self_check_rejected=True,
            real_evaluation=False,
            **{k: v for k, v in meta.items() if k != "error"},
        )
    if overall_map is None:
        return _result(
            "D14",
            BAD,
            "Could not extract a valid mAP@0.5 percentage from the evaluation "
            f"report{': ' + meta['error'] if meta.get('error') else ''}",
            ABBAS,
            evidence,
            eval_file_sha256=file_sha256,
            real_evaluation=False,
        )

    if meta["weights_artifact"]:
        mock_flag = str(meta["is_mock"]).lower()
        provenance = f"{meta['weights_artifact']} (is_mock={mock_flag})"
    else:
        provenance = "provenance not stated in the report; weights artifact unverified"

    if class_aps:
        matrix_data = {label: class_aps[label] for label in sorted(class_aps)}
        render_status = OK
        render_reason = (
            "per-class AP table consumed from Abbas evaluation report; "
            "real evaluation data present"
        )
    else:
        matrix_data = {}
        render_status = MISSING
        render_reason = "no per-class AP table found in the evaluation report"

    interim_met = overall_map >= _INTERIM_MAP_THRESHOLD
    final_met = overall_map >= _FINAL_MAP_THRESHOLD
    threshold_status = OK if interim_met else BAD
    comparator = ">=" if interim_met else "<"
    threshold_reason = (
        f"mAP@0.5 = {overall_map:.2f}% {comparator} {_INTERIM_MAP_THRESHOLD}% interim "
        f"(D14); final D20 threshold {_FINAL_MAP_THRESHOLD}% "
        f"{'met' if final_met else 'not yet met'}; provenance: {provenance}"
    )

    details: dict[str, Any] = {
        "overall_mAP50": overall_map,
        "per_class_ap": matrix_data,
        "per_class_count": len(matrix_data),
        "interim_threshold": _INTERIM_MAP_THRESHOLD,
        "final_threshold": _FINAL_MAP_THRESHOLD,
        "interim_threshold_met": interim_met,
        "final_threshold_met": final_met,
        "provenance": provenance,
        "provenance_stated_in_report": meta["provenance_stated_in_report"],
        "weights_artifact": meta["weights_artifact"],
        "is_mock_flag": meta["is_mock"],
        "mock_self_check_rejected": meta["is_mock"] is True,
        "render_status": render_status,
        "render_reason": render_reason,
        "threshold_status": threshold_status,
        "threshold_reason": threshold_reason,
        "eval_file_sha256": file_sha256,
        "real_evaluation": True,
    }

    if not interim_met:
        status = BAD
    elif render_status == OK:
        status = OK
    else:
        status = REVIEW
    return _result(
        "D14",
        status,
        f"D14(a) render: {render_reason}; D14(b) threshold: {threshold_reason}",
        ABBAS,
        evidence,
        **details,
    )


# --------------------------------------------------------------------------- #
# D13 - CPU inference profile
# --------------------------------------------------------------------------- #
def _latency_stats(samples_ms: Sequence[float]) -> dict[str, float]:
    """Return min/mean/max/p95 (nearest-rank) for millisecond samples."""
    ordered = sorted(samples_ms)
    count = len(ordered)
    if count == 0:
        return {"min_ms": 0.0, "mean_ms": 0.0, "max_ms": 0.0, "p95_ms": 0.0}
    p95_index = max(0, min(count - 1, math.ceil(0.95 * count) - 1))
    return {
        "min_ms": round(ordered[0], 4),
        "mean_ms": round(sum(ordered) / count, 4),
        "max_ms": round(ordered[-1], 4),
        "p95_ms": round(ordered[p95_index], 4),
    }


def profile_inference(
    model_path: Path | None = None,
    callable_fn: Callable[[], Any] | None = None,
    *,
    warmup: int = 3,
    iterations: int = 20,
    fixture_label: str | None = None,
    real_measurement: bool = False,
) -> dict[str, Any]:
    """Profile one CPU forward pass; never invent latency for a missing model.

    ``real_measurement=True`` is an explicit caller assertion that ``callable_fn``
    executes the artifact at ``model_path``. It is only honoured when that artifact
    exists and its SHA-256 is recorded as evidence; otherwise the run stays
    FIXTURE_BASED.
    """
    if warmup < 0 or iterations <= 0:
        return _result(
            "D13",
            BAD,
            "warmup must be >= 0 and iterations must be > 0",
            REZA,
            [],
            real_latency=False,
        )

    if callable_fn is None:
        path = model_path or PROJECT_ROOT / "models" / "perception.onnx"
        if not path.is_file():
            return _result(
                "D13",
                MISSING,
                "model artifact absent; Abbas-owned export missing",
                ABBAS,
                [str(path)],
                missing_inputs=["models/perception.onnx"],
                real_latency=False,
            )
        suffix = path.suffix.lower()
        runtime = {".onnx": "onnxruntime", ".pt": "torch", ".pth": "torch"}.get(
            suffix, ""
        )
        if runtime and _module_available(runtime):
            return _result(
                "D13",
                MISSING,
                "artifact present but no loader is implemented in this harness; "
                f"{runtime} is available, loading is a Week 3 follow-up",
                REZA,
                [str(path)],
                p0_prerequisite=False,
                real_latency=False,
                artifact_sha256=_sha256_file(path),
            )
        return _result(
            "D13",
            MISSING,
            "artifact present but CPU runtime "
            f"'{runtime or 'unknown'}' is not installed; "
            "P0 prerequisite, do not auto-install",
            REZA,
            [str(path)],
            missing_inputs=[runtime or "inference runtime"],
            p0_prerequisite=True,
            real_latency=False,
            artifact_sha256=_sha256_file(path),
        )

    artifact_sha: str | None = None
    if real_measurement:
        if model_path is None or not Path(model_path).is_file():
            return _result(
                "D13",
                BAD,
                "real_measurement=True asserted without an existing model artifact; "
                "refusing to report a real latency",
                REZA,
                [str(model_path)] if model_path else [],
                real_latency=False,
            )
        artifact_sha = _sha256_file(Path(model_path))

    try:
        for _ in range(warmup):
            callable_fn()
        samples: list[float] = []
        for _ in range(iterations):
            start = time.perf_counter()
            callable_fn()
            samples.append((time.perf_counter() - start) * 1000.0)
    except Exception as exc:  # noqa: BLE001 - callable is caller-supplied
        return _result(
            "D13",
            BAD,
            f"inference callable raised {type(exc).__name__}: {exc}",
            REZA,
            [str(model_path)] if model_path else ["callable_fn"],
            real_latency=False,
            warmup=warmup,
            iterations=iterations,
        )

    details: dict[str, Any] = {
        "latency": _latency_stats(samples),
        "warmup": warmup,
        "iterations": iterations,
        "sample_count": len(samples),
        "measurement_boundary": MEASUREMENT_BOUNDARY,
        "artifact_sha256": artifact_sha,
    }
    if real_measurement:
        return _result(
            "D13",
            OK,
            "measured CPU forward pass over the caller-bound exported artifact "
            f"({Path(model_path).name}); artifact SHA-256 recorded",
            REZA,
            [str(model_path)],
            real_latency=True,
            measurement_claim="caller-asserted callable executes the hashed artifact",
            **details,
        )
    return _result(
        "D13",
        SAMPLE,
        "callable-provided measurement "
        f"({fixture_label or 'unlabelled callable'}); "
        "fixture-based unless the callable wraps a real exported model",
        REZA,
        [fixture_label or "callable_fn"],
        real_latency=False,
        **details,
    )


# --------------------------------------------------------------------------- #
# D14 - confusion matrix rendering
# --------------------------------------------------------------------------- #
def _matrix_from_pairs(
    labels: Sequence[str], pairs: Sequence[Sequence[str]]
) -> tuple[list[list[int]], int]:
    """Build a class-wise confusion matrix; also return the dropped-pair count."""
    index = {label: position for position, label in enumerate(labels)}
    matrix = [[0 for _ in labels] for _ in labels]
    dropped = 0
    for pair in pairs:
        if len(pair) < 2:
            dropped += 1
            continue
        true_label, pred_label = str(pair[0]), str(pair[1])
        if true_label in index and pred_label in index:
            matrix[index[true_label]][index[pred_label]] += 1
        else:
            dropped += 1
    return matrix, dropped


def render_confusion_matrix(
    evaluation_log_path: Path | None = None,
    fixture: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render a class-wise confusion matrix from a log or a labelled fixture."""
    if fixture is not None:
        labels = [str(label) for label in fixture.get("labels", [])]
        pairs = [list(pair) for pair in fixture.get("pairs", [])]
        if not labels or not pairs:
            return _result(
                "D14",
                EMPTY,
                "fixture must provide non-empty 'labels' and 'pairs'",
                REZA,
                ["fixture"],
                real_evaluation=False,
            )
        matrix, dropped = _matrix_from_pairs(labels, pairs)
        return _result(
            "D14",
            SAMPLE,
            "fixture-based confusion matrix; not a real evaluation render",
            REZA,
            ["fixture"],
            labels=labels,
            matrix=matrix,
            total=sum(sum(row) for row in matrix),
            dropped_pairs=dropped,
            real_evaluation=False,
        )

    path = evaluation_log_path or PROJECT_ROOT / "runs" / "eval" / "latest.jsonl"
    if not path.is_file():
        return _result(
            "D14",
            MISSING,
            "evaluation logs absent; Abbas-owned interim evaluation output missing",
            ABBAS,
            [str(path)],
            missing_inputs=[
                "runs/eval/latest.jsonl",
                "dashboard/src/data.yaml",
                "frontend/package.json for real UI runtime",
            ],
            real_evaluation=False,
        )
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return _result(
            "D14",
            MISSING,
            f"evaluation log unreadable: {exc}",
            ABBAS,
            [str(path)],
            real_evaluation=False,
        )

    pairs: list[list[str]] = []
    labels: list[str] = []
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            return _result(
                "D14",
                MISSING,
                f"evaluation log line {line_number} is not valid JSON",
                ABBAS,
                [str(path)],
                real_evaluation=False,
            )
        if not isinstance(record, dict):
            continue
        true_label = record.get("y_true", record.get("ground_truth"))
        pred_label = record.get("y_pred", record.get("prediction"))
        if true_label is None or pred_label is None:
            continue
        pairs.append([str(true_label), str(pred_label)])
        for label in (str(true_label), str(pred_label)):
            if label not in labels:
                labels.append(label)

    if not pairs:
        return _result(
            "D14",
            EMPTY,
            "evaluation log has no y_true/y_pred pairs",
            ABBAS,
            [str(path)],
            real_evaluation=False,
        )

    labels.sort()
    matrix, dropped = _matrix_from_pairs(labels, pairs)
    return _result(
        "D14",
        OK,
        "confusion matrix built from the real evaluation log",
        REZA,
        [str(path)],
        labels=labels,
        matrix=matrix,
        total=sum(sum(row) for row in matrix),
        dropped_pairs=dropped,
        evaluation_log_sha256=_sha256_file(path),
        real_evaluation=True,
    )


# --------------------------------------------------------------------------- #
# K.4 - active-learning staging
# --------------------------------------------------------------------------- #
def stage_uncertain_detections(
    detections: list[dict[str, Any]] | None = None,
    output_dir: Path | None = None,
    *,
    confidence_threshold: float = 0.35,
    min_confidence: float = 0.0,
    fixture_label: str | None = None,
    source_evidence: Path | None = None,
) -> dict[str, Any]:
    """Stage uncertain detections; never invent detections or a data directory.

    Uncertainty band is ``[min_confidence, confidence_threshold)``. Defaults keep
    the v3.4 behaviour (everything below 0.35); pass ``min_confidence=0.25`` and
    ``confidence_threshold=0.55`` for the symmetric review band.

    Staging is FIXTURE_BASED unless ``source_evidence`` points at an existing
    Abbas detector output file, whose SHA-256 is then recorded as provenance.
    """
    target = output_dir or PROJECT_ROOT / "data" / "active_learning" / "candidates"
    if not detections:
        return _result(
            "K.4",
            MISSING,
            "no real detections available; Abbas-owned detector output missing",
            ABBAS,
            [str(target)],
            missing_inputs=["real detections with confidence scores"],
            would_stage_dir=str(target),
            dir_created=False,
            staged_count=0,
            real_accumulation=False,
        )
    if not isinstance(detections, list) or not all(
        isinstance(item, dict) for item in detections
    ):
        return _result(
            "K.4",
            BAD,
            "detections must be a list of objects",
            REZA,
            [str(target)],
            dir_created=False,
            staged_count=0,
            real_accumulation=False,
        )
    if not (0.0 <= min_confidence <= confidence_threshold <= 1.0):
        return _result(
            "K.4",
            BAD,
            "require 0.0 <= min_confidence <= confidence_threshold <= 1.0",
            REZA,
            [str(target)],
            dir_created=False,
            staged_count=0,
            real_accumulation=False,
        )
    if output_dir is None:
        return _result(
            "K.4",
            MISSING,
            "output_dir not provided; refusing to create the persistent "
            "data/active_learning directory without an explicit target",
            REZA,
            [str(target)],
            would_stage_dir=str(target),
            dir_created=False,
            staged_count=0,
            real_accumulation=False,
        )

    staged: list[dict[str, Any]] = []
    skipped_no_score = 0
    for position, detection in enumerate(detections):
        score = detection.get("confidence", detection.get("score"))
        if score is None:
            skipped_no_score += 1
            continue
        try:
            confidence = float(score)
        except (TypeError, ValueError):
            skipped_no_score += 1
            continue
        if not math.isfinite(confidence):
            skipped_no_score += 1
            continue
        if confidence >= confidence_threshold or confidence < min_confidence:
            continue
        staged.append({**detection, "staged_index": position})

    if not staged:
        return _result(
            "K.4",
            EMPTY,
            "no detection fell into the uncertainty band "
            f"[{min_confidence}, {confidence_threshold}); nothing staged",
            REZA,
            [str(target)],
            would_stage_dir=str(target),
            confidence_threshold=confidence_threshold,
            min_confidence=min_confidence,
            provided_count=len(detections),
            skipped_without_score=skipped_no_score,
            dir_created=False,
            staged_count=0,
            real_accumulation=False,
        )

    real_source = source_evidence is not None and Path(source_evidence).is_file()
    source_sha = _sha256_file(Path(source_evidence)) if real_source else None
    dir_created = not target.exists()
    written: list[str] = []
    try:
        target.mkdir(parents=True, exist_ok=True)
        for detection in staged:
            name = f"candidate_{detection['staged_index']:05d}.json"
            target_file = target / name
            target_file.write_text(
                json.dumps(detection, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            written.append(str(target_file))
    except (OSError, TypeError, ValueError) as exc:
        return _result(
            "K.4",
            BAD,
            f"staging write failed: {exc}",
            REZA,
            [str(target)],
            dir_created=dir_created,
            staged_count=len(written),
            real_accumulation=False,
        )

    details: dict[str, Any] = {
        "stage_dir": str(target),
        "confidence_threshold": confidence_threshold,
        "min_confidence": min_confidence,
        "provided_count": len(detections),
        "skipped_without_score": skipped_no_score,
        "staged_count": len(staged),
        "dir_created": dir_created,
        "within_project_root": target.resolve().is_relative_to(PROJECT_ROOT.resolve()),
        "source_evidence": str(source_evidence) if real_source else None,
        "source_evidence_sha256": source_sha,
        "real_accumulation": bool(real_source),
    }
    if real_source:
        return _result(
            "K.4",
            OK,
            f"staged {len(staged)} uncertain candidates from the hashed Abbas "
            "detector output for operator review",
            REZA,
            written,
            **details,
        )
    return _result(
        "K.4",
        SAMPLE,
        "fixture-based staging "
        f"({fixture_label or 'unlabelled detections'}); "
        "not real candidate accumulation",
        REZA,
        written,
        **details,
    )


# --------------------------------------------------------------------------- #
# D15 - owner-aware aggregation
# --------------------------------------------------------------------------- #
def run_all() -> dict[str, Any]:
    """Run every Reza-side Week 3 harness and aggregate honest statuses.

    Owner-aware aggregation:
      * reza_failed_count : owner Reza AND status FAIL
      * abbas_failed_count: owner Abbas AND status FAIL
      * review_count      : status REVIEW
      * blocked_count     : status BLOCKED or NO_DATA
      * fixture_based_count: status FIXTURE_BASED
      * pass_count        : status PASS

    Aggregate status:
      * FAIL only if reza_failed_count > 0
      * REVIEW if (abbas_failed_count > 0 or review_count > 0) and no Reza failure
      * BLOCKED if only blocked/fixture remain
      * PASS only if no failures, no reviews, no blocked, no fixtures
    """
    results = {
        "D11_local_rehash": verify_split_manifest(),
        "D11_abbas_audit": consume_split_leakage_audit(),
        "D03_class_map": consume_class_map(),
        "D13": profile_inference(),
        "D14": consume_evaluation_tables(),
        "K.4": stage_uncertain_detections(),
    }

    reza_failed_tasks: list[str] = []
    abbas_failed_tasks: list[str] = []
    review_tasks: list[str] = []
    blocked_tasks: list[str] = []
    fixture_tasks: list[str] = []
    pass_tasks: list[str] = []

    for task, result in results.items():
        status = result["status"]
        owner = result.get("owner", "")
        if status == BAD and owner == REZA:
            reza_failed_tasks.append(task)
        if status == BAD and owner == ABBAS:
            abbas_failed_tasks.append(task)
        if status == REVIEW:
            review_tasks.append(task)
        if status in (MISSING, EMPTY):
            blocked_tasks.append(task)
        if status == SAMPLE:
            fixture_tasks.append(task)
        if status == OK:
            pass_tasks.append(task)

    reza_failed_count = len(reza_failed_tasks)
    abbas_failed_count = len(abbas_failed_tasks)
    review_count = len(review_tasks)
    blocked_count = len(blocked_tasks)
    fixture_based_count = len(fixture_tasks)
    pass_count = len(pass_tasks)

    if reza_failed_count > 0:
        agg_status = BAD
    elif abbas_failed_count > 0 or review_count > 0:
        agg_status = REVIEW
    elif blocked_count > 0 or fixture_based_count > 0:
        agg_status = MISSING
    else:
        agg_status = OK

    return _result(
        "D15",
        agg_status,
        (
            f"Reza-side harnesses executed; {len(results)} results, "
            f"reza_failed={reza_failed_count}, abbas_failed={abbas_failed_count}, "
            f"review={review_count}, blocked={blocked_count}, "
            f"fixture_based={fixture_based_count}, pass={pass_count}"
        ),
        REZA,
        [],
        results=results,
        reza_failed_count=reza_failed_count,
        abbas_failed_count=abbas_failed_count,
        review_count=review_count,
        blocked_count=blocked_count,
        fixture_based_count=fixture_based_count,
        pass_count=pass_count,
        failed_tasks=reza_failed_tasks + abbas_failed_tasks + review_tasks,
        reza_failed_tasks=reza_failed_tasks,
        abbas_failed_tasks=abbas_failed_tasks,
        review_tasks=review_tasks,
        blocked_tasks=blocked_tasks,
        fixture_tasks=fixture_tasks,
        pass_tasks=pass_tasks,
        gate3_green=agg_status == OK,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run one harness or all of them and print JSON to stdout.

    Exit code contract:
      * 1 only for a Reza-owned FAIL (a real harness/logic defect).
      * 0 for PASS / REVIEW / BLOCKED / NO_DATA / FIXTURE_BASED and for honestly
        reported Abbas-owned FAIL (cross-owner blocker, not a Reza defect).
      * ``--strict`` makes ANY FAIL exit 1 (use in CI once Gate 2 is green).
    """
    parser = argparse.ArgumentParser(description="Week 3 Reza-side harnesses")
    parser.add_argument(
        "command",
        nargs="?",
        default=None,
        choices=("all", "d11", "d11_audit", "d03", "d13", "d14", "d14_matrix", "k4"),
    )
    parser.add_argument(
        "--command",
        dest="command_opt",
        default=None,
        choices=("all", "d11", "d11_audit", "d03", "d13", "d14", "d14_matrix", "k4"),
        help="alias for the positional command",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 on any FAIL, including Abbas-owned failures",
    )
    args = parser.parse_args(argv)
    command = args.command_opt or args.command or "all"

    dispatch: dict[str, Callable[[], dict[str, Any]]] = {
        "all": run_all,
        "d11": verify_split_manifest,
        "d11_audit": consume_split_leakage_audit,
        "d03": consume_class_map,
        "d13": profile_inference,
        "d14": consume_evaluation_tables,
        "d14_matrix": render_confusion_matrix,
        "k4": stage_uncertain_detections,
    }
    payload = dispatch[command]()
    print(json.dumps(payload, indent=2, sort_keys=True))
    if payload["status"] != BAD:
        return 0
    return 1 if (args.strict or payload.get("owner") == REZA) else 0


if __name__ == "__main__":
    raise SystemExit(main())
