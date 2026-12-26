import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from backend.services.oee import compute_oee

r = compute_oee(300, 270, 3600, 600, design_rate=0.1)
print(r)
assert r["availability"] == 0.8333, r
assert r["performance"] == 1.0, r
assert r["quality"] == 0.9, r
assert r["oee"] == 0.75, r

try:
    compute_oee(300, 270, 3600, 600)
    raise SystemExit("FAIL design_rate must be required")
except TypeError:
    print("ok design_rate is required")

zero = compute_oee(0, 0, 3600, 0, design_rate=0.1)
assert zero["quality"] == 0.0, zero
assert zero["performance"] == 0.0, zero

try:
    compute_oee(300, 270, 3600, 600, design_rate=0.0)
    raise SystemExit("FAIL design_rate 0 must raise ValueError")
except ValueError:
    print("ok design_rate 0 rejected")

try:
    compute_oee(300, 270, 3600, 3600, design_rate=0.1)["availability"] == 0.0
    print("ok full downtime gives availability 0.0")
except ValueError as e:
    print("full downtime raises:", e)

print("ALL OEE CHECKS PASSED")
