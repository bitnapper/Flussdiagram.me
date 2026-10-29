# Python/Rust entry-point boundary

The regional default (`riverfahrplan-regional-build`, Rust engine) imports the
native CLI wrapper without importing the Python regional build, graph,
hydrology or SVG renderer. `--build-engine python` explicitly selects the
reference pipeline.

The single-river CLI (`riverfahrplan`) now loads implementations only after
argument validation:

- Help and argument parsing use shared CLI choices only.
- `--river-json-input` reads the neutral model through `model_io` and renders
  it without importing the OSM pipeline, graph or hydrology. This applies to
  Python SVG output and the `rust`, `native` and `compare` adapter selections.
- Raw OSM input and Overpass still load the existing Python orchestration.
  Its options and the single-river CLI's default Python backend are unchanged.
- The generic worker transport no longer imports NetworkX. NetworkX is loaded
  only when decoding an actual graph response.

This does **not** retire the Python implementation. Saved-model Rust rendering
still uses Python model reconstruction and SVG contract validation; compare
also renders the Python reference. The native defaults generator still obtains
rules from reference modules. Those remaining callers must be separated before
removing the reference implementations or their package dependencies.

No Rust source, embedded profile or build receipt changes are needed for this
step. It does not require a Rust binary rebuild or invalidate native caches.

## Focused validation

`python -m unittest discover -s tests -p test_single_cli_isolation.py -v`

The tests launch isolated interpreters with site-packages disabled and an import
guard for the old pipeline and graph dependencies. They render saved models in
all three layouts, exercise argument errors and generic worker transport, and
check that malformed native SVG responses fail without replacing an existing
output file. The worker in these transport tests is a stub, not the Rust binary.
