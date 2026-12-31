"""
Robot Joint-State Stream & WebSocket Integration (D36)
Streams live PyBullet joint angles/states at 30 Hz over WebSockets (127.0.0.1).
"""

import base64
import hashlib
import json
import socket
import struct
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import pybullet as p


class JointStreamServer:
    """
    WebSocket telemetry server streaming robot joint states at ~30 Hz (1/30 s cadence)
    to connected clients (Reza's UI and RFTwin 3D scene) over 127.0.0.1.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        robot_id: Optional[int] = None,
        target_hz: float = 30.0,
    ) -> None:
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError(f"Non-loopback bind host '{host}' is forbidden for security compliance.")
        self.host = host
        self.port = port
        self.robot_id = robot_id
        self.target_hz = target_hz
        self._interval = 1.0 / target_hz

        self._server_socket: Optional[socket.socket] = None
        self._clients: List[socket.socket] = []
        self._clients_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._seq = 0
        self._last_snapshot: Dict[str, Any] = {}
        self._snapshot_lock = threading.Lock()
        self._started = False

    @property
    def address(self) -> Tuple[str, int]:
        if self._server_socket is None:
            raise RuntimeError("JointStreamServer is not started.")
        host, port = self._server_socket.getsockname()[:2]
        return host, port

    def start(self) -> "JointStreamServer":
        if self._started:
            return self

        import sys
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform == "win32":
            try:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        else:
            try:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            except OSError:
                pass

        server.bind((self.host, self.port))
        server.listen(16)
        server.settimeout(0.2)
        self._server_socket = server

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="tracesort-joint-stream", daemon=True)
        self._thread.start()
        self._started = True
        return self
    def get_snapshot(self) -> Dict[str, Any]:
        """Extract current joint states from PyBullet and construct the schema v3.1 telemetry snapshot."""
        self._seq += 1
        now_monotonic = time.monotonic()
        now_utc = time.time()

        joint_states: List[Dict[str, Any]] = []
        ee_pos = [0.0, 0.0, 0.0]
        ee_link_name = "tool0"

        r_id = self._robot_id_to_query()
        if r_id is not None and p.isConnected():
            try:
                num_joints = p.getNumJoints(r_id)
                for i in range(num_joints):
                    info = p.getJointInfo(r_id, i)
                    j_name = info[1].decode("utf-8") if isinstance(info[1], bytes) else str(info[1])
                    state = p.getJointState(r_id, i)
                    pos = float(state[0])
                    vel = float(state[1]) if len(state) > 1 else 0.0
                    joint_states.append({
                        "joint_index": i,
                        "joint_name": j_name,
                        "position_rad": pos,
                        "velocity_rad_s": vel,
                    })
                if num_joints > 0:
                    link_state = p.getLinkState(r_id, num_joints - 1)
                    ee_pos = [float(c) for c in link_state[4]]
            except p.error:
                pass

        if not joint_states:
            for i in range(6):
                joint_states.append({
                    "joint_index": i,
                    "joint_name": f"joint_{i+1}",
                    "position_rad": 0.0,
                    "velocity_rad_s": 0.0,
                })

        payload = {
            "schema_version": "3.1",
            "seq": self._seq,
            "timestamp": now_utc,
            "monotonic_time": now_monotonic,
            "target_hz": self.target_hz,
            "joint_states": joint_states,
            "end_effector_link": ee_link_name,
            "end_effector_position_m": ee_pos,
        }

        with self._snapshot_lock:
            self._last_snapshot = payload
        return payload

    def _robot_id_to_query(self) -> Optional[int]:
        if self.robot_id is not None:
            return self.robot_id
        if not p.isConnected():
            return None
        for i in range(p.getNumBodies()):
            try:
                if p.getNumJoints(i) >= 6:
                    return i
            except p.error:
                continue
        try:
            if p.getNumBodies() > 0:
                return 0
        except p.error:
            pass
        return None

    def serialize_snapshot(self, snapshot: Optional[Dict[str, Any]] = None) -> str:
        snap = snapshot if snapshot is not None else self.get_snapshot()
        return json.dumps(snap, separators=(",", ":"), allow_nan=False)

    def _run_loop(self) -> None:
        assert self._server_socket is not None
        next_tick = time.monotonic()
        while not self._stop_event.is_set():
            next_tick += self._interval
            try:
                client, addr = self._server_socket.accept()
                client.settimeout(0.5)
                threading.Thread(target=self._handle_client_handshake, args=(client,), daemon=True).start()
            except socket.timeout:
                pass
            except OSError:
                break

            snapshot = self.get_snapshot()
            frame_bytes = self._encode_ws_text_frame(json.dumps(snapshot, separators=(",", ":"), allow_nan=False))

            with self._clients_lock:
                active_clients = []
                for client in self._clients:
                    try:
                        client.sendall(frame_bytes)
                        active_clients.append(client)
                    except OSError:
                        try:
                            client.close()
                        except OSError:
                            pass
                self._clients = active_clients

            sleep_duration = next_tick - time.monotonic()
            if sleep_duration > 0:
                time.sleep(sleep_duration)
            else:
                next_tick = time.monotonic()

    def _handle_client_handshake(self, client: socket.socket) -> None:
        try:
            request_data = client.recv(4096)
            if not request_data:
                client.close()
                return

            req_text = request_data.decode("utf-8", errors="ignore")
            ws_key = None
            origin_valid = True
            for line in req_text.split("\r\n"):
                if line.lower().startswith("sec-websocket-key:"):
                    ws_key = line.split(":", 1)[1].strip()
                elif line.lower().startswith("origin:"):
                    origin_val = line.split(":", 1)[1].strip().lower()
                    # Validate origin header against loopback / local allowlist
                    if not any(lo in origin_val for lo in ("127.0.0.1", "localhost", "::1", "null", "file://")):
                        origin_valid = False

            if not ws_key or not origin_valid:
                client.close()
                return

            guid = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            accept_raw = hashlib.sha1((ws_key + guid).encode("utf-8")).digest()
            accept_key = base64.b64encode(accept_raw).decode("utf-8")

            response = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept_key}\r\n\r\n"
            )
            client.sendall(response.encode("utf-8"))
            client.settimeout(0.1)

            with self._clients_lock:
                self._clients.append(client)
        except Exception:
            try:
                client.close()
            except OSError:
                pass

    def _encode_ws_text_frame(self, text: str) -> bytes:
        payload = text.encode("utf-8")
        length = len(payload)
        frame = bytearray()
        frame.append(0x81)

        if length <= 125:
            frame.append(length)
        elif length <= 65535:
            frame.append(126)
            frame.extend(struct.pack(">H", length))
        else:
            frame.append(127)
            frame.extend(struct.pack(">Q", length))

        frame.extend(payload)
        return bytes(frame)


    def stop(self) -> None:
        if not self._started:
            return
        self._stop_event.set()
        if self._server_socket:
            try:
                self._server_socket.close()
            except OSError:
                pass
        with self._clients_lock:
            for client in self._clients:
                try:
                    client.close()
                except OSError:
                    pass
            self._clients.clear()

        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
        self._started = False
