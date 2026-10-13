# Native point features on side routes

Schema 36 / `--path-events` reuses the shared ordered native point rules without
creating terminal events. Unlike main-path schema 12, side selections allow
nonzero, unordered distances and an empty selection. IDs remain unique and
stations finite/nonnegative. Request node order preserves the existing side-node
set iteration and event tie order.

The events backend now applies to side points. Existing structure and crossing
backends are passed through to both primary and alternate side routes. Main/side
event deduplication, projection to the side spine, physical distances and route
indices retain their previous rules. Existing backend defaults remain Python;
strict native errors do not trigger fallback.

66 new tests cover every feature rule, competing rules, Unicode labels, large
IDs, unordered/tied distances, empty selections, alternate routes, mapped side
weirs/dams/bridges, blocked Python selectors, invalid requests and frozen models.
The full suite passes 3,640 tests; three native and three compare corpus runs
have zero differences. Proof: `migration-proofs/side-point-features-reference-20261013.json`.

Side-route distance assembly, event association/deduplication, tributary selection
and final side layout remain Python. The existing structure/crossing adapters
still prepare exact geodetic segment metrics in Python; this change makes no
claim of full native side-feature assembly or end-to-end speed.
