# Native inner side-route paths and flow indicators

Protocol 66 adds `side_route_geometry` to the existing render-plan response.
Each entry contains the parent model index, the complete ordered SVG fragments
for its inner routes, and typed route-index/lane-offset pairs. Main side-arm
paths and side-event symbols were native already. This stage migrates the inner
parallel routes and their flow indicators; child tributary geometry remains Python.

Rust projects each route's start/end distance through the representative path's
outlet/inlet ports and the final native y projection. Side-event attachments and
route geometry share that calculation. Compact/wide draw orthogonal routes;
metro clamps both diagonal elbows so tiny and reversed spans retain their
reference orientation. Native chevrons use the existing clipped serializer for
the parallel spine and metro inlet/outlet segments. Collapsed spines emit no
vertical arrow, and empty connection arrows retain the reference string order.
Large OSM Way IDs and complete ordered Way lists remain exact decimal strings.

The Python route block is extracted into a reference helper. The native renderer
reads cached route fragments and lane offsets, so it does not call Python route,
elbow or flow serializers. Typed offsets remain available to Python child labels,
hitboxes and other side details. Compare checks every fragment and offset, including
integer versus floating spelling. The adapter checks ordered parent/route indices,
render eligibility, path/Way identities, XML/attribute allowlists, numeric path,
transform and polygon grammar, finite coordinates, unique IDs and local clips.
Invalid replies and compare mismatches fail before writing, preserving old files.

255 new tests cover eighteen route configurations, three layouts, two scales and
both sides, reversed intervals/ports, out-of-range distances, tiny/collapsed/long
routes, duplicate ports, missing ports/length/routes, large Way lists, many routes,
shared route objects and repeated parent IDs. Complete native SVGs with multiple
routes render byte-identically with Python route/elbow/flow helpers blocked.
Malformed fragments, Way IDs, clips, offsets and compare deviations are rejected.

The proof `migration-proofs/side-route-svg-reference-20261015.json` records final
source/worker hashes, tests, 96 unchanged corpus SVGs and 216 route SVGs identical
to Python and the preceding committed renderer. No additional worker call is
introduced. Child tributary paths/arrows, remaining labels, links, accessibility,
hitboxes, styles, debug cards and document assembly still use Python. Python
remains default; no performance claim or newly atomic complete SVG write.
