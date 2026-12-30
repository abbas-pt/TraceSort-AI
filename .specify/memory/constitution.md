<!--
Sync Impact Report
==================
Previous version: 1.1.0
New version: 1.2.0
Version rationale: minor governance update adding mandatory D11-D50 task routing and weekly reporting rules.
Changed: made the v3.4 Markdown roadmap the sole authority for Abbas's project scope and execution.
Added: explicit rule that all prior roadmap PDFs are deprecated and must be ignored.
Added: binding D11-D50 task-routing and automatic weekly-summary reporting protocol.
Removed: none.
Ratification date: 2026-12-08; amendment date: 2026-12-09.
Extensions: .specify/extensions.yml is absent; no extension-specific constitution sections apply.
Source: tracesort_ai_abbas_coding_agent_roadmap_v3_4.md only.
-->

# TraceSort AI Project Constitution

## Core Principles

### I. Zero-Budget Execution
Keep incremental project spending at **$0.00**. Run simulations on local laptops and use only the free Google Colab T4 option specified by the roadmap for model training.

### II. PyBullet Owns All Physics
Implement all robot, conveyor, contact, and environment physics in PyBullet. The RFTwin/React Three Fiber scene is a read-only visualization fed by WebSocket telemetry; it does not simulate physics.

### III. Two-Arm Scope Only
The active scope contains exactly the primary UR5 picking arm and the secondary 6-DoF bin-emptying arm. Never build code or assets for a second picking arm or a third arm.

### IV. Keep Heavy Data on the HDD
Use the 128 GB SSD only for the operating system, Git, Python interpreter, and lightweight source code. Keep the virtual environment, datasets, checkpoints, videos, and external RFTwin clone on the 932 GB HDD, following the roadmap's designated `D:\TraceSort-Data` layout.

### V. Pytest for Every Code Task
For every code task, create or update a test under `tests/` and verify it passes before considering that task complete. Follow the roadmap's task acceptance criteria and weekly gates.

## Additional Technical Constraints

- Preserve the roadmap's single SQLite database, managed by Reza's FastAPI backend; do not introduce another database.
- Keep simulation communication and visualization transport distinct: the D09 IPC bridge carries JSON commands and receipts, while the D36 WebSocket streams joint telemetry at 30 Hz.
- Keep the RFTwin reference clone outside the main repository and on the HDD. Heavy datasets, model weights, media, virtual environments, secrets, and caches must follow the roadmap's `.gitignore` requirements.
- Use v3.4's operational routing: Stream 1 Rigid Plastic → Bin 1; Stream 2 Soft Plastic → Bin 2; Stream 3 Cardboard/Paper → Bin 3; Stream 4 Metal → Bin 4; Stream 0 Residue → no sorting bin. Broken glass routes to residue, and confidence below `0.55` bypasses actuation.

## Development Workflow and Scope

- Implement only the requested Abbas day deliverable and its acceptance criteria. Do not advance to later roadmap days unless requested.
- At the end of each roadmap week, verify that week's gate before moving on.
- Coordinate with Reza only at the roadmap's named synchronization points and through the specified interfaces. Do not take over or refactor Reza's backend/database work.
- Treat roadmap items marked as open engineering items as unresolved until their stated evidence or verification is recorded; do not assume they are complete.

## Governance

`tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` is the **sole authoritative specification** for Abbas's project scope, constraints, and execution criteria. All prior roadmap PDFs, including any PDF from which this Markdown was derived, are deprecated and **must be ignored**; they must not be used to resolve conflicts or guide implementation. Abbas's implementation work must follow this Markdown's day-level acceptance criteria and explicit exclusions, including the prohibition on a second picking arm. Reza remains the owner of the FastAPI backend and single SQLite database; collaboration is limited to the contracts, synchronization points, and joint gates specified in this Markdown.

## Agent Execution & Reporting Protocol

These binding rules apply to all remaining daily tasks D11–D50. They implement the roadmap's Agent Execution & Reporting Protocol and must be followed alongside the core principles above.

### Automatic Weekly Summary Generation Rule

Upon completing and verifying a week's final task (D05, D10, D15, D20, D25, D30, D35, D40, D45, or D50), automatically create `simulation/reports/week_XX_summary.md` before concluding the turn. Use a zero-padded week number for `XX` (for example, `week_03_summary.md`). Each summary must have four concise sections: **Completed Deliverables** for that week; **Exact pytest Pass Count** from the verification run; **Contracts/Artifacts Ready for Handoff to Reza** for that week's Gate, clearly distinguishing readiness from any handoff or integration not verified; and **Open Boundaries Deferred to Subsequent Weeks**.

### Daily Task Execution Routing Rule (Spec Kit vs. Direct Implementation)

When instructed to start or execute Dxx, select the assigned workflow automatically without asking the user.

**Track A — Full 4-Step Spec Kit Lifecycle**: `$speckit-specify` → `$speckit-plan` → `$speckit-tasks` → `$speckit-implement` plus `pytest`. Mandatory for new core subsystems and algorithms: **D11, D12, D13, D16, D17, D18, D19, D21, D22, D23, D26, D27, D28, D29, D31, D32, D33, D35, D36, D37, D38, D39, and D47**.

**Track B — Direct Implementation & Validation**: direct implementation of the requested code/tests or documentation plus `pytest`, without generating Spec Kit artifacts. Mandatory for benchmarks, stress tests, tuning, documentation, and weekly integration Gate days: **D14, D15, D20, D24, D25, D30, D34, D40, D41, D42, D43, D44, D45, D46, D48, D49, and D50**.

**Version**: 1.2.0 | **Ratified**: 2026-12-08 | **Last Amended**: 2026-12-09
