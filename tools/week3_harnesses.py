"""Week 3 Reza-side harnesses (D11-D15, K.4).

Every public function returns a JSON-serialisable dict with ``task``,
``status``, ``reason``, ``owner`` and ``evidence``. Missing Abbas-owned inputs
return ``BLOCKED`` or ``NO_DATA``; synthetic inputs return ``FIXTURE_BASED``.

This module never fabricates leakage certificates, inference latency,
confusion matrices, or active-learning candidate accumulation. SHA-256 alone is
not sufficient for the D11 zero-leakage certificate; perceptual hashing is
optional and dependency-guarded.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]

OK = "PASS"
BAD = "FAIL"
MISSING = "BLOCKED"
EMPTY = "NO_DATA"
SAMPLE = "FIXTURE_BASED"

REZA = "Reza"
ABBAS = "Abbas"

_SPLIT_NAMES = ("train", "val", "test")

MEASUREMENT_BOUNDARY = (
    "Single forward pass of the provided callable or artifact. Excludes image "
    "pre/post-processing, IPC transport, and end-to-end pipeline latency (D25)."
)


def _result(
    task: str,
    status: str,
    reason: str,
    owner: str,
    evidence: Sequence[str] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build the uniform harness result dict."""
    payload: dict[str, Any] = {
        "task": task,
        "status": status,
        "reason": reason,
        "owner": owner,
        "evidence": list(evidence) if evidence else [],
        "fixture_based": status == SAMPLE,
        "generated_at_unix": None,
    }
    payload.update(extra)
    return payload


def _module_available(name: str) -> bool:
    """Return whether a module can be resolved without importing it."""
    return importlib.util.find_spec(name) is not None


def _sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of a file, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _record_path(record: dict[str, Any]) -> str:
    """Return the image path stored in a manifest record, if any."""
    for key in ("path", "file", "image", "filename"):
        value = record.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _iter_manifest_files(
    manifest: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    """Extract per-split file records, tolerating two documented shapes."""
    raw = manifest.get("splits", manifest)
    if not isinstance(raw, dict):
        raise ValueError("manifest 'splits' must be an object")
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


def verify_split_manifest(
    manifest_path: Path | None = None,
    *,
    image_root: Path | None = None,
    check_perceptual: bool = True,
    perceptual_hash_fn: Callable[[Path], str] | None = None,
    fixture_label: str | None = None,
) -> dict[str, Any]:
    """Verify scene-disjoint splits with SHA-256 and optional perceptual hashing."""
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
        )
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        splits = _iter_manifest_files(manifest)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        return _result(
            "D11",
            MISSING,
            f"manifest unreadable with the documented schema: {exc}",
            ABBAS,
            [str(path)],
            sha256_only_sufficient=False,
            certificate_issued=False,
        )

    root = image_root or path.parent
    missing_images: list[str] = []
    hash_groups: dict[str, list[str]] = {}
    existing: dict[str, Path] = {}
    for split_name, records in splits.items():
        for record in records:
            rel = _record_path(record)
            if not rel:
                continue
            label = f"{split_name}:{rel}"
            image_path = root / rel
            if image_path.exists():
                digest = _sha256_file(image_path)
                existing[label] = image_path
            else:
                digest = str(record.get("sha256") or "")
                if not digest:
                    missing_images.append(label)
                    continue
            hash_groups.setdefault(digest, []).append(label)

    exact_duplicates = _cross_split_duplicates(hash_groups)

    perceptual_status = MISSING
    perceptual_note = "perceptual check disabled by caller"
    perceptual_duplicates: list[dict[str, Any]] = []
    if not check_perceptual:
        perceptual_status = "DISABLED"
    if check_perceptual:
        if perceptual_hash_fn is not None:
            perceptual_status = "COMPLETED"
            perceptual_note = "caller-supplied perceptual hash function"
        elif _module_available("imagehash") and _module_available("PIL"):
            perceptual_hash_fn = _default_perceptual_hash
            perceptual_status = "COMPLETED"
            perceptual_note = "imagehash.phash over manifest images"
        else:
            perceptual_note = (
                "perceptual hashing dependencies (imagehash, Pillow) unavailable"
            )
        if perceptual_hash_fn is not None:
            perceptual_groups: dict[str, list[str]] = {}
            for label, image_path in existing.items():
                try:
                    digest = perceptual_hash_fn(image_path)
                except (ImportError, OSError, ValueError) as exc:
                    perceptual_status = MISSING
                    perceptual_note = f"perceptual hashing failed: {exc}"
                    break
                perceptual_groups.setdefault(digest, []).append(label)
            else:
                perceptual_duplicates = _cross_split_duplicates(perceptual_groups)

    file_count = sum(len(records) for records in splits.values())
    common: dict[str, Any] = {
        "manifest_path": str(path),
        "split_counts": {name: len(records) for name, records in splits.items()},
        "file_count": file_count,
        "files_present": len(existing),
        "missing_images": missing_images,
        "exact_duplicates": exact_duplicates,
        "perceptual_status": perceptual_status,
        "perceptual_note": perceptual_note,
        "perceptual_duplicates": perceptual_duplicates,
        "sha256_only_sufficient": False,
    }

    if exact_duplicates:
        return _result(
            "D11",
            SAMPLE if fixture_label else BAD,
            "exact SHA-256 duplicates found across splits",
            ABBAS,
            [str(path)],
            certificate_issued=False,
            **common,
        )
    if perceptual_duplicates:
        return _result(
            "D11",
            SAMPLE if fixture_label else BAD,
            "perceptual near-duplicates found across splits",
            ABBAS,
            [str(path)],
            certificate_issued=False,
            **common,
        )
    if missing_images:
        return _result(
            "D11",
            MISSING,
            "manifest references images that are absent from disk",
            ABBAS,
            [str(path)],
            missing_inputs=missing_images,
            certificate_issued=False,
            **common,
        )
    if perceptual_status == MISSING:
        return _result(
            "D11",
            MISSING,
            "SHA-256 completed but perceptual verification is unavailable; "
            "SHA-256 alone is not sufficient for the D11 certificate",
            REZA,
            [str(path)],
            certificate_issued=False,
            **common,
        )
    if not check_perceptual and not fixture_label:
        return _result(
            "D11",
            MISSING,
            "perceptual verification disabled by the caller; SHA-256 alone is "
            "not sufficient for the D11 certificate",
            REZA,
            [str(path)],
            certificate_issued=False,
            **common,
        )
    if fixture_label:
        return _result(
            "D11",
            SAMPLE,
            f"fixture-based dry run ({fixture_label}); no certificate issued",
            REZA,
            [str(path)],
            certificate_issued=False,
            **common,
        )
    return _result(
        "D11",
        OK,
        "no exact or perceptual duplicates across splits; dual-hash complete",
        REZA,
        [str(path)],
        certificate_issued=True,
        **common,
    )


