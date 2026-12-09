# D11 Data Model

- **SourceImage**: `image_id`, relative `file_name`, SHA-256, 64-bit dHash, mapped class IDs, presence/missing status.
- **UniqueImageGroup**: sorted source image records linked by either hash; canonical member and union of mapped class IDs.
- **SplitManifestEntry**: canonical source path, duplicate provenance, hashes, class IDs/names, and `train|val|test` assignment.
- **Audit**: source/missing/duplicate/unique counts, exact split sizes, per-class counts, and SHA/dHash intersections by split.

Invariants: each unique group belongs to one split; each output path is relative to the TACO data root; output files are rooted under `D:\TraceSort-Data\datasets\taco_v34`.
