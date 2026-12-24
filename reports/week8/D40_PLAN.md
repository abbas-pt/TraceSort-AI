# D40 Plan (Week 8 — Gate 8, Reza)

## Source of Truth

Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

## D40 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| Operator console demo | Reza | TODO | `frontend/src/pages/OperatorConsole.tsx` | All components render; navigation works; live monitoring functional |

## Mode A: Plan & FAR (D40)

### FAR — File Addition Request for `frontend/src/pages/OperatorConsole.tsx`

1. **Path:** `frontend/src/pages/OperatorConsole.tsx`
2. **Purpose:** Main operator dashboard page that integrates all Week 8 components into a single live monitoring UI. Layout: LiveVideoStream (top-left), OEE metrics display (top-right), BatchEvaluator panel (middle), EmergencyStop button (bottom-right, always visible), and a System status bar showing connection state, active tracks, and queue depth. Uses a responsive grid layout.
3. **Negative justification:** No `frontend/src/pages/` directory exists anywhere in the repo. No `OperatorConsole` component exists. The frontend currently contains only `App.tsx` (default Vite template) and components under `frontend/src/components/` (LiveVideoStream, EmergencyStop). No integrated operator dashboard page exists.
4. **Expected lifetime & cleanup:** Permanent project file; no cleanup planned.
5. **Risk analysis:** Medium — React page component integrating multiple sub-components (LiveVideoStream WebSocket, EmergencyStop WebSocket, OEE metrics from backend, BatchEvaluator REST API); requires concurrent WebSocket connections, REST API polling, responsive CSS grid layout, and error/loading states for each sub-component; relies only on standard browser WebSocket, fetch, and DOM APIs plus React 19.

### Execution Steps

1. Create `frontend/src/pages/` directory.
2. Create `frontend/src/pages/OperatorConsole.tsx`:
   - Import LiveVideoStream, EmergencyStop components
   - Create OEE metrics display panel (consumes OEE data from backend)
   - Create BatchEvaluator panel (calls `/api/batch/run`, `/api/batch/status/{batch_id}`, `/api/batch/results/{batch_id}`, `/api/batch/history`)
   - Create System status bar (connection state, active tracks, queue depth)
   - Responsive grid layout: LiveVideoStream top-left, OEE top-right, BatchEvaluator middle, EmergencyStop bottom-right (always visible), status bar spanning bottom
   - All components render correctly; navigation works; live monitoring functional
3. Integrate `OperatorConsole` into `frontend/src/App.tsx` (replace or add to default Vite template)
4. Validate all components render; live monitoring functional
5. Generate D40 Evidence Report following Appendix F structure
