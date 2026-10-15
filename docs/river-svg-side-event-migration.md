# Native events inside side networks

Protocol 65 adds `side_event_symbols` to the existing render-plan response. Each
entry contains a parent branch model index, an event index within that branch,
and the complete SVG glyph. Main-course events, side-network events and legend
events share the native serializer. No Python coordinates or markup are sent to
the worker, and no additional worker call is needed.

Native planning computes the attachment on the side spine or an inner route.
Compact/wide use the short-arm width where applicable. Inner routes project their
start/end distances through the representative path's outlet/inlet ports before
clamping their lane offset. Metro uses its own lane widths and final native y
projection. Missing ports, missing/zero path length and unavailable route indices
retain the existing fallback offset. Integer and floating x coordinates preserve
the exact reference spelling, including fractional lane offsets.

The response uses model indices rather than OSM IDs. The adapter caches glyphs by
parent object identity and event index, preserving distinct objects with equal
Way/event IDs and a shared event object at different branch attachments. Hidden
parents and hidden fish-pass events emit no side glyphs. Metro retains its
existing requirement for a side-stream rejoin before rendering side details.

Validation checks the exact ordered parent/event index list, types, visibility,
XML, IDs, element/attribute allowlists, path/transform grammar, finite coordinates
and nonnegative radii, using the same glyph validator as main-course events.
Compare checks every complete glyph against independently reconstructed Python
reference coordinates. Invalid responses or compare mismatches preserve existing
SVG files. Python still assembles event containers, labels, links and debug cards.

348 new cases cover every event kind and fallback glyph, all layouts/scales,
both sides, ordinary/fractional/tiny/collapsed/reversed/long routes, missing ports,
missing/zero path lengths, route-index fallbacks, large/missing identities,
visibility, duplicate IDs/shared objects, blocked Python serializers and malformed
responses. Complete native SVGs with all side-event kinds and legends work with
Python event, fish and side-event reference helpers blocked.

The proof `migration-proofs/side-event-svg-reference-20261015.json` records final
source/worker hashes, tests, 96 unchanged corpus SVGs and 300 synthetic SVGs byte-
identical to Python and the preceding committed renderer. Internal side-network
paths/flow indicators, remaining labels, links, hitboxes, accessibility, styles,
debug cards and document assembly remain Python. Python stays the default;
there is no performance claim or newly atomic complete SVG write.
