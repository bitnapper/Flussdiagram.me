# Native compact/wide branch geometry

Current protocol is 60: metro branch paths, tunnel outlines and flow indicators
are also native. See river-svg-metro-branch-migration.md. Terminal branches and
remaining SVG elements stay Python; earlier protocol/scope descriptions below
are historical migration stages.

Protocol 59 extends the native render-plan response with `branch_geometry` for
compact and wide. The same worker call computes and serializes direct branch
paths, waterway-contact crossings, side-network spines and ports, underground
outlines/intervals and contained directional chevrons. Distances and connection
roles come from the model, not Python-generated projected geometry or markup.
Metro returns null for this field; its diagonal branch serializer stays Python.

The original short-arm threshold uses proportional reference length even in
uniform presentation. Connection ordering, repeated node resolution, sorted
unique port positions, representative directed spine endpoints and the absence
of arrows for unknown direction are preserved. Fully underground branches use
the whole path; partially underground side streams use their interval paths.
Existing integer x spelling and two-decimal projected coordinates are retained.

The adapter checks ordered branch identities, XML, allowed elements/attributes,
path identities, numeric path/transform/polygon grammar, finite coordinates and
local clip references. Fragment lookup uses Python object identity, preserving
distinct branch objects with the same OSM way ID. Compare checks every serialized
string against the extracted Python reference helper. Invalid responses stop
before file writing and preserve an existing SVG.

The native fragment replaces path and flow emission in the compact/wide branch
loop. Python still computes geometry needed by interaction hitboxes, labels and
fish-pass symbols, and writes those elements, accessible containers, debug cards,
side-network details and terminal branches. This is not a complete branch-layer
or document-writer migration. Main-stem SVGs remain native in all three layouts;
Python remains the default backend. No additional worker call or performance
claim is introduced.

Tests cover corpus SVGs and directed side networks, short and collapsed arms,
multiple/missing/duplicate ports, extrapolated tunnel intervals, full tunnels,
fish passes, contact crossings, transfers, IDs beyond u64, duplicate way IDs,
blocked Python serializers and invalid fragments preserving previous files.
The proof records final test counts, source/worker hashes and 96 complete SVG
hashes, including comparison to the previous main-stem stage's unchanged output:
`migration-proofs/branch-svg-reference-20261014.json`.