def _latency_stats(samples_ms: list[float]) -> dict[str, float]:
    """Return min/mean/max/p95 for a list of millisecond samples."""
    ordered = sorted(samples_ms)
    count = len(ordered)
    p95_index = min(count - 1, max(0, int(round(0.95 * (count - 1)))))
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
) -> dict[str, Any]:
    """Profile one CPU forward pass; never invent latency for a missing model."""
    if callable_fn is None:
        path = model_path or PROJECT_ROOT / "models" / "perception.onnx"
        if not path.exists():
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
                f"artifact present but no loader is implemented in this harness; "
                f"{runtime} is available, loading is a Week 3 follow-up",
                REZA,
                [str(path)],
                p0_prerequisite=False,
                real_latency=False,
            )
        return _result(
            "D13",
            MISSING,
            f"artifact present but CPU runtime '{runtime or 'unknown'}' is not "
            "installed; P0 prerequisite, do not auto-install",
            REZA,
            [str(path)],
            missing_inputs=[runtime or "inference runtime"],
            p0_prerequisite=True,
            real_latency=False,
        )

    if warmup < 0 or iterations <= 0:
        return _result(
            "D13",
            BAD,
            "warmup must be >= 0 and iterations must be > 0",
            REZA,
            [],
            real_latency=False,
        )

    for _ in range(warmup):
        callable_fn()
    samples: list[float] = []
    for _ in range(iterations):
        start = time.perf_counter()
        callable_fn()
        samples.append((time.perf_counter() - start) * 1000.0)

    return _result(
        "D13",
        SAMPLE,
        f"callable-provided measurement ({fixture_label or 'unlabelled callable'}); "
        "fixture-based unless the callable wraps a real exported model",
        REZA,
        [fixture_label or "callable_fn"],
        latency=_latency_stats(samples),
        warmup=warmup,
        iterations=iterations,
        real_latency=False,
        measurement_boundary=MEASUREMENT_BOUNDARY,
    )


def _matrix_from_pairs(
    labels: Sequence[str], pairs: Sequence[Sequence[str]]
) -> list[list[int]]:
    """Build a class-wise confusion matrix from ordered label pairs."""
    index = {label: position for position, label in enumerate(labels)}
    matrix = [[0 for _ in labels] for _ in labels]
    for pair in pairs:
        true_label, pred_label = str(pair[0]), str(pair[1])
        if true_label in index and pred_label in index:
            matrix[index[true_label]][index[pred_label]] += 1
    return matrix


