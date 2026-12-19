# Explicit model backend selection

`flussdiagramme` and `flussdiagramme-regional-build` now accept
`--model-backend python|rust|compare` and `--rust-command PATH`.
Python remains the default. Rust and compare select all 26 verified hydrology
boundaries, graph construction, model QA, OSM metadata and river GeoJSON.
Existing per-component Python API overrides remain available. The worker is
required before any native calculation; errors do not trigger silent fallback.

Example with the offline reference input:

```sh
flussdiagramme QTEST --osm-input tests/fixtures/simple_river.json \
  --model-backend compare \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Serial and process-pool regional workers receive the same explicit selection.
The incremental fingerprint records component choices, worker content and the
required PROJ/GEOS runtime versions and file hashes. The build report and render
state record this context. A worker/backend/runtime change invalidates reuse.
Compare runs bypass cached models. Native `--resume` is rejected because that
mode bypasses signatures; use `--incremental`. Python resume recalculates cases
previously stamped with a native backend.

The complete pipeline tests found nested field-order differences hidden by
ordinary dictionary equality. Adapters now restore the established connection,
source-candidate, alternate-route and diagnostic field order. Native River JSON,
GeoJSON and SVG bytes match Python on eight frozen references and additional
transfer/alternate-route cases. No canonical sorting masks an export difference.

Validation: 4,667 full-suite tests with the freshly built native worker; 641
focused pipeline/adapter tests; an additional four two-river serial/process-pool
checks; 32 Rust tests, rustfmt, Clippy and the installed-wheel smoke test passed.
The source and worker hashes are in
[migration proof](migration-proofs/pipeline-backends-reference-20261014.json).

This is an explicit development/comparison integration. SVG layout/serialization,
RiverModel JSON spelling, PBF loading/subset orchestration, catalogue publication,
connected standing waters and regional finalization still use Python. Large PBF
performance/memory acceptance and an independent native runtime distribution
remain prerequisites for a production default change.
