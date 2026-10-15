# Native main-course event symbols

Current protocol is 63: the complete legend layer is also native. See
river-svg-legend-migration.md. Earlier protocol/scope descriptions below record
their historical migration stages.

Protocol 62 adds `event_symbols` to the existing native render-plan response.
Rust serializes the fixed pictograms for waterbodies, waterfalls, weirs, fords,
bridges, dams, aqueducts, air shafts and mine shafts, the fish-pass glyph and
source/mouth/formation/default circles. It uses native final x/y coordinates,
model identities, established German titles and the existing symbol classes,
path data, transforms and number spelling. Fixed pictogram data now also lives
in Rust source; no Python-produced SVG or geometry is sent to the worker.

Fragments carry their visible model-event index rather than a unique OSM-ID key.
The adapter maps them back by object identity. Distinct event objects sharing
an OSM ID can therefore retain different positions, while repeated references
to the same event retain the same symbol. OSM IDs beyond u64 and missing IDs
preserve their existing spelling and object-type fallback.

Validation checks fragment count/order, model-event indices, XML, symbol IDs,
allowed SVG elements/attributes, numeric transforms and path-command arities,
finite coordinates and nonnegative radii. Compare checks each symbol byte for
byte against `_event_symbol`. Malformed output and compare mismatches stop
before final writing and preserve previous SVGs.

A crowded all-symbol metro fixture also exposed an existing number-type parity
defect: integer-only layout growth was emitted as float plot/height values.
The native planner now tracks the types of both footprint extents and the
winning max operands through row positions and plot growth, preserving Python's
first-equal-operand behavior. The crowded full-SVG regression checks the final
viewBox spelling as well as symbols.

This stage replaces only main-course event symbols. Legend symbols, branch fish
symbols and events inside side-network details still use Python, as do labels,
links, accessibility, hitboxes, styles, debug cards and overall assembly.
Python remains default; no additional worker call, performance claim or newly
atomic complete SVG write is introduced.

The full suite and 990 targeted cases use the freshly built optimized release
worker. Wheel smoke uses the installed host
setuptools (84.0.0) without build isolation.

200 new cases cover all 19 known event kinds and a fallback kind, all three
layouts, both scales, large/missing IDs, repeated IDs/objects, embedded output,
the corpus, complete native SVGs with Python event/fish symbol functions blocked,
and invalid fragment retention. Final source/worker hashes, test counts and 96
full-SVG hashes unchanged from the preceding terminal stage are recorded in
`migration-proofs/event-symbol-svg-reference-20261015.json`.
