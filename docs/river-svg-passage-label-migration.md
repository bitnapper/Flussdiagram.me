# Native passage labels and debug triggers

Protocol 70 adds `passage_labels` to the existing render-plan response. Each entry
contains a passage model index and one complete text element in final placement
order. Duplicate IDs and repeated/shared passage objects keep independent slots.
The native serializer uses the same final-coordinate helper as passage leaders
and hitboxes. Metro serializes after final baselines and horizontal overrides.

Rust preserves visible names verbatim, escapes HTML-sensitive characters exactly
like the reference, and applies the existing German passage-kind title fallback
for missing/empty names. Waterbody titles share the legend's existing native table.
Unicode, literal entity text, multiline names and carriage returns keep their
output bytes. The optional debug trigger retains its leading space, local target,
class, information glyph and placement inside the text element. Debug cards remain
Python. Both Python/native plans now retain the debug flag as context so direct
plan comparisons validate the same text mode as complete rendering.

The Python reference helper isolates only text/debug markup. Native rendering
reads cached strings and never invokes Python passage label or debug-trigger
serialization. The adapter validates ordered indices, text ID/class/anchor,
exact attributes, finite fixed-format coordinates, decoded visible text, debug
state, the exact local debug link and the child tspan/glyph. Literal carriage
returns are normalized only for XML validation; serialized bytes remain unchanged.
Compare checks each complete text string. Invalid replies and compare differences
fail before writing and retain existing SVG files.

298 new tests cover all title kinds/fallbacks, empty/null names, quotes, entities,
Unicode, literal markup, tabs/newlines/carriage returns, whitespace-only and long
names, nested/shared/duplicate passages, crowded labels and blocked sides, all
layouts/scales and both debug modes. Complete native passage geometry/text works
with Python surface, leader, hitbox, label and debug-trigger helpers blocked.
Malformed labels, external debug links, wrong glyphs/attributes/anchors/text and
coordinate deviations are rejected. The proof
`migration-proofs/passage-label-svg-reference-20261015.json` records final hashes,
counts, 96 unchanged corpus SVGs and 252 additional complete SVGs byte-identical
to Python and the preceding committed renderer.

No additional worker call is introduced. Accessible passage containers/titles,
debug cards, text/interactions of other layers, links, styles and document assembly
remain Python. Python stays default; no performance claim or newly atomic complete
SVG write.
