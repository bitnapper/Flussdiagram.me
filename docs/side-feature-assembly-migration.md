# Native complete side-feature assembly

Schema 41 / `--side-feature-assembly` computes sequential primary distances,
interpolates alternative routes with the reference sum mode, classifies direct
side point features from shared rules, selects directly connected tributaries
and their relation/Way metadata, projects standing-water and structure/crossing
features onto the side spine, deduplicates their identities across parents,
and returns stable event/tributary order plans.

Physical distances remain distinct from main-stem layout kilometres. First
matching alternate route, last matching role port, setdefault interpolation,
relation-ranking ties and empty-string metadata fallbacks retain their existing
semantics. Pressurised Ways are not side tributaries. Invalid zero-length
alternate evidence with no interior distance is rejected, not assigned an
invented coordinate.

The adapter retains interpreter side-node set order and independent event/child
list ownership. Native ordering tracks shared list state across parent visits,
including repeated references to the same branch. Original branches, existing
events/children and mutable list objects are preserved when applying plans.

Existing passage/polygon, structure/crossing and underground selectors remain
independently selectable. The adapter only supplies their native physical-route
plans, gathers results and applies the native assembly plan; cheap area-envelope
candidate lookup is reused. Direct side-point classification belongs to this
assembly boundary and no longer calls the Python classifier in strict mode.

`side_features_backend` / `--side-features-backend python|rust|compare` are
explicit. Python remains default/fallback and strict failures never fall back.
This reference protocol is not productive single-process regional orchestration
and makes no end-to-end speed claim.

141 new tests cover feature rules, metadata/identity ranking, primary/alternate
distances, existing objects, independent shared-list aliases, full models,
blocked Python algorithms and corrupt protocols. The full suite passes 3,895
tests; 31 Rust tests, Clippy, rustfmt and wheel smoke checks pass. Three fully
native and three compare corpus runs have zero differences.
Proof: `migration-proofs/side-feature-assembly-reference-20261013.json`.

Direct main-stem branch assembly, metadata/QA/output generation and productive
regional-build orchestration remain separate migration boundaries.
