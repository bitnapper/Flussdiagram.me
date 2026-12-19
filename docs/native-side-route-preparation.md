# Reuse side-route preparation within a river

The retained `side_networks` stage previously sent all oriented graph edges,
main-path station indices and main-path distances through `--side-routes` for
every published side-network group. Each call rebuilt the same three lookup
tables. The route stage now borrows the already-oriented edges and builds its
tables once, lazily when the first group is published. The context belongs to
one river call and is dropped with that call; it is not a cross-river cache.

Only preparation changes. The shared route algorithm still selects the first
longest representative, preserves port and path order, uses the same walked
distances and deduplicates alternatives by the same keys. Canal orientation,
grouping, publication filters, metadata, graph traversal limits, branches and
rendering rules are unchanged. Standalone schema-29 `--side-routes` requests
still work. The internal schema-79 configuration accepts `reuse_routes: false`
to exercise the previous per-group JSON path for comparison; omission defaults
to reuse. This is not a new build CLI option.

For G published groups, E graph edges and M main-path nodes, repeated full-graph
preparation drops from O(G × (E + M)) to O(E + M), in addition to the unchanged
group-specific route work. Rivers with many groups should benefit most. Other
JSON preparation in `side_networks` remains, so this does not eliminate the
whole stage. No claim about lower peak DACH RSS is made.

## Reproduce the focused measurement

From the repository root, using the project's Python environment:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
PYTHONPATH=src python scripts/benchmark-side-route-preparation.py \
  --worker rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --groups 1 16 64 128 --repeats 5 --output side-route-benchmark.json
```

The output path must not already exist. Each synthetic case has independent
named side routes returning to one main river, six internal nodes per route,
and a growing main path. Both implementations run in the same release worker.
Both are warmed, measurement order alternates, and all five samples are kept.
Timing covers the complete native `side_networks` operation, including its
protocol acknowledgement; model retrieval/comparison and cleanup are outside
the timer. Every result is compared in full and the source state must remain
unchanged. These are synthetic measurements, not a DACH build speedup estimate.

Measured on 2026-10-25 with Rust 1.99.1 release, Linux x86_64, five samples after
warm-up. No build or test suite ran concurrently. Full samples and the binary
SHA-256 are in [the measurement report](migration-proofs/side-route-preparation-20261025.json).

| Published groups | Per-group JSON median | Prepared median | Ratio |
| --- | ---: | ---: | ---: |
| 1 | 0.499 ms | 0.410 ms | 1.21× |
| 16 | 5.420 ms | 3.162 ms | 1.71× |
| 64 | 56.638 ms | 23.135 ms | 2.45× |
| 128 | 199.887 ms | 76.238 ms | 2.62× |

The sub-millisecond single-group result is particularly sensitive to protocol
and scheduling noise. The larger cases demonstrate the avoided repeated work;
they do not establish a speedup for arbitrary real-world network topology.

The new regression tests additionally compare legacy, explicit reuse and the
default through subsequent branches/finalization on the reference corpus,
plus repeated calls with both summation modes. Existing Python/Rust parity
tests cover route ties, alternatives, canal orientation and publication filters.

Local validation (Rust 1.99.1, 2026-10-25): 111 Rust tests passed; 184 Python
tests passed in `test_prepared_native_side_routes`, `test_side_routes_rust`,
`test_model_side_networks_rust` and `test_prepared_native_side_metadata`; another
464 passed in `test_side_metadata_rust`, `test_side_paths_rust` and
`test_side_route_svg_rust`. No tests in those runs were skipped. This is focused
validation, not a full repository or DACH run.

## Real-build follow-up

A subsequent DACH run should compare `side_networks` worker sums, `model_batch`
wall time and process RSS/swap with the previous log. Worker sums can overlap
and cannot be subtracted directly from total build time. Use the same PBF and
record rendered/reused target counts. The runtime-content cache signature
changes with the binary, so `make incremental` can recompute river models.
The sequential finalization from #541 remains unchanged.
