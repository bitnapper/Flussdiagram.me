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
- Raw OSM input and Overpass use `osm_acquisition` first. Download/cache,
  relation expansion and raw JSON read/write do not import graph, hydrology or
  rendering modules. The processing pipeline is imported only after successful
  acquisition (and optional raw-data output). CLI options and the default
  Python backend are unchanged.
- The generic worker transport no longer imports NetworkX. NetworkX is loaded
  only when decoding an actual graph response.

This does **not** retire the Python implementation. Saved-model Rust rendering
still uses Python model reconstruction and SVG contract validation; compare
also renders the Python reference. Those remaining callers must be separated
before removing the reference implementations or their package dependencies.

No Rust source, embedded profile or build receipt changes are needed for this
step. It does not require a Rust binary rebuild or invalidate native caches.

## Focused validation

`python -m unittest discover -s tests -p test_single_cli_isolation.py -v`

The tests launch isolated interpreters with site-packages disabled and an import
guard for the old pipeline and graph dependencies. They render saved models in
all three layouts, exercise argument errors and generic worker transport, and
check that malformed native SVG responses fail without replacing an existing
output file. The worker in these transport tests is a stub, not the Rust binary.


## Portable profile generation

`scripts/export-native-defaults.py` now composes the profile directly from
shared declarative modules: `feature_specs`, `model_rules`, `pbf_filters`,
`svg_layout`, `native_contracts` and `native_configuration`. The Python reference
imports the same definitions through compatible existing import locations.
The generator no longer constructs a full build plan or imports worker,
graph, hydrology, renderer, NetworkX, Shapely or PyProj modules.

`native_configuration.model_configuration(..., portable=True)` emits the
accepted portable ordering contract, compensated sums and null host-library
bindings. The default executable mode retains the existing host ordering
validation, Python sum-mode detection and GEOS/PROJ runtime discovery. The
preparation helper and persistent worker use this same configuration builder.

Validation includes an isolated interpreter with site-packages disabled and
execution-module imports blocked, an independently composed executable-plan
comparison, and host-binding/validation tests. No generated Rust profile or
Rust source changes are part of this extraction.

At extraction, main already has a stylesheet mismatch: `styles/default.css`
uses continuous transfer lines, while `native-defaults.json` still contains
`.branch-transfer{stroke-dasharray:12 3}`. Both the old and new generators use
the current stylesheet and produce identical output; neither output matches
that older embedded CSS. The existing compiled-profile equality test continues
to expose this mismatch. Regenerating the embedded profile is a separate
behavior change requiring a Rust rebuild and cache-impact assessment.


## OSM acquisition and remaining single-river work

`waterway_selection` owns the shared tag/membership rules used to select main
Ways and request complete side-stream/transfer relations. `graph` re-exports
these definitions; their semantics and ordering are unchanged. `pipeline`
likewise re-exports its former acquisition functions for existing callers.
The new acquisition entry point can use an injected Overpass client without
loading `requests`; the real HTTP client is loaded when needed.

The native single-river backend already computes the model in Rust, but its
existing publication adapters still reconstruct a Python graph for QA/export.
This extraction does not remove that reconstruction or change the default
backend. Removing it requires preserving QA, metadata, GeoJSON, diagnostics
and all individual SVG options through the native publication contracts.
The Python reference algorithms therefore remain until that work is complete.

Focused acquisition tests run with graph/hydrology/rendering and third-party
imports blocked. They cover raw-data round trips, expanded Overpass queries,
cache hits, forced refresh, disabled cache, explicit membership roles and a
CLI input failure before processing imports. Existing CLI, feature and reviewed
graph-reference tests additionally check output behavior.
