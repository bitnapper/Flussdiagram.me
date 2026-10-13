# Ordered grouping of overlapping side paths

Schema 27 / `--side-groups` groups input candidates by shared nodes, including
shared ports. The first matching current group is the target. The new candidate
is appended first, then all other matching groups are appended and removed in
reverse current-group order. This is deliberately not a sorted connected-component
partition: three groups joined by a fourth candidate produce positions `[0,3,2,1]`.
Empty-node candidates stay separate. Duplicate objects and equal-valued candidates
remain distinct input positions. No metadata or route is reconstructed.

The request contains only raw candidate node lists. Rust computes the group
intersections, merge decisions and final ordered positions/node unions. Its
response contains one merge step per candidate and the final group records.
The Python adapter audits every step against the current group node evidence,
including the first matching target and descending merge order, and validates the
final positions and sorted node unions. It replays the returned decisions with
the original candidate objects and Python sets. That replay retains the historical
set insertion/update sequence as well as path identity and opaque payload fields;
it is transition adaptation, not a native replacement of Python container storage.
Compare checks group order, candidate identity/order and set iteration history.

`groups_backend` in `build_river_model` and `--groups-backend python|rust|compare`
in the reference checker select this boundary independently. Python remains the
default and explicit fallback. Native errors, invalid evidence and mismatches
remain errors; no implicit fallback or productive Regional-Build switch is added.

Validation: 95 new Python tests, 200 generated merge histories, bridges across
several groups, target groups after earlier disjoint groups, repeated/empty nodes,
duplicate objects, set hash collisions and signed-64-bit IDs. Malformed requests
and responses are rejected. A blocked Python grouping reference proves native
execution with original objects. Two real PBF full models and eight frozen models
retain parity. All previous native stages plus grouping run three times each in
Rust and compare modes with zero differences. Two new Rust tests (27 total),
rustfmt, Clippy and wheel checks are included. Input/source/worker hashes and
reports: `migration-proofs/side-groups-reference-20261013.json`.

Next boundary: side-network relation/identity and metadata selection, including
whole-route membership filters and representative/alternative route assembly.
Returning-canal inverse proof/orientation, transfers, side features, model assembly
and productive native orchestration remain separate work. Worker calls remain a
reference protocol; no performance gain is claimed for this stage.
