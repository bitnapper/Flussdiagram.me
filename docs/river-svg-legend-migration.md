# Native complete legend layer

Protocol 63 adds `legend_layer` to the existing native render-plan response.
Rust serializes the entire legend: container/title, main-course line and arrows,
branch rows, fish and side-stream samples, passage swatches, event pictograms,
receiver/source-waterbody/source-donor samples and all caption text. It uses
native ordered kind lists and final top/plot values; no Python-produced layout,
text rows or SVG markup is sent to the worker. Disabled legends return an empty
list and add no markup.

The main-course and legend event pictograms share the native symbol serializer
with an explicit ID/CSS prefix. German event titles share one native table.
Receiver/passage titles and row ordering match the reference. Integer versus
floating ordinate spelling follows the native dimension types and the existing
Python-compatible number formatter, including metro padding and wide source
formation layouts. IDs, transforms, clipping polygons and line widths remain
byte-identical to the reference.

The Python legend block is extracted verbatim into a reference helper; the
assembler reads the cached native strings under rust/compare. Compare checks the
whole legend string sequence. Validation checks enabled/disabled state, XML,
container identity, expected text-row count/classes, unique legend-prefixed IDs,
allowed elements/attributes, numeric SVG path/transform/polygon grammar, finite
coordinates, nonnegative sizes and local clip references. Malformed responses
and compare mismatches fail before writing and retain previous SVG files.

296 new cases cover eight corpus models, all three layouts, both scales and
output variants, all event/passage kinds and fallback rows, branch samples,
receiver directions, source waterbody/donor/formation configurations, mixed
legends, disabled legends, blocked Python legend/symbol/flow helpers and malformed
responses preserving previous files. Full native SVGs with all event kinds and
legends remain byte-identical with those Python helpers blocked.

Legends are now native, but branch fish symbols and events/paths inside side
networks still use Python, as do remaining labels, links, hitboxes, accessibility,
styles, debug cards and overall assembly. Python stays the default backend.
There is no additional worker call, performance claim or newly atomic complete
SVG write. Counts, source/worker hashes and 96 complete SVG hashes unchanged from
the preceding event-symbol stage are recorded in
`migration-proofs/legend-svg-reference-20261015.json`.
