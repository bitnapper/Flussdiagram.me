# Branch topology primitives

Schema 26 / `--branch-topology` implements three primitives. `classify` uses
ordered unique main-stem hits, main-index ordering for multiple hits, the first
junction occurrence and the original endpoint/node-count rules. A singleton
main-node Way remains a tributary because the last-node check precedes the
first-node check. OSM direction is not repaired.

`side` shares the native terminal assignment geometry. The previous outer
neighbour wins over the next; missing outer coordinates short-circuit before
main-path lookup. Main-path first visits determine tangents. Coordinates retain
operation order, cosine/radians scaling and strict `abs(cross) < 1e-15`. Finite
extremes can overflow intermediate arithmetic; the historical NaN/right result
remains. No generic geographic or topological correction is introduced.

`connections` deduplicates main hits in Way direction, takes first outlet and
last inlet, divides their existing stem distances by 1000 and sorts by `(km,
role)`. Equal km puts inlet before outlet. Intermediate contacts are not emitted.

`topology_backend` and `--topology-backend python|rust|compare` select these
primitives in normal branch classification, side-network bank assignment and
transfer bank assignment. Python remains default; compare returns the Python
reference only after exact parity. Strict errors do not fall back implicitly.
Overlap grouping is separately selectable through `side-groups-migration.md`.
Metadata, identity, network representative routes, transfer detection and
side-feature assembly remain Python.

Validation: 116 new tests, 150 generated route/geometry combinations, threshold
neighbours, repeated visits, zero/tied/negative distances, large IDs, malformed
requests/responses and blocked Python primitive references. Real PBF full models
cover parent and canal views. All three new boundaries and the prior native
stages are jointly checked against eight frozen full models in three Rust and
three compare runs. See `migration-proofs/three-stages-reference-20261012.json`.

These worker protocols are reference interfaces. Productive full-build native
orchestration and Regional-Build acceptance remain separate work.
