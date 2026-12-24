# TraceSort Reports Structure

## Folder Convention

- Reports are organized into `week1` through `week10`.
- Week assignment: `week = ceil(day / 5)`.
- Phases:
  - `week1`..`week2` = Phase 1
  - `week3`..`week4` = Phase 2
  - `week5`..`week6` = Phase 3
  - `week7`..`week8` = Phase 4
  - `week9`..`week10` = Phase 5

## File Naming

- Day reports: `Dnn_PLAN.md`, `Dnn_EVIDENCE_REPORT.md`, `Dnn_<artifact>.<ext>` (two-digit day, uppercase `D`).
- Gate reports: `gate<N>_report.md`.
- Execution logs: `execution_logs/`.

## Rules

- Never delete a report.
- Missing days are listed as `offen` in `INDEX.md`, not filled with placeholder `_PLAN` or `_EVIDENCE_REPORT` files.
- Do not fabricate report content.

## Sonderfalle

- `D30_SECURITY_SIGNOFF.md`: signed security document referenced by the roadmap; kept under its original name in `week6/`.
