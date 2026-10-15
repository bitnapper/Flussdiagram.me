# Native passage surfaces

Protocol 68 adds `passage_shapes` to the existing render-plan response. Rust
serializes the passage surface rectangles from the final native ordered
placements: x/width, top ordinate, minimum height and clamped corner radius.
The actual placement width retains the nesting-depth cap; height remains at
least one unit and corner radius at most eighteen. Reversed and collapsed
intervals retain the reference treatment. Final metro projections are used.

Response entries contain a passage model index and one SVG shape. The adapter
validates each against the corresponding ordered placement and keeps a tuple of
shapes in that exact order. Equal OSM IDs and repeated/shared passage objects
therefore do not collapse into an identity-keyed cache. Labels, accessible groups,
leaders, hitboxes, links and debug cards remain assembled by Python around the
native shape, preserving the complete SVG byte sequence.

Validation checks the ordered index list and types, a single childless rect,
exact class and attribute set, fixed numeric coordinate grammar, finite values,
positive width/height and a nonnegative radius no greater than eighteen.
Declarations, extra elements/attributes, malformed XML and invalid indices fail
before writing. Compare checks every complete shape string against the isolated
Python reference helper. Invalid replies and compare differences retain old files.
No Python geometry helper runs on the native surface serialization path.

197 new tests cover all passage kinds and a fallback, three layouts, two scales,
both output variants, deep nesting, equal/touching/out-of-range/reversed/tiny/zero
spans, large IDs, duplicate IDs/shared objects, minimum width/height/radius,
blocked Python surface serialization and malformed replies. The proof
`migration-proofs/passage-shape-svg-reference-20261015.json` records final source
and worker hashes, full validation counts, 96 unchanged corpus SVGs and 156
additional surface SVGs byte-identical to Python and the previous committed renderer.

No additional worker request is introduced. Remaining labels, leaders, hitboxes,
links, accessibility, styles, debug cards and document assembly still use Python.
Python stays default; no performance claim or newly atomic complete SVG write.
