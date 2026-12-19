# Verified file inputs for native catalogue tiles

After waterbody publication the regional build already owns complete
`catalogue.geojson` and `manifest.json` files. Previously schema 53 serialized
both complete Python objects again into the worker request. Schema 112 gives
the existing `--web-catalogue` operation their absolute paths, byte counts and
SHA-256 hashes instead. The tile algorithm, response, staged output validation
and index-last adoption remain the existing implementation.

Python incrementally hashes the expected compact UTF-8 JSON, including its final
newline, with finite numbers required. The C JSON encoder handles each top-level
list record (feature/manifest entry) in one call; hashing does not visit individual
coordinate tokens in Python. Temporary encoded content is bounded by the largest
record rather than the complete index. It checks the published regular file's
length and hash using bounded reads. This binds the file to the caller's actual
objects, preserving key order, integer/float spelling and signed zero, without
creating another full serialized request string. Missing, stale, differently
formatted or symlink inputs fail; there is no implicit fallback to stale data.
This check still performs Python JSON encoding and file I/O.

Rust validates schema, absolute paths, regular files, lengths and hashes again,
then parses the same bounded byte buffer that it hashed. Each input is limited
to 512 MiB; callers may specify a smaller positive limit, never a larger one.
A file changed between the Python check and Rust read cannot silently substitute
different content. File-input failures happen before tile calculation/writes.
No new retained dataset, index or cross-request state is introduced.

Regional builds select file inputs when the tiles backend is `rust`. Python and
regional Compare keep their previous paths. Standalone `write_web_catalogue`
callers retain inline schema 53 by default; the explicit internal
`input_files=True` option requires matching published index files. Compare can
also exercise this option in tests. Rebuild the worker for schema 112.

Existing generation retention remains unchanged: the current and immediately
preceding tile generations survive, and `web-index.json` is adopted last. As
before, final OS-level adoption is atomic per file rather than a transaction
across the whole site.

## Validation

The targeted run passes 363 Python cases across nine modules, including 48 new
file-input cases. They cover Python/inline/file byte parity in one-shot and
persistent workers, polygon holes and multipart geometry, signed zero, Unicode,
large IDs, empty/missing geometry, Compare and retained tile generations.
They also reject stale/missing/differently formatted files, symlinks, invalid
JSON, changed lengths/hashes, schema/limit/path errors and nonfinite/invalid
Unicode values before adoption. A valid 17 MiB extension exceeds a small
session's inline frame limit and succeeds through the file descriptors.
All 69 Rust tests, rustfmt and Clippy `--all-targets -- -D warnings` pass.
The full Python suite was not run; these are local checks, not a CI result.

## Reproduction

```bash
PYTHONPATH=src python scripts/check-tile-file-inputs.py \
  --pbf-input /tmp/niedersachsen-261015.osm.pbf \
  --osmium-command /tmp/osmium-runtime/usr/bin/osmium \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

This performs three fresh builds per variant, alternating paired order. The
per-run instrumenter accepts `--control-tile-inputs` to restore only schema 53;
both sides retain waterbody schema 111, preparation schema 109 and provenance
schema 110. The verifier requires all 608 public files to match the previous
acceptance hashes, semantic reports to agree after removing only `slowest_phase`,
no cache reuse/batch errors/staging remnants, released state and exited workers.
It checkpoints its proof after each accepted run. A completed proof is required
before making performance claims.

Wire bytes count actual worker frames for this operation only, excluding file
reads. Tile phase time includes Python hashing, file reads, clipping, output
validation and adoption. CLI time covers instrumented `regional.main`, excluding
Python startup/imports. Process-tree RSS sampling may double-count shared pages;
there is no physical-I/O measurement or imposed cold cache. Results from one
region and machine do not establish a general speed or memory guarantee.

## Pinned Niedersachsen result (19 October 2026)

All six builds reproduce 608 byte-identical public files, also matching the
schema-110/111 acceptance. Reports agree after removing only `slowest_phase`;
no reused rivers, native batch errors, memory-guard intervention, staging remnants
or retained state remain before manifest/shutdown, and every worker exits.
Source hashes and the worker hash match throughout the six runs.

| Median | Inline schema 53 | File schema 112 |
| --- | ---: | ---: |
| Tile RPCs | 1 | 1 |
| Actual request bytes | 22,978,448 | 757 |
| Actual response bytes | 33,522 | 33,522 |
| Total tile pipe bytes | 23,011,970 | 34,279 |
| Tile phase seconds | 4.533 | 3.408 |
| Instrumented regional.main seconds | 90.955 | 86.994 |
| Sampled process-tree peak RSS bytes | 4,008,173,568 | 4,062,773,248 |

Tile pipe traffic is 99.851% lower. The complete published inputs comprise
22,978,043 bytes and are still read/checked locally; this is not a reduction
in total logical I/O. The peak remains dominated by earlier phases and does
not improve in this sample. Whole-run timing varies substantially, so the
whole-run median difference cannot be attributed precisely to this transport.
Only the final six runs enter the result; exploratory and interrupted attempts
were excluded. Full hashes, frames, per-run metrics, environment and limitations
are in [the acceptance proof](migration-proofs/niedersachsen-tile-file-inputs-20261019.json).
