# Native directed transfer detection

Schema 34 / `--transfers` implements complete relation transfer detection:
flowing-member graph construction, weak components, a single directed main-path
contact, external endpoint waterway/identity ranking, directed shortest paths,
first maximal representative choice, bank geometry and branch metadata. It uses
the exact PROJ metric and the already proven native bidirectional Dijkstra.
Pressurised Ways remain excluded from transfer graphs but eligible as external
main-type connectors. Missing nodes and adjacent self segments are skipped.

Member role/destination tags are hints, not proof. Multiple contacts and returning
relations are not guessed as transfers. Destination fills only an unnamed first
opposite endpoint when no endpoint already matches; existing names are retained.
Relation/Way empty-string fallbacks, exact main-name suppression and sorted
representative/consumed Way IDs remain unchanged. Transfer following is direct
and non-recursive.

The two-phase adapter sends raw dataset/result data plus this interpreter's
member-set-difference iteration, independently audited by Rust. Rust returns
prepared graphs and ordered native weak-component discoveries. The adapter only
reconstructs NetworkX component view/copy node order for equal-length routing;
Rust then performs contacts, metadata, route selection and branch construction.
No Python detector, relation graph, external selector, path or geodesic routine
is a fallback in strict native mode.

`transfers_backend` and `--transfers-backend python|rust|compare` are explicit.
Python remains default/fallback; strict errors remain errors. This is still a
reference protocol, not productive large-dataset orchestration or a speed claim.

134 new tests cover both river views, mapped reversals, missing opposite rivers,
pressurised cases, roles/names/references, returning and through contacts, cycles,
competing external identities, 80 generated metadata variants, real PBF full
models, blocked Python algorithms and malformed requests/responses. Eight frozen
models retain parity with all native stages in three Rust and three compare runs.
Proof: `migration-proofs/transfers-reference-20261013.json`.

Canal inverse orientation, side features and final source/model assembly remain
separate boundaries. Regional-Build stays Python.
