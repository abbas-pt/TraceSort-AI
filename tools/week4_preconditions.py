"""Verify whether Week 4 prerequisites from Abbas are satisfied.
Returns PASS only when ALL conditions are met. Used by CI and conftest.
"""

import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = PROJECT_ROOT / "models" / "yolo11n_obb_v34" / "best.pt"
EVAL_REPORT = PROJECT_ROOT / "data" / "abbas_handoff" / "d20_gate4_report.md"
IK_MODULE = PROJECT_ROOT / "simulation" / "kinematics" / "dls_ik_solver.py"
WORKSPACE_MAP = PROJECT_ROOT / "data" / "abbas_handoff" / "workspace_reachability.json"


def check_model_exists() -> tuple[bool, str]:
    if MODEL_PATH.exists() and MODEL_PATH.stat().st_size > 0:
        return True, f"Model present: {MODEL_PATH}"
    return False, f"Model MISSING: {MODEL_PATH}"


def check_eval_threshold_met() -> tuple[bool, str]:
    if not EVAL_REPORT.exists():
        return False, f"Evaluation report MISSING: {EVAL_REPORT}"
    content = EVAL_REPORT.read_text(encoding="utf-8")
    match = re.search(r"Final\s+mAP@0\.5[:\s]*([\d.]+)%", content)
    if match:
        val = float(match.group(1))
        if val >= 82.0:
            return True, f"Final mAP@0.5 = {val}% >= 82%"
        return False, f"Final mAP@0.5 = {val}% < 82% threshold"
    return False, "Could not parse final mAP from evaluation report"


def verify_all() -> dict[str, tuple[bool, str]]:
    return {
        "model_exists": check_model_exists(),
        "eval_threshold": check_eval_threshold_met(),
    }


if __name__ == "__main__":
    results = verify_all()
    all_pass = all(ok for ok, _ in results.values())
    for name, (ok, msg) in results.items():
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {msg}")
    print(
        f"\nOVERALL: {'GREEN — Week 4 may activate' if all_pass else 'RED — Still blocked'}"
    )