def render_confusion_matrix(
    evaluation_log_path: Path | None = None,
    fixture: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render a class-wise confusion matrix from a log or a labelled fixture."""
    if fixture is not None:
        labels = [str(label) for label in fixture.get("labels", [])]
        pairs = list(fixture.get("pairs", []))
        if not labels or not pairs:
            return _result(
                "D14",
                EMPTY,
                "fixture must provide non-empty 'labels' and 'pairs'",
                REZA,
                ["fixture"],
                real_evaluation=False,
            )
        matrix = _matrix_from_pairs(labels, pairs)
        return _result(
            "D14",
            SAMPLE,
            "fixture-based confusion matrix; not a real evaluation render",
            REZA,
            ["fixture"],
            labels=labels,
            matrix=matrix,
            total=sum(sum(row) for row in matrix),
            real_evaluation=False,
        )

    path = evaluation_log_path or PROJECT_ROOT / "runs" / "eval" / "latest.jsonl"
    if not path.exists():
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
            "D14", MISSING, f"evaluation log unreadable: {exc}", ABBAS, [str(path)]
        )
    pairs: list[list[str]] = []
    labels: list[str] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            return _result(
                "D14",
                MISSING,
                "evaluation log line is not valid JSON",
                ABBAS,
                [str(path)],
                real_evaluation=False,
            )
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
    return _result(
        "D14",
        OK,
        "confusion matrix built from the real evaluation log",
        REZA,
        [str(path)],
        labels=labels,
        matrix=_matrix_from_pairs(labels, pairs),
        total=len(pairs),
        real_evaluation=True,
    )


def stage_uncertain_detections(
    detections: list[dict[str, Any]] | None = None,
    output_dir: Path | None = None,
    *,
    confidence_threshold: float = 0.35,
    fixture_label: str | None = None,
) -> dict[str, Any]:
    """Stage uncertain detections; never invent detections or a data directory."""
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
    if output_dir is None:
        return _result(
            "K.4",
            MISSING,
            "output_dir not provided; refusing to create the persistent "
            "data/active_learning directory without real detections",
            REZA,
            [str(target)],
            would_stage_dir=str(target),
            dir_created=False,
            staged_count=0,
            real_accumulation=False,
        )
    staged: list[dict[str, Any]] = []
    for position, detection in enumerate(detections):
        score = detection.get("confidence", detection.get("score"))
        if score is None:
            continue
        try:
            confidence = float(score)
        except (TypeError, ValueError):
            continue
        if confidence >= confidence_threshold:
            continue
        staged.append({**detection, "staged_index": position})

    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for detection in staged:
        name = f"candidate_{detection['staged_index']:05d}.json"
        target_file = output_dir / name
        target_file.write_text(
            json.dumps(detection, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        written.append(str(target_file))

    return _result(
        "K.4",
        SAMPLE,
        f"fixture-based staging ({fixture_label or 'unlabelled detections'}); "
        "not real candidate accumulation",
        REZA,
        written or [str(output_dir)],
        confidence_threshold=confidence_threshold,
        provided_count=len(detections),
        staged_count=len(staged),
        dir_created=True,
        real_accumulation=False,
    )


def run_all() -> dict[str, Any]:
    """Run every Reza-side Week 3 harness and aggregate the honest statuses."""
    results = {
        "D11": verify_split_manifest(),
        "D13": profile_inference(),
        "D14": render_confusion_matrix(),
        "K.4": stage_uncertain_detections(),
    }
    statuses = [result["status"] for result in results.values()]
    failed = [task for task, result in results.items() if result["status"] == BAD]
    return _result(
        "D15",
        BAD if failed else MISSING,
        f"Reza-side harnesses executed; {len(statuses)} results, "
        f"{len(failed)} failed, {statuses.count(MISSING)} blocked",
        REZA,
        [],
        results=results,
        blocked_count=statuses.count(MISSING) + statuses.count(EMPTY),
        failed_tasks=failed,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run one harness or all of them and print JSON to stdout."""
    parser = argparse.ArgumentParser(description="Week 3 Reza-side harnesses")
    parser.add_argument(
        "command",
        nargs="?",
        default="all",
        choices=("all", "d11", "d13", "d14", "k4"),
    )
    args = parser.parse_args(argv)
    dispatch: dict[str, Callable[[], dict[str, Any]]] = {
        "all": run_all,
        "d11": verify_split_manifest,
        "d13": profile_inference,
        "d14": render_confusion_matrix,
        "k4": stage_uncertain_detections,
    }
    payload = dispatch[args.command]()
    print(json.dumps(payload, indent=2, sort_keys=True))
    if args.command == "all":
        return 1 if payload["status"] == BAD else 0
    return 1 if payload["status"] == BAD else 0


if __name__ == "__main__":
    raise SystemExit(main())
