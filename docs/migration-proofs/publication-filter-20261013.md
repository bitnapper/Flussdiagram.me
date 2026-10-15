# Native model publication and consumption filters

Schema 35 adds `filter` and `prune` modes without changing donor or finalization
requests. Rust decides whether an uncertain parent may be published as a proved
full-length side stream. It requires the exact endpoint pair and excludes only
branches whose complete contact set is contained in the two endpoints. Interior
contacts and separate branches remain present. Boolean and floating numeric IDs
retain Python equality; numeric strings do not become numeric evidence.

Rust also removes consumed source Ways and all physical aliases of the selected
donor. Owner indices are compatibility object-identity data, not inferred river
identity. The adapter applies ordered keep indices to the original branch objects.
Hydrology uses the existing independent `finalize_backend`; Python remains default.

Validation: 83 new tests cover 20 publication cases and 10 consumption/alias cases
in both native modes, all eight frozen models, blocked Python filters and invalid
permutations. All 171 targeted tests and the full suite of 4,484 tests passed.
Rust formatting, Clippy, 31 Rust unit tests and wheel smoke testing passed. Eight
reference models were checked in three fully native and three compare runs with
zero differences; the native report is saved beside this proof.
