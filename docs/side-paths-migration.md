# Directed side-network graph and returning paths

Schema 25 / `--side-paths` provides two native modes. `graph` selects flowing
non-main Ways, preserves OSM direction, uses only existing fetched graph edges,
and merges Way IDs without changing node, successor or predecessor order.
An edge's existence is the historical gate; membership of its Way in the base
edge is intentionally not an additional condition. Pressure conduits remain
excluded here. Exclusions and main Ways are explicit inputs.

`paths` accepts the temporary directed graph after the existing returning-canal
orientation. It finds direct main-to-main edges and outlet/interior/inlet paths.
Bidirectional Dijkstra alternates directions, preserves adjacency order and
counter-based ties. First shortest candidate per port pair wins equal lengths.
The adapter sends predecessor order independently of outgoing edge iteration.
Path length uses the interpreter's plain or compensated float sum contract;
the existing native main-path summation implementation is shared.

Alternatives preserve outgoing DFS order, first/last port iteration and the
80-interior-node / 16-alternative bounds. Oversized and cyclic relevant interiors
retain their primary path and diagnostic without alternatives. A 17th unique
alternative triggers `path_limit`; exactly 16 does not. Diagnostic node/Way IDs
are sorted and include the induced graph on ports and relevant interior nodes.

`side_paths_backend` and `--side-paths-backend python|rust|compare` select both
boundaries. Python remains default and explicit fallback. Native errors remain
errors. The adapter audits all edge and route evidence, counts, lengths, ports,
alternative bounds and diagnostics. Compare checks graph node, successor and
predecessor order, edge attributes, path order and diagnostics exactly.

Validation: 108 new Python tests, including 240 generated directed graphs,
equal-length routes, reverse edges, self loops, cycles, isolated nodes, zero
weights, 80/81 nodes and 16/17 alternatives. Two real PBF full models and a
full-model test with both Python graph/search references blocked. Eight frozen
full models remain unchanged in three comparison runs. 24 Rust tests and Clippy
with warnings denied. Proof: `migration-proofs/side-paths-reference-20261012.json`.

Overlap grouping now has a separate native boundary; see `side-groups-migration.md`.
Returning-canal direction proof, relation/identity selection, network metadata,
representative side-route assembly and side features remain Python. This completes graph/search, not the entire side-network
builder. JSON worker calls are a reference boundary, not productive orchestration.
