# Feature Specification: Task D21 - ArUco Planar Homography & RGB-D Conveyor Plane Calibration

**Feature Branch**: `013-rgbd-conveyor-calibration`

**Created**: 2026-12-16

**Status**: Implemented - D21 verification complete (`244/244` project tests: `235` existing D01-D20 plus `9` new D21 tests, zero failures). Gate 5 accuracy and calibration-export criteria are verified; D22 8-stage PCA scoring and D23-D25 remain out of scope.

**Input**: User description: "Task D21 - 4-corner ArUco planar homography `H` for conveyor `(X, Y)` plus RGB-D conveyor reference plane calibration `pi_b: ax + by + cz + d = 0` for plane-relative `Z`, and deterministic calibration parameter export for `config.yaml`. Implement a unified engine in `simulation/rgbd_calibration.py` with `pytest` verification. Do not implement D22 8-stage PCA scoring or D23-D25 work. Keep all D01-D20 modules and all 235 existing tests intact with zero regressions, a single picking arm and zero SQLite databases."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 4-corner ArUco planar homography for conveyor `(X, Y)` (Priority: P1)

The sorting pipeline begins with mapping a detected item's pixel location on the camera image to physical conveyor coordinates. Four ArUco fiducial markers placed flat on the `1.8 m x 0.5 m` belt define the conveyor plane; the engine must detect them (or accept their four corner observations), estimate the `3 x 3` planar homography `H` by DLT, and expose both forward `(u, v) -> (X_B, Y_B)` and inverse `(X_B, Y_B) -> (u, v)` mapping that are valid only on the horizontal belt plane.

**Why this priority**: Every downstream metric position, interception seed, bin assignment and grasp candidate depends on `(X, Y)`. The Appendix I.1 accuracy gate (mean reprojection error `< 1.0 mm`, max `<= 2.0 mm`) is the first calibration sign-off and the foundation of Gate 5.

**Independent Test**: Render a synthetic top-down or tilted camera view of four ArUco markers with known belt positions, detect them with the ArUco detector, calibrate `H`, and assert the mean reprojection error is `< 1.0 mm` and the maximum is `<= 2.0 mm`; also assert that a deliberately noisy calibration is rejected when either threshold is exceeded.

**Acceptance Scenarios**:

1. **Given** a synthetic image containing four detectable ArUco markers whose belt corners are known, **When** the calibration stage runs, **Then** it detects at least four marker corners, estimates `H`, and reports mean reprojection error `< 1.0 mm` and max reprojection error `<= 2.0 mm`.
2. **Given** explicit image/belt corner pairs instead of an image, **When** the calibration stage runs, **Then** it produces the same homography contract and audit metrics without requiring marker detection.
3. **Given** a set of noisy or degenerate corner correspondences whose reprojection errors exceed `2.0 mm`, **When** the calibration is validated, **Then** the calibration is rejected with a structured accuracy outcome rather than silently accepted.
4. **Given** a calibrated homography, **When** a pixel is mapped to belt coordinates and the result is mapped back, **Then** the round trip returns to the original pixel within a small tolerance, and the engine never reports a height `Z` from the homography.

---

### User Story 2 - RGB-D conveyor reference plane `pi_b` and plane-relative height `Z` (Priority: P2)

Depth sensing supplies the missing third dimension. The engine must fit the empty-belt reference plane `pi_b: ax + by + cz + d = 0` with a unit normal from calibrated RGB-D samples, back-project valid depth pixels through the camera intrinsics into 3D camera coordinates, and estimate the perpendicular plane-relative height of an object plus a robust top-surface elevation from the 90th-95th percentile of valid points inside the object footprint.

**Why this priority**: The roadmap's 8-stage grasp pipeline requires stage 2 (plane-relative `Z`) to precede any point-cloud or PCA work. A wrong plane makes every nozzle standoff and every suction clearance decision wrong, so D22 cannot be built without this stage.

**Independent Test**: Generate a synthetic tilted camera view of a flat belt with Gaussian depth noise and known boxes of known height, fit the plane, and assert the fitted coefficients match the ground-truth plane within tight tolerances, the recovered box heights match within a millimetre-scale tolerance, and the 90th-95th percentile top-surface estimate recovers the known box height.

**Acceptance Scenarios**:

