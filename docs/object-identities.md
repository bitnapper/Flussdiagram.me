# Native finished-model identity scans

> This documents the retained schema-113 scanner boundary. The complete native
> scan/aggregation/file publication is described in [schema 114](object-publication.md).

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

## Targeted validation

372 Python cases pass across eleven modules, including 80 new identity-scan
cases. They cover Python/Rust/Compare byte equality in one-shot and persistent
workers, 67-file batch partitioning, direct native reads without Python model
loading/traversal, warm cache reuse, invalidation, duplicate entries and removal.
Failure coverage includes malformed/nonfinite/invalid-Unicode inputs, path/stamp/
length/limit/schema failures, corrupt responses, valid-but-wrong keys in Compare,
and a third-batch failure preserving the entire prior shard/cache generation.
All 72 Rust tests pass, including three new raw-number/type/duplicate-member
cases. rustfmt and Clippy `--all-targets -- -D warnings` pass. The full Python
suite was not rerun for schema 113; the earlier full inventory is recorded below.

## Reproduction

```bash
PYTHONPATH=src python scripts/check-object-identities.py \
  --pbf-input /tmp/niedersachsen-261015.osm.pbf \
  --osmium-command /tmp/osmium-runtime/usr/bin/osmium \
  --rust-command /absolute/path/to/flussdiagramme-catalogue-geometry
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

## Pinned Niedersachsen result (19 October 2026)

Three fresh runs per variant reproduce all 608 public file hashes from the
previous acceptance. Reports agree after removing only `slowest_phase`. No
cache reuse, batch errors, memory-guard intervention or staging remnants occurred;
all retained state was released and every worker exited. Implementation source
hashes and the worker hash remained unchanged across the six runs.

| Median | Python scan | Native scan |
| --- | ---: | ---: |
| Python model reads | 40 | 0 |
| Python logical model bytes | 2,134,765 | 0 |
| Object-index phase seconds | 0.124172 | 0.080846 |
| Added native RPCs | 0 | 2 |
| Native request bytes | 0 | 5,612 |
| Native response bytes | 0 | 86,050 |
| Instrumented regional.main seconds | 86.778 | 88.450 |
| Sampled process-tree peak RSS bytes | 4,074,582,016 | 4,131,565,568 |

Rust still reads the same 2,134,765 model-file bytes; only Python model loading
and traversal disappear. Descriptors and returned keys add 91,662 worker pipe
bytes where Python previously needed no worker call. The phase saves about
43 ms in this selection. There is no measured improvement in whole-build median
time or peak RSS, and no causal attribution of their variation. This is a small
remaining language boundary, not a major whole-build performance result.

Full hashes, measurements and limits are in
[the acceptance proof](migration-proofs/niedersachsen-object-identities-20261019.json).
