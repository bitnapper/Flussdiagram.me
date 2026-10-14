# Native metro branch geometry

Current protocol is 61: source/mouth terminal paths, waterbody rims and flow
indicators are also native. See river-svg-terminal-migration.md. Earlier scope
and protocol descriptions below record their historical migration stages.

Protocol 60 extends `branch_geometry` to metro. The native metro planner uses its
final label endpoints, final projection, model connection roles and directed path
nodes to serialize branch paths, waterway-contact crossings, side-network ports
and spines, underground intervals and clipped chevrons. Fragments travel in the
existing render-plan response, without another worker process or request.

The serializer retains the two-port continuous path when no inner routes or
tributaries require subpaths. Tunnel intervals clip the real diagonal connectors
and spine segment-by-segment, preserving segment order and shared joins. Fully
underground branches retain their entire path. Reversed, disjoint and zero-width
intervals retain reference behavior, including empty tunnel paths and blank flow
fragments. Outlet/inlet directions, representative spine direction and transfer
source/destination direction match the existing renderer.

The common adapter now requires the ordered branch fragment list for all three
layouts. It validates XML, element/attribute whitelists, branch/path identities,
numeric path/transform/polygon grammar, finite coordinates and local clip links.
An empty path is allowed only for metro underground outlines, because a tunnel
interval can have no intersection with the drawn geometry. Compare checks each
fragment string against the extracted Python metro serializer. Invalid output or
compare mismatches stop before final writing and retain an existing file.

This ports metro path/flow serialization, not the complete branch layer. Python
still assembles accessible containers, interaction hitboxes, fish symbols,
labels, links, terminal branches, internal side-network details and debug cards.
It still computes coordinates/paths required by those remaining elements.
Python remains the default backend; no performance gain or newly atomic complete
SVG write is claimed.

141 new tests cover the eight-case corpus, both scales/sides, embedded exports,
network ports and tunnel transitions, short/collapsed arms, large/repeated IDs,
object reuse, known label/detail regressions, transfer direction, blocked Python
geometry/flow helpers, and malformed output preserving existing files. Missing
port-role geometry is tested with debug disabled, retaining the existing debug
card's requirement for a role key. Final source/worker hashes, test counts and
96 full SVG hashes (also unchanged from the previous stage) are recorded in
`migration-proofs/metro-branch-svg-reference-20261015.json`.
