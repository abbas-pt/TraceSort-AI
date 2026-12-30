"""Portable filesystem locations for TraceSort datasets, weights and run logs.

The roadmap keeps every heavy artifact (TACO datasets, YOLO checkpoints, JSONL
telemetry) on an external data volume. Point `TRACESORT_DATA_DIR` at that
volume -- for example `D:\\TraceSort-Data` -- to reproduce the documented HDD
layout. When the variable is unset (or empty) every helper falls back to the
repository root, so a fresh clone runs without any extra configuration:

>>> data_path("runs", "gate5")          # doctest: +SKIP
PosixPath('/repo/runs/gate5')            # or C:\\repo\\runs\\gate5 on Windows

`<repo>/.env` is read once at import time when the variable is not already
exported, which keeps `python run_sim.py ...` identical on every machine.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Final

__all__ = [
    "DATA_DIR_ENV_VAR",
    "REPO_ROOT",
    "DEFAULT_DATA_YAML",
    "DEFAULT_PROJECT_RUNS",
    "DEFAULT_MODEL_EXPORT",
    "data_path",
    "data_root",
]

#: Repository root (this module lives in `<repo>/simulation/paths.py`).
REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent

#: Environment variable selecting the external data volume.
DATA_DIR_ENV_VAR: Final[str] = "TRACESORT_DATA_DIR"


def _load_dotenv() -> None:
    """Populate `TRACESORT_DATA_DIR` from `<repo>/.env` when it is unset."""
    if os.environ.get(DATA_DIR_ENV_VAR, "").strip():
        return
    try:
        lines = (REPO_ROOT / ".env").read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _separator, value = stripped.partition("=")
        if key.strip() != DATA_DIR_ENV_VAR:
            continue
        candidate = value.strip().strip("\"'")
        if candidate:
            os.environ[DATA_DIR_ENV_VAR] = candidate
        return


_load_dotenv()


def data_root() -> Path:
    """Return the data volume root (`TRACESORT_DATA_DIR` or the repository)."""
    configured = os.environ.get(DATA_DIR_ENV_VAR, "").strip()
    if configured:
        return Path(configured).expanduser()
    return REPO_ROOT


def data_path(*parts: str | Path) -> Path:
    """Join `parts` onto :func:`data_root` for a portable artifact path."""
    root = data_root()
    return root.joinpath(*parts) if parts else root


#: Default path to the TACO OBB data.yaml file.
DEFAULT_DATA_YAML: Final[Path] = data_path("datasets", "taco_v34", "obb", "data.yaml")

#: Default path to the OBB project runs directory.
DEFAULT_PROJECT_RUNS: Final[Path] = data_path("runs", "w6_obb_retrain")

#: Default path to the YOLO checkpoint export directory.
DEFAULT_MODEL_EXPORT: Final[Path] = data_path("models", "yolo26s_obb_v34")
