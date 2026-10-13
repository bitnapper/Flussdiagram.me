# Side-network representative routes and alternative sections

Schema 29 / `--side-routes` assembles ordered outlet/inlet contacts, selects the
first maximal-length representative, the first route containing the junction,
and the alternate side-spine sections. Shared-node and endpoint rules, physical
sequential distances, first-node slice boundaries and `(start,end,Way IDs)`
deduplication retain the original behaviour. Equal representative lengths do not
replace the first candidate. Equal km sorts inlet before outlet.

The adapter sends raw paths, alternatives, graph edges, main station indices and
distances. It also sends the interpreter's port-set iteration order, needed for
stable station-index ties. Sorting and selection remain native. Original
representative candidate and side-path node-list objects are returned by validated
positions; no candidate metadata is reconstructed. New alternate sections retain
raw kilometre values and sorted Way IDs. The adapter validates graph/route/port
and distance provenance. Compare checks values and original object identities.

`side_routes_backend` and `--side-routes-backend python|rust|compare` select the
boundary. Python stays default and explicit fallback; strict worker failures do
not fall back silently. RiverBranch construction, bank geometry (separately native
through topology), side features and Regional-Build orchestration remain separate.

78 new tests, including 150 generated weight/order cases, cover repeated visits,
first-maximal ties, reversed and duplicate alternatives, zero spans, equal km,
station ties, sequential float accumulation, malformed requests/responses and
blocked Python assembly. Real PBF models and eight frozen full models retain
parity. All native stages are checked in three Rust and three compare runs.
Proof and hashes: `migration-proofs/side-routes-reference-20261013.json`.

This is a reference protocol, not a productive full-build or performance claim.
