# D36 Plan (Week 8 — Gate 8, Reza)

## Source of Truth

Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

## D36 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| Live video WebSocket stream | Reza | TODO | `frontend/src/components/LiveVideoStream.tsx` + `backend/routers/video_stream.py` | Component renders; WebSocket connects; video displays smoothly at 25+ FPS |

## Mode A: Plan & FAR (D36)

### FAR — File Addition Request for `frontend/src/components/LiveVideoStream.tsx`

1. **Path:** `frontend/src/components/LiveVideoStream.tsx`
2. **Purpose:** React component that connects via WebSocket to the backend video stream endpoint and renders a live video feed from the PyBullet simulation. Displays incoming JPEG frames as a continuous video stream with connection state handling.
3. **Negative justification:** No `frontend/` directory or `LiveVideoStream` component exists anywhere in the repo. The project currently contains only a FastAPI backend (`backend/`) with no React frontend.
4. **Expected lifetime & cleanup:** Permanent project file; no cleanup planned.
5. **Risk analysis:** Medium — introduces a new frontend directory and React component; requires WebSocket connection management, JPEG frame rendering, reconnection logic, and error/UI states; relies only on standard browser WebSocket and DOM APIs.

### FAR — File Addition Request for `backend/routers/video_stream.py`

1. **Path:** `backend/routers/video_stream.py`
2. **Purpose:** FastAPI WebSocket endpoint that streams JPEG frames from the PyBullet simulation at 25+ FPS to connected clients. Captures simulation frames, encodes them as JPEG, and pushes them over WebSocket to any connected LiveVideoStream client.
3. **Negative justification:** No `video_stream.py` exists in `backend/routers`. Existing routers (`events.py`, `classes.py`) handle REST/DB queries but not WebSocket video streaming or continuous frame push.
4. **Expected lifetime & cleanup:** Permanent project file; no cleanup planned.
5. **Risk analysis:** Medium — WebSocket endpoint with continuous frame streaming; requires thread-safe frame capture from PyBullet, backpressure/flow control for slow clients, and clean disconnect handling; no system changes or external dependencies beyond FastAPI/WebSocket.

### Execution Steps

1. Create `frontend/src/components/LiveVideoStream.tsx`:
   - React component that opens a WebSocket to the backend video stream endpoint
   - Renders incoming JPEG frames as a live video feed (img element driven by blob/data URLs)
   - Handles connection, reconnection, and error/disconnected UI states
   - Targets 25+ FPS display
2. Create `backend/routers/video_stream.py`:
   - FastAPI WebSocket endpoint streaming JPEG frames from the PyBullet simulation
   - Push frames at 25+ FPS to connected clients
   - Support multiple simultaneous clients and clean disconnect handling
3. Register `video_stream` router in the FastAPI application
4. Validate WebSocket connects and video displays smoothly
5. Generate D36 Evidence Report following Appendix F structure
