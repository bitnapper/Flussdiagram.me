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

## Reproduction

```bash
PYTHONPATH=src python scripts/check-tile-file-inputs.py \
  --pbf-input /tmp/niedersachsen-261015.osm.pbf \
  --osmium-command /tmp/osmium-runtime/usr/bin/osmium \
  --rust-command rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry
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
