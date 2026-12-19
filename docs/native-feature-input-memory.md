# Reduce temporary feature-input copies

The supplied phase profile isolates Q584's early RSS peak to `features`: about
1234 MiB before the call, 4209 MiB sampled peak and 1456 MiB afterwards. This
identifies a phase, not an individual allocation. The same isolated profile
retains about 2803 MiB RSS after both model and dataset release; that alone is
not proof of a live object leak.

## Scoped change

`model_geometry_input` previously wrapped already-built `Vec<Value>` lists with
`json!`, serializing them into another JSON tree while the original list remained
alive. Passage, structure and crossing packets now take those vectors directly
with `Value::Array`. Node-list temporaries are transferred the same way. Lists
of scalar candidate IDs still use their existing conversion. No selected nodes,
ways, relations, order, tags or geometry rules change.

`model_features` explicitly drops polygon plans and the GEOS route after passage
construction, the edge lookup after segment construction, long segment records
after short segments are prepared, and structure/crossing results after their
events have been copied into the output. No algorithms or validation steps are
skipped. This reduces overlapping lifetimes; actual RSS reduction depends on
input and allocator behavior and must be measured.

## Reuse the existing real-river subsets

Build the new binary, then profile the same three subsets against their previous
model hashes. Keep the old `side-route-phases/phases.json` as the baseline:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
PYTHONPATH=src python scripts/diagnose-side-routes.py profile \
  --previous side-route-ab/comparison.json \
  --worker rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --allow-worker-change \
  --build-report dist-dach/build-report.json \
  --native-cache-mib 18830 \
  --output-dir side-route-features-memory
```

The new flag explicitly permits a different binary hash. Without it, the previous
strict same-binary check remains. Both hashes and `worker_changed` are recorded;
subset verification, input stability and all previous model-hash comparisons are
still required. The binary remains at the path recorded in the original comparison.
The report is `side-route-features-memory/phases.json`. No PBF import or full
DACH build is required, and existing outputs are not overwritten.

Phase profiles additionally record `store_after_release`, obtained from the
worker's existing stats operation after dropping model and dataset. Zero retained
counts/estimates mean the Store holds no corresponding objects; they do not
account for all allocations in the process. RSS remaining with an empty Store
is consistent with allocator retention or allocations outside the Store and is
not sufficient to distinguish those causes. This change adds no allocator trim,
allocator replacement, RSS limit or thread/process scheduling change.

Inspect `features` phase RSS and HWM before/after, not only whole-process HWM,
which can also include diagnostic model serialization. Compare identical model
hashes first. The isolated helper's Python process and the full regional/area
indexes are outside its Rust-worker memory measurements.

## Validation

On 2026-10-26: debug build and 111 Rust tests passed with Rust 1.99.1.
502 focused Python/Rust parity tests passed for model features, model branches,
passage nodes, structure events and crossings. Three additional real-worker
lifecycle tests verified full model hashes with/without phase sampling and zero
retained values/datasets after release. All 25 diagnostic unit tests passed,
including explicit new-worker opt-in, provenance and rejection of differing
model hashes. No tests in these runs were skipped. A release-mode DACH subset
memory comparison for this change remains pending; no measured memory or speed
improvement is claimed yet.
