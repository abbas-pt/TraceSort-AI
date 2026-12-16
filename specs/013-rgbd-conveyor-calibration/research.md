# Phase 0 Research - Task D21 Calibration

**Feature**: `013-rgbd-conveyor-calibration` | **Date**: 2026-12-16

All unknowns from the plan's Technical Context are resolved below. No `NEEDS CLARIFICATION` remains.

## Decision 1 - Homography estimator

**Decision**: Use `cv2.findHomography(points, method=0)` (exact DLT for four correspondences, least squares for more), then normalize the matrix deterministically.

**Rationale**: The D02 module already proves the four-point DLT math, but OpenCV supplies a battle-tested implementation, optional normalization and a consistent `3 x 3` CV_64F result. D21 needs many-corner calibration (four markers x four corners), which the pure four-point D02 solver does not cover.

**Alternatives considered**: Reusing `simulation.calibration.fit_homography` (limited to exactly four points, no least squares); implementing a full DLT/SVD solver by hand (more code and risk without benefit).

## Decision 2 - Reprojection audit in belt millimetres

**Decision**: Map each observed image corner through the fitted pixel-to-belt homography, compare it with the known belt coordinate in metres, and report the Euclidean error in millimetres. Also report pixel-space RMS for diagnostics.

**Rationale**: The Appendix I.1 thresholds are expressed in millimetres on the conveyor. Auditing in belt space measures the quantity the downstream pipeline actually consumes `(X, Y)`, avoids an arbitrary pixels-per-metre conversion, and matches the existing D02 test convention.

**Alternatives considered**: Pixel reprojection error with a global scale conversion (distorts under perspective); symmetric transfer error (less intuitive for the gate).

## Decision 3 - Robust plane fit

**Decision**: Back-project valid depth pixels, then run a seeded RANSAC pass (random triplets, `|n.P + d|` inlier threshold) followed by an SVD least-squares refinement over the inliers. Normalize `(a, b, c)` to unit length and orient the sign so the largest-magnitude coefficient is positive.

**Rationale**: SVD alone is sensitive to depth speckle and object pixels near the belt; RANSAC removes outliers deterministically. The sign convention makes repeated exports byte-identical.

**Alternatives considered**: Plain SVD (not robust); `cv2.fitPlane` (not exposed in OpenCV Python); scipy least squares (SciPy is not a confirmed project dependency).

## Decision 4 - Depth denoising and validity

**Decision**: Apply `cv2.medianBlur` with a 3-pixel kernel on a float32 copy, then restore all originally invalid pixels (zero, `NaN`, `Inf`, outside `[min_depth, max_depth]`) to zero. Validity is retained in an explicit boolean mask.

**Rationale**: Median filtering removes salt-and-pepper depth noise while the mask prevents invalid holes from bleeding fabricated values into the fit. Restoring invalid pixels keeps `valid_depth_ratio` honest.

**Alternatives considered**: Pure NumPy median filter (slower, more code); Gaussian blur (blurs across depth discontinuities and biases box tops).

## Decision 5 - Top-surface elevation and confidence

**Decision**: Compute the plane-relative heights of valid points inside the object mask and take the configured percentile (default 95th, with the roadmap's 90th-95th window exposed as a validated range). Define `depth_confidence = valid_ratio * exp(-spread / spread_scale)` clamped to `[0, 1]`, where spread is the inter-percentile height range. Flag low confidence when `valid_ratio < min_valid_depth_ratio` (default 0.5) or no points are valid; fallback height is `0.0` only for the no-points case.

**Rationale**: The 90th-95th percentile is exactly the roadmap's stage-2 rule and remains an Open Item #3 tuning parameter. The spread penalty distinguishes a flat box top from a noisy partial surface; both fields are finite and bounded.

**Alternatives considered**: Fixed-height fallback for all low-confidence frames (discards usable partial depth); mean height (biased low by belt pixels inside the mask).

## Decision 6 - Deterministic artifact without PyYAML

**Decision**: Implement `to_dict`, `to_json` (`sort_keys=False`, fixed indentation, `allow_nan=False`) and a small hand-written YAML emitter that uses Python's shortest round-trip float formatting. The artifact stores a caller-supplied deterministic `created_utc` string and a calibration id.

**Rationale**: PyYAML is absent from the venv and the constitution forbids new dependencies for a zero-budget task. The YAML subset (nested mappings, scalar sequences, quoted strings) is valid for `config.yaml` validation.

**Alternatives considered**: Adding PyYAML (violates no-new-dependency constraint); JSON only (spec and roadmap require YAML consumption).

## Decision 7 - Latency verification

**Decision**: Implement vectorized `pixel_to_belt_batch` with a single homogeneous matrix multiplication, warm it, then measure elapsed time across repeated frames and divide by frame count.

**Rationale**: Matches the D16 IK latency methodology (`<= 1 ms` after warm-up) and avoids measuring first-call import/allocation costs.

**Alternatives considered**: Timing a cold loop (dominated by one-time allocations and flaky on CI laptops).

## Decision 8 - Synthetic ArUco and RGB-D fixtures

**Decision**: Render marker bitmaps with the OpenCV ArUco dictionary, composite them into a synthetic camera view through a known belt-to-image projective transform, and detect them with `ArucoDetector` plus sub-pixel corner refinement. For RGB-D, generate depth by ray-plane intersection through a tilted pinhole camera and add seeded Gaussian noise.

**Rationale**: Gives ground-truth correspondences and ground-truth plane/heights so the tests verify accuracy rather than self-consistency. Seeded noise keeps the suite deterministic.

**Alternatives considered**: Real camera images (unavailable and not reproducible); pre-baked fixtures (opaque, large binary files).
