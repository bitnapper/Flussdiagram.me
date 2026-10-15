# Native passage leaders and pointer targets

Protocol 69 adds `passage_interactions` to the existing render-plan response.
Each ordered placement has its model index and a pair of SVG strings: optional
label leader and required invisible interaction hitbox. The existing native
passage surface remains separate. Duplicate OSM IDs and repeated/shared objects
retain their placement slots rather than being merged by identity.

Rust uses the final native label side, baseline, horizontal override and optional
placement label offset. The leader ends four units before the label and is
omitted when its vertical difference is below half a unit. The pointer target
always connects the surface edge to the label position and retains its exact
class, ID and aria-hidden attribute. Metro serializes this cache after its final
label collision search and x overrides; serializing the earlier common-plan
positions would create incorrect pointers on crowded diagrams.

The Python reference extracts the two original fragments without changing their
order or the empty-string leader slot. Rust rendering reads cached strings and
skips Python surface, leader and hitbox serializers for passages. Labels, debug
cards and accessible passage containers remain assembled by Python.

The adapter validates the exact ordered model indices, the two-string structure,
optional/required fragments, a single childless path, IDs/classes, exact allowed
attributes and aria-hidden value, fixed numeric M/L grammar and finite coordinates.
Compare checks every complete pair against Python geometry computed from final
reference labels. Invalid replies and compare differences preserve old files.

160 new cases cover nested/tiny/equal-span/duplicate/shared passages, crowded
labels with nearby events, blocked label sides, all layouts/scales and output
variants, hidden and visible leaders, blocked Python geometry helpers and malformed
visible leader/hitbox replies. The proof
`migration-proofs/passage-interaction-svg-reference-20261015.json` records final
source/worker hashes, counts, 96 unchanged corpus SVGs and 108 additional complete
SVGs identical to Python and the preceding committed renderer.

No additional worker call is introduced. Remaining text, leaders/hitboxes of
other layers, links, accessibility containers, styles, debug cards and overall
assembly stay Python. Python remains default; no performance claim or newly
atomic complete SVG write.
