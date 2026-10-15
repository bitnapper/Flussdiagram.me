# Native source and mouth geometry

Current protocol is 62: main-course event symbols are also native. See
river-svg-event-symbol-migration.md. Earlier protocol/scope descriptions below
record their historical migration stages.

Protocol 61 adds `terminal_geometry` to the existing native render-plan response.
Rust serializes receiver lines, continuation paths, source-waterbody and receiver
area rims, directed mouth co-inflows, source-donor lines and multi-source arms,
including their contained flow chevrons. All three layouts use final native plan
coordinates. Metro multi-source spacing uses native text widths and preserves
wide-name expansion. No projected Python geometry or markup is sent to Rust.

Receiver bank direction, donor flow direction, continuation handling, directed
co-inflow selection and duplicate terminal-lake suppression retain reference
behavior. Unknown direction emits no arrow. Source/mouth rim sweep, number
spelling, fragment order and blank strings are retained. Source-arm fragments
use their list index as transport key, avoiding collisions between repeated IDs.

The Python terminal renderers select the cached native fragment lazily; their
geometry factories execute only on the Python reference path. A capture map
collects the exact existing factories for compare without changing the renderer's
output. Tests block terminal arc/flow helpers while rendering a complete native
SVG containing source formation, source waterbody, donor and mouth receiver.

The adapter checks exact fragment keys, required shapes, XML, IDs, allowed SVG
elements/attributes, numeric path/arc/transform/polygon grammar, finite values and
local clipping references. Compare checks the full fragment mapping. Invalid
responses and compare mismatches fail before writing and retain previous files.

This ports terminal geometry, not complete terminal groups. Accessibility,
labels, links, hitboxes and their layout, internal side-network details, other
symbols, styles, legends, debug cards and document assembly remain Python.
Python remains the default backend. There is no extra worker call, no newly
atomic full-SVG write and no performance claim.

217 new cases cover the corpus, all three layouts, both scales and output forms,
receiver banks/unknown direction, continuations, source waterbodies, directed
mouth co-inflows, duplicate lake suppression, multiple long Unicode source names,
large IDs, blocked Python geometry helpers and invalid-fragment file retention.
The proof records final test counts, source/worker hashes and 96 complete SVG
hashes, also unchanged from the preceding metro-branch stage:
`migration-proofs/terminal-svg-reference-20261015.json`.