1. **Given** valid depth samples of the empty belt from a tilted camera pose with synthetic sensor noise, **When** the plane stage runs, **Then** it returns normalized coefficients with `sqrt(a^2 + b^2 + c^2) = 1` and an inlier set, and the plane normal and offset match the ground truth within the documented tolerance.
2. **Given** a known-height box resting on the calibrated belt, **When** its valid depth points are evaluated, **Then** the perpendicular distance formula yields the box height within the documented tolerance, and the 90th-95th percentile top-surface elevation is reported separately.
3. **Given** any valid depth point, **When** its plane-relative height is computed, **Then** the implementation divides by the normal magnitude and returns a finite non-negative value in metres.
4. **Given** invalid, zero or missing depth samples, **When** the plane is fitted, **Then** those samples are excluded, median denoising is applied, and the fit either succeeds from the remaining valid samples or returns a structured failure instead of an exception with `NaN`/`Inf` coefficients.

---

### User Story 3 - Low-confidence and missing-depth handling (Priority: P3)

Real depth frames contain holes, speckle and saturated regions. Every height estimate must carry a `valid_depth_ratio` and a `depth_confidence` score, and must never emit `NaN` or infinite heights. Frames that cannot support a trustworthy estimate must be flagged so the caller can skip the item or fall back to the next frame.

**Why this priority**: Silent `NaN` heights would propagate into IK targets and could produce unsafe arm motion, while unflagged low-coverage depth would produce false-positive grasp candidates. D22's rejection logic depends on these flags being reliable.

**Independent Test**: Build depth frames with 0%, 5%, 40% and 100% valid pixels and with values spanning the near/far camera range; assert that `valid_depth_ratio` tracks the coverage, `depth_confidence` decreases for sparse coverage, low-coverage frames are flagged, and no estimate is ever `NaN`, `Inf` or negative.

**Acceptance Scenarios**:

1. **Given** a footprint whose valid depth coverage falls below the configured minimum ratio, **When** the height estimate is produced, **Then** the result is flagged as low confidence with the measured ratio and a finite fallback height (never `NaN` or `Inf`).
2. **Given** a completely empty depth footprint, **When** the height estimate is requested, **Then** the estimate reports `valid_depth_ratio = 0`, `depth_confidence = 0`, a documented fallback height of `0.0`, and a low-confidence flag.
3. **Given** a footprint with all pixels valid, **When** the estimate is produced, **Then** `valid_depth_ratio = 1` and `depth_confidence` is high, and every emitted numeric field is finite.

---

### User Story 4 - Deterministic calibration export for `config.yaml` handoff and per-frame latency (Priority: P4)

Reza's D22 configuration validation needs the calibrated homography, camera intrinsics, plane coefficients and the reprojection audit in one deterministic, machine-readable artifact. The same engine must project per-frame detections quickly enough for the pipeline's per-frame budget.

**Why this priority**: The roadmap's D21 handoff line is `[Share -> Reza for config.yaml]`. An ad-hoc or non-deterministic export cannot be validated, and a slow per-frame projection would break the end-to-end `<= 50 ms` budget when D22 multiplies projections across candidates.

**Independent Test**: Export the artifact twice from identical inputs and assert byte-identical JSON and YAML text with every required field, round-trip the JSON back into an equivalent artifact, and benchmark a warmed per-frame projection of a batch of pixels below `2.0 ms`.

**Acceptance Scenarios**:

1. **Given** a completed calibration, **When** the artifact is serialized to JSON twice, **Then** both strings are byte-identical, parse as valid JSON, and contain the homography, intrinsics, plane coefficients and reprojection audit metrics.
2. **Given** the same calibration, **When** the YAML export is produced twice, **Then** both strings are byte-identical and use only deterministic scalar/sequence mappings that `config.yaml` validation can consume.
3. **Given** a serialized JSON artifact, **When** it is deserialized, **Then** the reconstructed artifact reproduces the homography, intrinsics, plane and audit values within numerical tolerance.
4. **Given** a warmed engine, **When** a representative batch of pixel projections is timed per frame, **Then** the measured per-frame projection latency is `< 2.0 ms` and never returns a non-finite coordinate.

[Add more user stories as needed, each with an assigned priority]

### Edge Cases

