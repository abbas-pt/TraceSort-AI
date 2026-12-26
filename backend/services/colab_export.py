"""D41-D45 Colab Fine-Tuning Export Package (Reza, Supplemental K.4).

Exports active-learning candidates to a zip bundle with manifest.json and
optionally copies to a Google Drive directory.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path
from typing import Any


def export_batch(
    candidates_dir: str,
    out_dir: str,
    drive_dir: str | None = None,
) -> dict:
    """Export candidate batch to a zip bundle plus manifest.json.

    Args:
        candidates_dir: Directory containing candidate frames and manifest.
        out_dir: Output directory for the bundle.
        drive_dir: Optional Google Drive directory to copy the bundle to.

    Returns:
        Dict with ``bundle_path``, ``manifest`` and ``drive_copied`` keys.
    """
    src = Path(candidates_dir)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    bundle_path = out / "export_bundle.zip"
    manifest_path = src / "manifest.json"
    manifest: dict[str, Any] = {}
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    with zipfile.ZipFile(bundle_path, "w", zipfile.ZIP_DEFLATED) as zf:
        if manifest_path.exists():
            zf.write(manifest_path, arcname="manifest.json")
        for f in src.iterdir():
            if f.is_file() and f.name != "manifest.json":
                zf.write(f, arcname=f.name)

    drive_copied = False
    if drive_dir:
        dst = Path(drive_dir)
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(bundle_path, dst / bundle_path.name)
        drive_copied = True

    return {
        "bundle_path": str(bundle_path),
        "manifest": manifest,
        "drive_copied": drive_copied,
    }
