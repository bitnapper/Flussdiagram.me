# Complete native object-index publication

Schema 114 (`--object-publication`) completes the native object-index boundary:
one job scans uncached finished models, aggregates object-to-diagram references,
serializes the 256 shards and the ordered identity cache, and stages every file
privately. It reuses the schema-113 model reader and exact integer/float/safe-ID
rules. Python still selects paths and cache stamps and validates/adopts output.
The input plan and staged files do not introduce retained worker state.

Python/Rust/Compare selection follows the existing object-index backend. Pure
Python remains the default for standalone website preparation. Compare ignores
the warm cache, independently generates the Python reference, requires exact
byte equality and adopts the reference shards/cache. The internal
`_native_publication=False` control retains the schema-113 scan plus Python writer
for regression tests and acceptance measurements. Rebuild for schema 114.

## Exact output contract

All 256 shard filenames remain `000.json` through `255.json`, using compact
ASCII-escaped JSON and a final newline. Keys and unique diagram-ID lists retain
Python's lexicographic order. Cache fields retain `stamp`, then `keys`; outer
identities retain first-insertion order while the last duplicate record supplies
the final cache entry. The cache has no final newline.

Every duplicate record still contributes to the shard union. A private
`history.json` records superseded key sets so Python can check the full relation
without rereading models or falling back to a Python writer. This auxiliary file
is validated and discarded; it is never published.

Unchanged shard contents keep their existing file and mtime. The cache is
replaced as before. Missing models, cache invalidation, duplicate/removed entries
and the safe integer limit of 9,007,199,254,740,991 retain their prior behavior.
Cached keys supplied to the native job must be canonical sorted unique keys;
invalid cached data fails visibly rather than silently changing references.

## Validation and ownership

Rust checks absolute/canonical paths beneath the output root, regular-file size
and mtime, schema and quotas. Cached files are checked without reading model JSON;
uncached files use the same before/after stamp checks and finite-number/valid-
Unicode model contract as schema 113. The existing mtime/size cache is not content
authentication. Each model has a 512 MiB input limit. The combined private output
(shards, cache and history) has a 512 MiB limit; worker frame limits also apply.

The owned Rust temporary tree is renamed to `result` only after successful
computation/writes. Python requires exactly 258 staged files and checks every
name, length, SHA-256 and file bound, rejecting symlinks and unexpected entries.
It checks cache stamps/order/cached keys, superseded-record history, canonical
ASCII JSON, shard ordering/buckets and the complete object/diagram relation.
All validation and Compare work precede any public adoption.

Files are adopted individually. The cache lives beside the output root and may
be on a different filesystem, so validated native/reference cache bytes are
copied to a private sibling and then atomically replaced. Computation/protocol/
validation failures preserve the previous shards/cache. OS failures during final
adoption retain the existing per-file semantics, without a whole-generation
rollback guarantee. Temporary trees/cache siblings are cleaned on failure.

## Validation

The complete local Python suite passes in one clean run: 11,845 cases, including
89 new publication cases (609.03 seconds; no failures/skips). All 74 Rust tests,
rustfmt, Clippy `--all-targets -- -D warnings` and the non-editable wheel smoke
test pass. The wheel test installs outside the repository and checks resources
and CLI entry points. This is local validation, not a GitHub Actions claim.

Coverage includes Python/Rust/Compare byte equality, warm caches and shard mtimes,
Unicode/ASCII escape spelling, duplicate-ID shard unions and ordered cache
replacement, empty/changed/missing models, corrupt acknowledgements and staged
files, invalid cache/history/paths/stamps/quotas, late model failure and Compare
detection of a consistently wrong cache/index relation. The historical schema-113
scanner tests explicitly retain their previous writer control.

Exact versions, worker/source hashes and commands are in
[the full-suite record](migration-proofs/full-suite-schema114-20261019.json).

## Reproduction

```bash
PYTHONPATH=src python scripts/check-object-publication.py \
  --pbf-input /tmp/niedersachsen-261015.osm.pbf \
  --osmium-command /tmp/osmium-runtime/usr/bin/osmium \
  --rust-command /absolute/path/to/flussdiagramme-catalogue-geometry
```

This runs three fresh builds per variant, alternating paired order. The
`--control-object-publication` flag restores schema-113 scans/Python writers
without changing scheduling, waterbody schema 111 or tile schema 112. It checks
all 608 public hashes against prior acceptance, semantic reports after removing
only `slowest_phase`, no reuse/errors/staging remnants, released state and exited
workers. Source/worker hashes stay pinned. Python model reads must remain zero on
both variants. Phase timing includes independent validation and adoption; pipe
bytes exclude local file I/O. Whole-build timing excludes Python startup/imports.
RSS sampling may double-count shared pages; no physical-I/O or cold-cache claim
is made. A completed proof is required before reporting performance results.

## Pinned Niedersachsen result (19 October 2026)

All six builds reproduce the previous 608 public file hashes. Reports agree
after removing only `slowest_phase`. The cache is canonical on all runs and
identical after setting only each model's `stamp[1]` (mtime_ns) to zero; all
order, keys, paths, sizes and other fields remain untouched. Exact unnormalized
cache byte equality is separately covered with fixed-mtime fixtures. No reuse,
batch errors, memory-guard intervention or staging remnants occurred. Retained
state is released, all workers exit and pinned source/worker hashes remain fixed.

| Median | Schema 113 + Python writer | Complete schema 114 |
| --- | ---: | ---: |
| Object RPCs | 2 | 1 |
| Actual request bytes | 5,612 | 8,030 |
| Actual response bytes | 86,050 | 27,995 |
| Total object pipe bytes | 91,662 | 36,025 |
| Python model reads | 0 | 0 |
| Object phase seconds | 0.089499 | 0.134751 |
| Instrumented regional.main seconds | 141.913 | 130.944 |
| Sampled process-tree peak RSS bytes | 4,078,436,352 | 4,065,218,560 |

Object pipe traffic falls by 60.698%. Both modes still read the same 2,134,765
model bytes natively. The staged-file validation/adoption path makes the object
phase about 45 ms slower in this selection. This small regression is accepted
for the explicitly selected native path as part of completing the Rust boundary;
the default Python path is unchanged. Whole-run times vary substantially; their
median difference cannot be attributed to this small phase. No general whole-
build speed or peak-memory gain is claimed. Only fresh builds are measured;
unchanged warm-cache shard mtimes are tested, not a warm-cache speedup.

Full hashes, cache checks, measurements and limitations are in
[the six-run proof](migration-proofs/niedersachsen-object-publication-20261019.json).
