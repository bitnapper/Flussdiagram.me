# Native main-stem SVG layer

Current protocol is 60: metro branch paths, tunnel outlines and flow indicators
are also native. See river-svg-metro-branch-migration.md. Terminal branches and
remaining SVG elements stay Python; earlier protocol/scope descriptions below
are historical migration stages.

Protocol 59 added native compact/wide branch paths, underground outlines and
flow indicators; see river-svg-branch-migration.md. The scope statements below
record their respective historical migration stages.

Schema 58 extends the native render-plan response with `main_stem_layer`.
Rust uses its own final plan coordinates to serialize the main river line,
underground main-stem intervals and the contained downward chevron bands.
Clipping rectangles, polygon points, transform angles, IDs, classes, order and
number formatting match the Python reference. A zero-length stem adds no flow
indicator. Existing interpolation/extrapolation and interval order are retained.

The request carries neutral underground interval distances along with the model,
not Python-generated projected coordinates or SVG markup. The same worker call
that computes the plan also writes the layer into its response; there is no
additional process or model-layout round trip for this layer. Compact, wide and
metro use this path under rust/compare through the already integrated pipeline,
regional and saved-model CLI backend selection. Python stays the default.

The adapter validates response shape, XML, permitted SVG elements/attributes,
main-stem and interval identities, x placement and finite line coordinates before
exposing the cached layer to the SVG assembler. Compare additionally compares all
layer strings byte-for-byte with the Python serializer. Invalid data or compare
mismatches stop before the final SVG write and preserve any previous file.
The fragment carries no user-generated names, URLs or styles.

This is the first river SVG serialization boundary. Headers, branch/terminal
paths, events, passages, labels, legends, debug cards, links and styles still use
Python. Horizontal/diagonal branch flow indicators remain Python; the native
chevron primitive is currently used only by the main-stem layer. The entire
river SVG writer is not yet native and its existing file write is not newly
claimed to be atomic. No performance gain is asserted without measurements.

Tests cover all three presets, both scales, eight model cases with added
underground intervals, zero/short stems, reversed and extrapolated interval
endpoints, native execution with blocked Python main-stem/flow helpers and
malformed responses preserving the previous SVG. Exact final counts, source and
worker hashes and reference artefacts are recorded in
migration-proofs/main-stem-svg-reference-20261014.json.
