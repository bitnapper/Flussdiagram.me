# Exact reference geodesy for native graph construction

The current Python adapters now request schema 32 (raw graph) and schema 33
(PBF graph) with an explicit PROJ runtime and WGS84 ellipsoid contract. Graph
construction reuses the owning PROJ C wrapper proven by underground flags.
Kantenlängen now match the reference exactly; `assert_graph_equivalent` rejects
single-ULP differences instead of accepting the former one-micrometre tolerance.
Graph topology, insertion order, main-Way membership and direction votes are
unchanged. No Python inverse call is executed.

Legacy bare worker schemas 6/7 remain explicitly compatible with their original
separate inverse implementation. They cannot silently replace modern schemas:
32/33 require their runtime configuration, and a missing/mismatched library is a
strict error. The ordinary adapters always use 32/33. Runtime discovery currently
uses the same unique bundled PyProj library as underground flags; standalone
runtime packaging remains a later productive integration step.

Eight new tests cover 900 generated inverse vectors, exact raw/PBF edge weights,
real encoded PBFs, blocked Python inverse calls, strict runtime failure and
one-ULP corruption. The full suite has 3,318 Python tests; native tests, rustfmt
and Clippy pass. All existing native stages still preserve the eight frozen models
in three Rust and three compare runs. Proof:
`migration-proofs/exact-graph-geodesy-reference-20261013.json`.

Python remains default and explicit fallback. The Regional-Build is unchanged.