- Fewer than four ArUco markers or fewer than four usable corners detected: return a structured detection/calibration failure; never fabricate a homography.
- Four markers present but collinear or coincident in the image: reject as a degenerate planar configuration.
- Reprojection audit exceeding the Appendix I.1 thresholds (mean `>= 1.0 mm` or max `> 2.0 mm`): reject the calibration and report the measured audit metrics.
- Homography used to infer height `Z`: forbidden; `(X, Y)` mapping only, height always comes from the RGB-D plane stage.
- Depth frame with all-zero, `NaN` or `Inf` readings: exclude them from the plane fit and report a structured plane-fit failure if no valid samples remain.
- Plane fit with fewer than the minimum inlier count or an inlier ratio below the configured minimum: flag the plane as low confidence; do not return a normalized normal derived from noise.
- Object footprint entirely outside the depth image or an empty mask: report `valid_depth_ratio = 0`, `depth_confidence = 0`, finite fallback height `0.0`, and a low-confidence flag.
- Depth pixels at or beyond the camera near/far limits or behind the camera: treated as invalid rather than back-projected to a bogus point.
- Non-positive focal lengths, principal point outside the image, or a zero plane normal: `ValueError` from the camera/plane contract.
- Percentile window reversed or outside `[0, 100]`: `ValueError`.
- YAML/JSON export of a value that is not finite: `ValueError`; export must never contain `NaN` or `Infinity`.
- Per-frame projection timed with a cold engine: the latency criterion is evaluated after a documented warm-up, as with the D16 IK budget.

## Requirements *(mandatory)*

<!--
  ACTION REQUIRED: The content in this section represents placeholders.
  Fill them out with the right functional requirements.
-->

### Functional Requirements

