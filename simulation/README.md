# TraceSort AI PyBullet simulation

This first simulation milestone provides a 1.8 m by 0.5 m conveyor, one test
waste item, four open-top sorting bins, and the official six-joint UR5 model.
The conveyor geometry is loaded
from `simulation/assets/conveyor.urdf`. The belt carries the item at the
configured speed when it is in contact with the belt. Sorting logic and
grasping are later milestones.

The UR5 source commit and conversion record are in `assets/ur5_source.txt`.
The source meshes and generated URDF are kept under `assets/ur5/`.
Gate 2 robot and conveyor verification results are recorded in
`reports/gate2_d06_d07.md`.

Run from the repository root using its virtual environment:

```powershell
.\tracesortai\Scripts\python.exe -m simulation.run
```

Run a bounded headless simulation:

```powershell
.\tracesortai\Scripts\python.exe -m simulation.run --headless --seconds 5
```

Set the belt speed in metres per second with `--belt-speed`. Accepted values
are 0.1 to 0.5 m/s, matching the roadmap. The default is 0.25 m/s.
