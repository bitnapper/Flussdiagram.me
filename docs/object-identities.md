# Native finished-model identity scans

The website's object-to-diagram index previously loaded and traversed every
uncached model in Python. Schema 113 (`--object-index`) reads finished model
files in Rust, returning only sorted, unique browser-safe OSM identity keys.
It handles at most 32 files per request and 512 MiB per file. Files are processed
one at a time; no new persistent dataset/index is retained.

Python keeps the existing path selection, cache stamps, 256-shard aggregation,
JSON serialization and shard/cache adoption. Native/Compare model backends select
the matching object-index backend in regional builds. The selected component is
recorded in the backend fingerprint. Standalone website preparation and the
Python model backend retain Python by default. Existing object shard filenames,
key ordering, river-ID ordering and cache bytes are unchanged.

Rust checks the schema, batch/input limits, absolute paths, canonical root
containment, regular files and expected file size/mtime. It checks the stamp again
after bounded reading. This detects ordinary concurrent modification; the cache
and stamps are not cryptographic content authentication. A same-size modification
with deliberately preserved mtime remains subject to the existing cache rule.

The raw JSON walk preserves integer-vs-float distinctions, arbitrarily large
integer extensions and last-member-wins duplicate-key semantics. It recognizes
`object_type`/`osm_id`, singular node/way/relation IDs and their plural arrays,
including nested values. Boolean, floating-point, nonpositive and IDs above
9,007,199,254,740,991 are excluded exactly as in Python. Inputs must obey the
existing finished-model finite-number/valid-Unicode JSON contract; malformed or
nonfinite inputs fail rather than using a fallback.

Python validates response shape, counts, key syntax, safe integer bounds and
sorted uniqueness. Compare bypasses the identity cache, independently reads and
traverses the models in Python, checks exact key equality and uses the reference
keys. All pending batches are validated before shard/cache publication begins.
Scan/protocol/validation errors leave existing shards/cache unchanged. Final
OS-level file writes retain the existing per-file behavior, with no site-wide
transaction guarantee. Rebuild the worker for schema 113.

## Reproduction

```bash
PYTHONPATH=src python scripts/check-object-identities.py \
  --pbf-input /tmp/niedersachsen-261015.osm.pbf \
  --osmium-command /tmp/osmium-runtime/usr/bin/osmium \
  --rust-command /absolute/path/to/riverfahrplan-catalogue-geometry
```

The verifier runs three fresh builds per variant in alternating paired order.
`--control-object-index` in the per-run instrumenter restores only the Python
identity scan. Both sides retain tile schema 112, waterbody schema 111 and
identical preparation/scheduling. It checks all 608 public file hashes against
the earlier acceptance, semantic reports after removing only `slowest_phase`,
no reuse/errors/staging remnants, released state and exited workers. Source and
worker hashes are pinned across all six runs.

Object-phase timing includes path/cache checks, model scan, response validation,
shard aggregation and publication. Python logical model reads count `read_text`
calls and file sizes, not physical storage I/O. Native RPC bytes include only
descriptors and identity keys; Rust file I/O is separate. Whole-run timing excludes
Python startup/imports. Sampled process-tree RSS may count shared pages more than
once. One region/machine does not establish general speed or memory guarantees.

The complete 11,676-case schema-112 test inventory was verified before this phase:
11,651 initial passes plus 25 passes after restoring five missing unmodified
repository files. Details are in
[the separate validation record](migration-proofs/full-suite-schema112-20261019.json).
That result does not claim full-suite validation of schema 113.