- **FR-001**: The implementation MUST provide `simulation/rgbd_calibration.py` as a unified calibration engine exposing the ArUco homography stage, the RGB-D plane/height stage and the calibration artifact export, with the public API documented in `contracts/rgbd_calibration_api.md`.
- **FR-002**: The homography stage MUST detect ArUco fiducial corners from an image when a marker dictionary is supplied and MUST also accept explicit four-corner image/belt correspondences, returning the `3 x 3` planar homography with a deterministic normalization.
- **FR-003**: The homography stage MUST compute mean and maximum reprojection error in millimetres, MUST report them in a structured audit, and MUST classify the calibration as accepted only when mean `< 1.0 mm` and max `<= 2.0 mm`; otherwise the calibration MUST be rejected.
- **FR-004**: The homography stage MUST provide forward `(u, v) -> (X_B, Y_B)` and inverse `(X_B, Y_B) -> (u, v)` mapping on the belt plane, MUST reject points that map to infinity, and MUST NOT expose or infer a height `Z`.
- **FR-005**: The homography stage MUST reject degenerate configurations (collinear or coincident correspondences, fewer than four points, non-finite coordinates) with `ValueError`.
- **FR-006**: The plane stage MUST accept a depth image, camera intrinsics and valid-pixel bounds, back-project valid pixels to 3D camera coordinates using the pinhole model, and exclude zero, `NaN`, `Inf`, out-of-range and non-finite samples.
- **FR-007**: The plane stage MUST median-denoise the depth image and MUST fit `pi_b: ax + by + cz + d = 0` robustly (SVD least squares plus RANSAC-style inlier selection), returning coefficients normalized so that `sqrt(a^2 + b^2 + c^2) = 1` and reporting the inlier count and inlier ratio.
- **FR-008**: The plane stage MUST compute the perpendicular plane-relative height `h(P) = |a x + b y + c z + d| / sqrt(a^2 + b^2 + c^2)` for a 3D point and MUST return a finite non-negative value in metres.
- **FR-009**: The height stage MUST estimate a top-surface elevation from a configured percentile of valid plane-relative heights inside the supplied mask/OBB (default 95th, within the roadmap's 90th-95th window), and MUST emit `object_id`, `X`, `Y`, `estimated_height_m`, `depth_confidence` and `valid_depth_ratio` for each object.

- **FR-010**: The height stage MUST flag low-confidence estimates when `valid_depth_ratio` is below the configured minimum or the footprint has no valid depth, MUST return the documented finite fallback (never `NaN`/`Inf`), and MUST keep `depth_confidence` in `[0, 1]`.
- **FR-011**: The engine MUST serialize a `CalibrationArtifact` containing the homography matrix, camera intrinsics, plane coefficients and reprojection audit metrics to deterministic JSON and YAML text and MUST deserialize that artifact losslessly within numerical tolerance.
- **FR-012**: The artifact export MUST be stable for identical inputs (byte-identical repeated export), MUST contain an explicit schema version and calibration identifier, and MUST never emit non-finite numeric values.
- **FR-013**: The engine MUST provide a per-frame batch projection path whose warmed latency over a representative pixel batch is below `2.0 ms`.
- **FR-014**: The implementation MUST NOT modify D01-D20 modules or behavior, MUST NOT introduce a second picking arm, MUST NOT create a SQLite database, and MUST NOT implement D22-D25 work; invalid inputs raise `ValueError`.

### Key Entities *(include if feature involves data)*

- **CameraIntrinsics**: Pinhole camera model - focal lengths `fx, fy`, principal point `cx, cy`, image width/height, optional depth scale and near/far bounds.
- **MarkerCornerObservation**: One detected ArUco corner or explicit correspondence - tag id, corner index, image coordinate and its known belt coordinate.
- **HomographyAudit**: Reprojection evidence - per-corner errors in millimetres, mean and max error, acceptance flag and failure reason.
- **PlanarHomographyCalibration**: Calibrated belt mapping - normalized `3 x 3` matrix, forward/inverse mapping, the four belt corners of the `1.8 m x 0.5 m` conveyor and the audit.
- **ConveyorPlane**: Fitted reference plane - coefficients `(a, b, c, d)`, unit normal, offset, inlier count, inlier ratio and confidence.
- **DepthFrame**: One RGB-D frame - depth image, intrinsics, optional valid mask and depth scale.
- **ObjectHeightEstimate**: Per-object result - `object_id`, `X`, `Y`, `estimated_height_m`, `depth_confidence`, `valid_depth_ratio`, low-confidence flag and supporting metadata.
- **CalibrationArtifact**: Deterministic export record - schema version, calibration id/timestamp, homography values, intrinsics, plane coefficients, audit metrics and exporter metadata for `config.yaml` validation.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Synthetic 4-corner ArUco calibration achieves mean reprojection error `< 1.0 mm` and maximum reprojection error `<= 2.0 mm`, and forward/inverse belt mapping round-trips within `0.5 px`.
- **SC-002**: Calibrations whose reprojection audit exceeds either threshold are rejected; no degenerate or noisy calibration is silently accepted.
- **SC-003**: On synthetic tilted-camera depth with sensor noise, the fitted conveyor plane normal and offset match the ground truth within `2 deg` and `5 mm`, and the inlier ratio is reported.
- **SC-004**: Known-height synthetic boxes on the belt are recovered within `5 mm` by the perpendicular plane-relative height formula and the 90th-95th percentile top-surface estimate.
- **SC-005**: Every height estimate is finite with `0 <= valid_depth_ratio <= 1` and `0 <= depth_confidence <= 1`; empty or sparse footprints are flagged low confidence with fallback height `0.0`, never `NaN`/`Inf`.
- **SC-006**: JSON and YAML exports are byte-identical across repeated runs, parse as valid JSON, contain the homography, intrinsics, plane and audit, and round-trip within `1e-9`.
- **SC-007**: The warmed per-frame projection latency is `< 2.0 ms` over a representative pixel batch.
- **SC-008**: The full project pytest suite (all 235 existing D01-D20 tests plus the new D21 tests) passes with zero failures and no new Pylance/type errors.

## Assumptions

- OpenCV (with the `aruco` module) and NumPy are available in `D:\TraceSort-Data\.venv`; no new third-party dependency is introduced, so YAML is emitted by a small deterministic serializer rather than PyYAML.
- ArUco markers are planar and attached flat to the conveyor surface; the four corners of each marker have known belt coordinates derived from the `1.8 m x 0.5 m` belt layout.
- The homography maps only the belt plane and deliberately discards height; all height information comes from the calibrated RGB-D plane.
- The camera is a pinhole RGB-D sensor with known intrinsics `(fx, fy, cx, cy)` and metric depth; depth noise is modelled as zero-mean Gaussian with a documented sigma for synthetic tests.
- Plane fitting uses deterministic SVD least squares plus a seeded RANSAC-style inlier pass so tests are reproducible; the seed is configurable.
- The 90th-95th percentile top-surface elevation is a D21 output and its final empirical tuning remains the roadmap's Open Item #3 for D22/D47.
- D22 (8-stage PCA grasp scoring), D23 (ByteTrack), D24 (deadline equations) and D25 remain out of scope.
- All work runs on the local Windows laptop with CPU only and zero budget.
