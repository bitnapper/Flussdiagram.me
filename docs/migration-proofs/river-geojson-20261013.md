# Native river GeoJSON feature assembly

Schema 47 (`--river-geojson`) assembles the source-to-mouth main stem and every
mapped diagram feature in Rust. It preserves event fallback references, branch
and source-branch relation geometry precedence, side routes, direct side children,
side events, passages and terminal waterbodies. Relation traversal is cycle-safe,
depth-first and ordered by member appearance. Missing nested relations and unmapped
Ways retain their omission behavior; mixed polygon/line groups remain collections.

The compatibility adapter validates coordinate and identity provenance and
restores established JSON field order. Original integer/float coordinate types,
signed zero and exact float values survive transport. The existing Python JSON
writer remains the compatibility serializer; native geometry and feature selection
do not call Python geometry helpers. Pipeline `geojson_backend` is independent of
QA and metadata backends. Python remains the default.

Validation: 102 new tests cover 29 model variations in both native modes, eight
frozen models, raw geometry mixtures, nested relation cycles, missing fragments,
all exported diagram roles, byte equality, 2,048 extra random coordinate pairs,
blocked Python geometry helpers, incomplete main paths, malformed protocols and
pipeline export. All 139 targeted GeoJSON/manifest/web tests passed. Rust formatting,
Clippy and 31 Rust unit tests passed. The full suite passed all 4,401 tests.
