# Exact native geodesy for feature projection

Active crossing schema 37 and structure schema 38 accept raw segment endpoints
and the selected PROJ runtime, not Python-calculated segment lengths. The shared
native preparation calls the same verified PROJ geodesic C API as native graph
and underground detection. Projection and kilometre arithmetic are unchanged.

Missing libraries, mismatched versions, duplicate nodes, missing endpoints and
injected lengths are strict errors. Explicit legacy schemas 14/15 retain their
supplied-metric contracts, but active adapters never select them or fall back.
The existing bundled-PyProj/PROJ-9 runtime restriction is unchanged.

36 new tests compare raw/native and explicit legacy exact-metric responses,
reject invalid runtimes and segment contracts, block Python geodesic inverses
on full primary/alternate side models, and retain frozen model parity. Existing
decimal-rounding tests now inject controlled zero lengths into the explicit
legacy worker protocol instead of expecting native geodesy to execute a Python
mock. Real geometric inputs are tested independently.

Three fully native and three compare corpus runs have zero differences.
Proof: `migration-proofs/feature-geodesy-reference-20261013.json`.

Python remains default and explicit fallback. Inverse canal orientation,
complete side-feature assembly, metadata/QA/output generation and productive
regional-build orchestration remain separate migration boundaries.
