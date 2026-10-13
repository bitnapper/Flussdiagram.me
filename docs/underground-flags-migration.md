# Native geodetic underground flags

Schema 31 / `--underground-flags` evaluates direct Way tunnel length, connected
relation tunnel sections and their short-circuit OR. Raw nodes, Ways, member roles
and references are passed to Rust. Way geometry deliberately bridges missing
nodes after filtering; relation geometry skips individual missing-node segments.
Excluded side_stream/anabranch/tributary roles, repeated nodes, duplicate/reversed
edges, disconnected components and first successful Way short-circuit are retained.

A tiny owning C-ABI wrapper uses the selected PyProj PROJ 9 library's geod_init
and geod_inverse with the reference ellipsoid a/f. PROJ version equality is checked;
missing libraries/symbols or mismatches fail strictly. It retains the library and
bundled dependency handles. This avoids the demonstrated 150-metre threshold
change from a sub-nanometre difference in a separate inverse implementation.
ABI sources: [PROJ geodesic.h](https://github.com/OSGeo/PROJ/blob/master/src/geodesic.h)
and [PROJ proj.h](https://github.com/OSGeo/PROJ/blob/master/src/proj.h); PyProj's
installed `_geod.pyx` initializes and calls the same public functions.

Rust builds the relation graph and native schema-8 component detection is reused.
The adapter reconstructs only NetworkX view iteration configuration, including
component set insertion order; it does not calculate geodesics or components.
Rust then performs the interpreter's plain/compensated sums and threshold choice.
The Way-success short-circuit prevents evaluating malformed unused member refs.
The proof adapter requires a unique bundled PyProj PROJ runtime; wider source/system
installation discovery and standalone native runtime packaging are separate work.

`underground_flags_backend` and `--underground-flags-backend python|rust|compare`
are explicit opt-ins. Python remains default and fallback. Geometric Way/relation
flags and mapped main/side runs are now separately native and jointly testable.
Regional-Build orchestration remains Python.

73 new tests cover direct and relation flags, 300 generated inverse vectors with
exact and adjacent-ULP thresholds, 30 disconnected graph/view histories at exact
component-sum thresholds, metadata roles/references, missing/repeated nodes,
short-circuit behaviour, runtime failures and malformed requests. Blocked Python
flags/tag/geodesic functions prove native execution. Real PBFs and eight frozen
models retain parity; all stages run three times in Rust and compare modes.
Proof with source, worker and actual PROJ library hashes:
`migration-proofs/underground-flags-reference-20261013.json`.

The ordinary Rust graph metric still uses its prior inverse implementation at
this snapshot. Reusing the exact C runtime for that boundary is the next step.
