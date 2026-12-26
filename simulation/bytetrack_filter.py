"""ByteTrack two-stage association filter for metric conveyor tracking (Task D23).

This module implements the D23 multi-object state filter that converts per-frame
oriented-box (OBB) detections into persistent metric conveyor tracks:

* detections are split into a high-confidence bucket (``conf >= tau_high``) and a
  low-confidence bucket (``tau_low <= conf < tau_high``);
* stage 1 associates predicted tracks with high-confidence detections, stage 2
  re-associates the remaining tracks with low-confidence detections so partially
  occluded or motion-blurred items keep their integer ``track_id``;
* every OBB is projected into metric conveyor coordinates ``(X_B, Y_B)`` through the
  D21 :class:`~simulation.rgbd_calibration.PlanarHomographyCalibration`, and each
  coordinate is smoothed by an independent constant-velocity Kalman filter whose
  velocity estimate is anchored near the nominal belt speed ``v_b = 0.25 m/s``;
* tracks follow the ByteTrack lifecycle (``NEW`` -> ``TRACKED`` -> ``LOST`` ->
  ``REMOVED``) and are retired once they exceed ``max_time_lost`` frames without a
  measurement or cross the conveyor discharge boundary ``X_B > 0.90 m``;
* the emitted :class:`TrackedObjectState` records are deterministic,
  JSON-serializable and carry every field D24 and the schema v3.1 event bus need.

The module is pure perception/geometry: it never imports PyBullet, never touches a
database and never edits a D01-D22 module (all of them are consumed read-only).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

import numpy as np

from simulation.rgbd_calibration import PlanarHomographyCalibration

#: Default high-confidence threshold ``tau_high`` (ByteTrack stage 1).
DEFAULT_TAU_HIGH = 0.50
#: Default low-confidence threshold ``tau_low`` (ByteTrack stage 2 floor).
DEFAULT_TAU_LOW = 0.15
#: Frames an unmatched track survives in ``LOST`` before it is ``REMOVED``.
DEFAULT_MAX_TIME_LOST = 30
#: Nominal belt speed ``v_b`` used as the conveyor-axis velocity anchor.
NOMINAL_BELT_SPEED_MPS = 0.25
#: Conveyor discharge boundary: a track beyond this ``X_B`` leaves the belt.
DISCHARGE_BOUNDARY_M = 0.90
#: Association gate for stage 1 (metres in the belt frame).
STAGE1_GATING_M = 0.35
#: Association gate for stage 2 low-confidence recovery (metres).
STAGE2_GATING_M = 0.25

# Kalman tuning: process noise on position/velocity and measurement noise on (X, Y).
_POSITION_PROCESS_NOISE = 2.5e-4
_VELOCITY_PROCESS_NOISE = 1.0e-2
_MEASUREMENT_NOISE = 1.0e-3
#: Weight of the belt-speed prior applied to ``v_x`` on every prediction step.
_BELT_SPEED_PRIOR_WEIGHT = 0.05


@dataclass(frozen=True)
class TrackedObjectState:
    """Deterministic, JSON-serializable tracked-object state (schema v3.1 ready)."""

    track_id: int
    class_id: int
    operational_stream: int
    confidence: float
    position_mm: dict[str, float]
    velocity_mps: dict[str, float]
    obb_theta_rad: float
    track_age_frames: int
    hits: int
    time_since_update_frames: int
    state: str
    grasp_descriptor: Optional[dict[str, Any]] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_id": int(self.track_id),
            "class_id": int(self.class_id),
            "operational_stream": int(self.operational_stream),
            "confidence": float(self.confidence),
            "position_mm": {
                "x": float(self.position_mm["x"]),
                "y": float(self.position_mm["y"]),
                "z": float(self.position_mm["z"]),
            },
            "velocity_mps": {
                "vx": float(self.velocity_mps["vx"]),
                "vy": float(self.velocity_mps["vy"]),
            },
            "obb_theta_rad": float(self.obb_theta_rad),
            "track_age_frames": int(self.track_age_frames),
            "hits": int(self.hits),
            "time_since_update_frames": int(self.time_since_update_frames),
            "state": str(self.state),
            "grasp_descriptor": self.grasp_descriptor,
        }


@dataclass
class _Tracklet:
    """Internal mutable track state (metric belt frame + separable 1-D Kalman)."""

    track_id: int
    class_id: int
    operational_stream: int
    confidence: float
    x_b: float
    y_b: float
    v_x: float
    v_y: float
    var_x: list[float]  # [p00, p01, p11] for (X_B, v_x)
    var_y: list[float]  # [p00, p01, p11] for (Y_B, v_y)
    track_age_frames: int
    hits: int
    time_since_update_frames: int
    state: str
    obb_theta_rad: float
    z_m: float
    grasp_descriptor: Optional[dict[str, Any]] = None
    corners_px: np.ndarray = field(
        default_factory=lambda: np.zeros((4, 2), dtype=float)
    )


def _kalman_predict_axis(
    position: float,
    velocity: float,
    covariance: list[float],
    dt: float,
    speed_prior: float,
) -> tuple[float, float, list[float]]:
    """Predict one axis of the constant-velocity Kalman filter."""
    position += velocity * dt
    p00, p01, p11 = covariance
    new_p00 = p00 + dt * (2.0 * p01 + dt * p11) + _POSITION_PROCESS_NOISE
    new_p01 = p01 + dt * p11
    new_p11 = p11 + _VELOCITY_PROCESS_NOISE
    velocity += _BELT_SPEED_PRIOR_WEIGHT * (speed_prior - velocity)
    return position, velocity, [new_p00, new_p01, new_p11]


def _kalman_update_axis(
    position: float,
    velocity: float,
    covariance: list[float],
    measurement: float,
) -> tuple[float, float, list[float]]:
    """Correct one axis with a scalar position measurement."""
    p00, p01, p11 = covariance
    innovation_variance = p00 + _MEASUREMENT_NOISE
    if innovation_variance <= 0.0:
        return position, velocity, covariance
    gain_position = p00 / innovation_variance
    gain_velocity = p01 / innovation_variance
    innovation = measurement - position
    position += gain_position * innovation
    velocity += gain_velocity * innovation
    new_p00 = (1.0 - gain_position) * p00
    new_p01 = (1.0 - gain_position) * p01
    new_p11 = p11 - gain_velocity * p01
    return position, velocity, [new_p00, new_p01, new_p11]


class ByteTrackConveyorTracker:
    """Two-stage ByteTrack tracker in metric conveyor coordinates."""

    def __init__(
        self,
        homography_calibration: PlanarHomographyCalibration,
        tau_high: float = DEFAULT_TAU_HIGH,
        tau_low: float = DEFAULT_TAU_LOW,
        max_time_lost: int = DEFAULT_MAX_TIME_LOST,
        nominal_belt_speed_mps: float = NOMINAL_BELT_SPEED_MPS,
        discharge_boundary_m: float = DISCHARGE_BOUNDARY_M,
    ) -> None:
        if not isinstance(homography_calibration, PlanarHomographyCalibration):
            raise ValueError(
                "homography_calibration must be a PlanarHomographyCalibration"
            )
        tau_high_value = float(tau_high)
        tau_low_value = float(tau_low)
        if not 0.0 <= tau_low_value < tau_high_value <= 1.0:
            raise ValueError(
                "confidence thresholds must satisfy 0 <= tau_low < tau_high <= 1"
            )
        max_lost = int(max_time_lost)
        if max_lost < 0:
            raise ValueError("max_time_lost must be non-negative")
        belt_speed = float(nominal_belt_speed_mps)
        if belt_speed < 0.0:
            raise ValueError("nominal_belt_speed_mps must be non-negative")
        boundary = float(discharge_boundary_m)
        if boundary <= 0.0:
            raise ValueError("discharge_boundary_m must be positive")

        self.homography = homography_calibration
        self.tau_high = tau_high_value
        self.tau_low = tau_low_value
        self.max_time_lost = max_lost
        self.v_b = belt_speed
        self.discharge_boundary_m = boundary
        self._next_track_id = 1
        self._tracks: list[_Tracklet] = []
        self._last_timestamp_ms: Optional[float] = None

    # ------------------------------------------------------------------
    # Projection helpers (pixel OBB -> metric belt frame, D21 homography)
    # ------------------------------------------------------------------
    def _project_detections(
        self, detections: Sequence[dict[str, Any]]
    ) -> tuple[list[float], list[float], list[np.ndarray]]:
        """Project OBB detections into belt coordinates ``(X_B, Y_B)``."""
        if not detections:
            return [], [], []
        corner_sets: list[np.ndarray] = []
        for detection in detections:
            corners = detection.get("corners")
            if corners is not None:
                corner_sets.append(np.asarray(corners, dtype=float).reshape(-1, 2))
                continue
            box = detection.get("box")
            if box is not None:
                corner_sets.append(
                    np.array(
                        [
                            [box[0], box[1]],
                            [box[2], box[1]],
                            [box[2], box[3]],
                            [box[0], box[3]],
                        ],
                        dtype=float,
                    )
                )
                continue
            u = float(detection.get("u", detection.get("cx", 0.0)))
            v = float(detection.get("v", detection.get("cy", 0.0)))
            corner_sets.append(np.array([[u, v], [u, v], [u, v], [u, v]], dtype=float))

        stacked = np.concatenate(corner_sets, axis=0)
        belt = self.homography.pixel_to_belt_batch(stacked).reshape(
            len(detections), -1, 2
        )
        centroids = belt.mean(axis=1)
        return (
            centroids[:, 0].tolist(),
            centroids[:, 1].tolist(),
            corner_sets,
        )

    # ------------------------------------------------------------------
    # Kalman predict / update
    # ------------------------------------------------------------------
    def _predict_tracks(self, dt: float) -> None:
        for track in self._tracks:
            track.track_age_frames += 1
            track.time_since_update_frames += 1
            track.x_b, track.v_x, track.var_x = _kalman_predict_axis(
                track.x_b, track.v_x, track.var_x, dt, self.v_b
            )
            track.y_b, track.v_y, track.var_y = _kalman_predict_axis(
                track.y_b, track.v_y, track.var_y, dt, 0.0
            )

    def _correct_track(
        self,
        track: _Tracklet,
        x_b: float,
        y_b: float,
        detection: dict[str, Any],
        corners: np.ndarray,
    ) -> None:
        track.x_b, track.v_x, track.var_x = _kalman_update_axis(
            track.x_b, track.v_x, track.var_x, x_b
        )
        track.y_b, track.v_y, track.var_y = _kalman_update_axis(
            track.y_b, track.v_y, track.var_y, y_b
        )
        track.hits += 1
        track.time_since_update_frames = 0
        track.state = "TRACKED"
        track.confidence = float(detection.get("confidence", track.confidence))
        track.class_id = int(detection.get("class_id", track.class_id))
        track.operational_stream = int(
            detection.get(
                "operational_stream",
                detection.get("stream_id", track.operational_stream),
            )
        )
        track.obb_theta_rad = float(
            detection.get("obb_theta_rad", detection.get("theta", track.obb_theta_rad))
        )
        track.z_m = float(detection.get("z_m", detection.get("z", track.z_m)))
        descriptor = detection.get("grasp_descriptor")
        if descriptor is not None:
            track.grasp_descriptor = descriptor
        track.corners_px = corners

    @staticmethod
    def _associate(
        track_positions: np.ndarray,
        detection_positions: np.ndarray,
        gating_m: float,
    ) -> list[tuple[int, int]]:
        """Greedy linear-sum-assignment over a Euclidean gated cost matrix."""
        if track_positions.size == 0 or detection_positions.size == 0:
            return []
        deltas = detection_positions[None, :, :] - track_positions[:, None, :]
        costs = np.sqrt(np.sum(deltas * deltas, axis=2))
        pairs: list[tuple[int, int]] = []
        used_rows: set[int] = set()
        used_cols: set[int] = set()
        for flat_index in np.argsort(costs, axis=None, kind="stable"):
            row, column = divmod(int(flat_index), costs.shape[1])
            if row in used_rows or column in used_cols:
                continue
            if costs[row, column] > gating_m:
                break
            used_rows.add(row)
            used_cols.add(column)
            pairs.append((row, column))
        return pairs

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def update(
        self,
        detections: Sequence[dict[str, Any]],
        timestamp_ms: float,
    ) -> list[TrackedObjectState]:
        """Advance the tracker by one frame and return every live track."""
        timestamp = float(timestamp_ms)
        dt = 1.0 / 30.0
        if self._last_timestamp_ms is not None and timestamp > self._last_timestamp_ms:
            dt = (timestamp - self._last_timestamp_ms) / 1000.0
        if dt <= 0.0:
            dt = 1.0 / 30.0
        self._last_timestamp_ms = timestamp

        self._predict_tracks(dt)

        high_detections: list[dict[str, Any]] = []
        low_detections: list[dict[str, Any]] = []
        for detection in detections:
            confidence = float(detection.get("confidence", 0.0))
            if confidence >= self.tau_high:
                high_detections.append(detection)
            elif confidence >= self.tau_low:
                low_detections.append(detection)

        high_xb, high_yb, high_corners = self._project_detections(high_detections)
        low_xb, low_yb, low_corners = self._project_detections(low_detections)

        # Stage 1: active tracks against high-confidence detections.
        stage1_pairs: list[tuple[int, int]] = []
        if self._tracks:
            track_positions = np.array(
                [[track.x_b, track.y_b] for track in self._tracks], dtype=float
            )
            high_positions = (
                np.column_stack((high_xb, high_yb))
                if high_detections
                else np.empty((0, 2))
            )
            stage1_pairs = self._associate(
                track_positions, high_positions, STAGE1_GATING_M
            )

        matched_track_ids: set[int] = set()
        matched_high: set[int] = set()
        for row, column in stage1_pairs:
            track = self._tracks[row]
            self._correct_track(
                track,
                high_xb[column],
                high_yb[column],
                high_detections[column],
                high_corners[column],
            )
            matched_track_ids.add(id(track))
            matched_high.add(column)

        # Stage 2: unmatched tracks against low-confidence detections.
        remaining_tracks = [
            track for track in self._tracks if id(track) not in matched_track_ids
        ]
        if remaining_tracks and low_detections:
            low_positions = np.column_stack((low_xb, low_yb))
            low_candidates = list(range(len(low_detections)))
            for track in remaining_tracks:
                if not low_candidates:
                    break
                candidates = np.asarray(low_candidates, dtype=int)
                deltas = low_positions[candidates] - np.array([track.x_b, track.y_b])
                distances = np.sqrt(np.sum(deltas * deltas, axis=1))
                best = int(np.argmin(distances))
                if float(distances[best]) <= STAGE2_GATING_M:
                    column = int(candidates[best])
                    self._correct_track(
                        track,
                        low_xb[column],
                        low_yb[column],
                        low_detections[column],
                        low_corners[column],
                    )
                    low_candidates.remove(column)

        # New tracks from unassociated high-confidence detections.
        for column in range(len(high_detections)):
            if column in matched_high:
                continue
            detection = high_detections[column]
            self._tracks.append(
                _Tracklet(
                    track_id=self._next_track_id,
                    class_id=int(detection.get("class_id", 0)),
                    operational_stream=int(
                        detection.get(
                            "operational_stream", detection.get("stream_id", 0)
                        )
                    ),
                    confidence=float(detection.get("confidence", 0.0)),
                    x_b=float(high_xb[column]),
                    y_b=float(high_yb[column]),
                    v_x=self.v_b,
                    v_y=0.0,
                    var_x=[_MEASUREMENT_NOISE, 0.0, 0.04],
                    var_y=[_MEASUREMENT_NOISE, 0.0, 0.04],
                    track_age_frames=1,
                    hits=1,
                    time_since_update_frames=0,
                    state="NEW",
                    obb_theta_rad=float(
                        detection.get("obb_theta_rad", detection.get("theta", 0.0))
                    ),
                    z_m=float(detection.get("z_m", detection.get("z", 0.0))),
                    grasp_descriptor=detection.get("grasp_descriptor"),
                    corners_px=high_corners[column],
                )
            )
            self._next_track_id += 1

        # Lifecycle: unmatched tracks become LOST; over-due or discharged tracks are REMOVED.
        live_tracks: list[_Tracklet] = []
        for track in self._tracks:
            if track.time_since_update_frames > 0:
                track.state = "LOST"
            if track.time_since_update_frames > self.max_time_lost:
                track.state = "REMOVED"
                continue
            if track.x_b > self.discharge_boundary_m:
                track.state = "REMOVED"
                continue
            live_tracks.append(track)
        self._tracks = live_tracks

        return [self._to_state(track) for track in self._tracks]

    @staticmethod
    def _to_state(track: _Tracklet) -> TrackedObjectState:
        return TrackedObjectState(
            track_id=track.track_id,
            class_id=track.class_id,
            operational_stream=track.operational_stream,
            confidence=track.confidence,
            position_mm={
                "x": float(track.x_b * 1000.0),
                "y": float(track.y_b * 1000.0),
                "z": float(track.z_m * 1000.0),
            },
            velocity_mps={"vx": float(track.v_x), "vy": float(track.v_y)},
            obb_theta_rad=float(track.obb_theta_rad),
            track_age_frames=int(track.track_age_frames),
            hits=int(track.hits),
            time_since_update_frames=int(track.time_since_update_frames),
            state=track.state,
            grasp_descriptor=track.grasp_descriptor,
        )

    @property
    def track_count(self) -> int:
        """Number of live tracks (diagnostics only)."""
        return len(self._tracks)
