# Quickstart: Task D31 - Suction Compliance Model

**Feature**: `023-d31-suction-compliance` | **Date**: 2026-12-25

Everything is deterministic and offline. Run all commands from the repository root (`C:\Users\hp\Desktop\TraceSortAI`) with the local virtual environment (`D:\TraceSort-Data\.venv`).

## 1. Run the D31 test module

```powershell
python -m pytest tests/test_d31_suction_compliance.py -q
```

Expected: every test passes (0 failures, 0 skips). The module covers surface-quality telemetry, flatness/tilt gating, slip triggers, determinism, the live PyBullet constraint path through the D08 `SuctionGripper` and the documented edge cases.

## 2. Run the compliance probe by hand

```powershell
python -c "from simulation.suction_compliance import run_compliance_probe; r = run_compliance_probe(); print(r.verdict); print(r.payload.telemetry_sha256); print(r.payload.summary.to_dict())"
```

Expected: `PASS`, a 64-character SHA-256 digest and a summary with `record_count > 0`, `attachments_anchored > 0` and `flatness_rejections >= 1`, `tilt_rejections >= 1`.

## 3. Regenerate the evidence artifacts

```powershell
python -c "from simulation.suction_compliance import run_compliance_probe, write_compliance_json, write_compliance_report; r = run_compliance_probe(); print(write_compliance_json(result=r)); print(write_compliance_report(result=r, json_path='runs/suction/d31_suction_compliance.json', pytest_pass_count=N, pytest_total=N))"
```

Replace `N` with the exact pass/total count from step 1. The JSON artifact (`runs/suction/d31_suction_compliance.json`) is git-ignored; the Markdown report (`simulation/reports/d31_suction_compliance_report.md`) is tracked.

## 4. Drive the model with the real D08 gripper

```python
import random
import pybullet as bullet
from simulation.sim_gripper import GripperConfig, SurfaceQualityInput, SuctionGripper
from simulation.suction_compliance import SuctionComplianceModel

client = bullet.connect(bullet.DIRECT)
tool = bullet.createMultiBody(baseMass=0, basePosition=(0, 0, 0), physicsClientId=client)
shape = bullet.createCollisionShape(bullet.GEOM_BOX, halfExtents=(0.03, 0.03, 0.03), physicsClientId=client)
item = bullet.createMultiBody(baseMass=0.2, baseCollisionShapeIndex=shape, basePosition=(0.2, 0, 0), physicsClientId=client)

gripper = SuctionGripper(client, tool, -1, rng=random.Random(7))
model = SuctionComplianceModel(gripper, rng=random.Random(11))

result = model.attempt_attach(item, SurfaceQualityInput(1.0, 0.0), sim_time_s=0.0)
assert result.attached and result.constraint_anchored
assert bullet.getNumConstraints(physicsClientId=client) == 1

model.release()
assert bullet.getNumConstraints(physicsClientId=client) == 0
bullet.disconnect(physicsClientId=client)
```

## 5. Read the telemetry payload

```python
payload = model.payload()
print(payload.schema_version, len(payload.records), payload.telemetry_sha256)
for row in payload.to_dict()["records"]:
    print(row["sequence"], row["event"], row["gate_reason"], row["C_flat"], row["C_tilt"])
```

The record key order in `payload.to_dict()["records"][0]` is the fixed schema `1.0` order documented in `data-model.md`; that dict stream is the D31 DB-log handoff to Reza.

## 6. Verify the protected files are untouched

```powershell
git status --short -- simulation/sim_gripper.py simulation/paths.py simulation/robot_daemon.py simulation/train_obb.py d13_yolo11_obb_colab.ipynb
```

Expected: no output (no modification). `git commit` / `git push` are intentionally not run in D31 - all Week 7 work is pushed together after D35.
