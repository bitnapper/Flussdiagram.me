# Native side-tributary paths and flow indicators

Protocol 67 adds `side_tributary_geometry` to the existing render-plan response.
Each entry identifies a parent branch model index and a child index, followed by
its ordered SVG path/flow fragments. Parent/child objects with equal Way IDs and
shared child instances retain their reference positions. Visibility uses the
existing unnamed-tributary and fish-pass filters.

Native child attachment coordinates reuse the inner-route lane offsets, including
fractional offsets and missing-route fallbacks. Spine children retain the 58-unit
length and inner-route children the 32-unit length in compact/wide. Flat child
paths preserve the reference tributary class and incoming arrow regardless of
child kind. Metro serializes after labels are finalized and uses their actual
outer endpoints, preserving kind/transfer directions. Existing fish-pass and
underground child behavior remains unchanged; this stage adds no new pictograms
or tunnel treatment for child objects.

Python reference helpers isolate only the path and flow fragments. The native
renderer reads cached strings while retaining Python labels, hitboxes, links,
accessibility containers and debug cards. Compare checks every child fragment
against Python reference geometry. The adapter checks the exact ordered visible
parent/child indices, XML, path IDs/classes, allowed numeric SVG elements and
attributes, path/transform/polygon grammar, finite coordinates, unique flow IDs
and local clips, reusing the branch-fragment validator. Malformed replies or
compare differences preserve existing files.

239 new cases cover thirteen attachment/route configurations, all three layouts,
two scales and both sides, long crowded labels, large IDs, missing ports/lengths,
fallback lanes, reference child kinds and transfer roles, duplicate IDs/shared
objects, unnamed/fish/parent visibility and malformed replies. Complete native
SVGs with several children work with Python child and flow serializers blocked.

The proof `migration-proofs/side-tributary-svg-reference-20261015.json` records
source/worker hashes, final counts, 96 unchanged corpus SVGs and 186 additional child
SVGs byte-identical to Python and the previous committed renderer. No additional
worker request is introduced. Remaining labels, hitboxes, links, accessibility,
passage markup, styles, debug cards and overall SVG assembly remain Python.
Python stays default; no performance claim or newly atomic complete SVG write.
