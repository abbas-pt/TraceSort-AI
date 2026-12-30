# Implementation Plan: Task D33 - Clutter and Tangle Spawner

**Branch**: `025-d33-clutter-tangle-spawner` | **Date**: 2026-12-26 | **Spec**: [spec.md](./spec.md)

## Summary

Implement `simulation/clutter_spawner.py` to spawn D32 waste items onto the conveyor zone in headless PyBullet (`p.DIRECT`), generating deterministic seeded clutter with isolated control items and overlapping/touching waste-item pairs. Emit structured spawn metadata and overlap/pair tags for Reza's D33 annotation parser and D34 IoU rejector. Add `tests/test_d33_clutter_spawner.py` and generate `simulation/reports/d33_clutter_spawner_report.md`. Strictly reuse `simulation/waste_items.py` without modifying any protected modules.

## Technical Context

- **Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)
- **Dependencies**: Standard library + `pybullet` + `simulation.waste_items` (read-only).
- **Constraints**: Do not modify D26-D32 files/reports (specifically `simulation/waste_items.py` is read-only!), no git commit/push, headless PyBullet (`p.DIRECT`), zero budget.
