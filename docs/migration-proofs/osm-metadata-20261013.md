# Native OSM metadata reference selection

Schema 43 (`--osm-metadata`) selects public-view OSM references and aggregates
their roles in Rust. Identity and role ordering are exact Python ordering.
Unknown references are omitted. Main events retain their separate node and
boundary references; side events contribute only their own object reference.
Nested side tributaries are intentionally absent, matching the existing view.
Relation selection uses the original relation property ID, while object lookup
uses the dataset dictionary key. No geometry or full model is serialized.

The adapter copies tags from the original dataset objects, preserving opaque
values and key order. `python`, `rust`, and `compare` are explicit modes; Python
remains the default. Pipeline `process` accepts `metadata_backend` and
`rust_command` without switching other processing stages.

Validation: 38 dedicated tests, including all eight frozen river models in Rust
and compare mode, duplicate roles, omitted references, dictionary/property ID
differences, opaque tags, blocked Python collection, and malformed worker
requests/responses. The full suite passed 4,030 tests before the final 11 malformed
protocol tests were added; all 54 targeted metadata and pipeline tests then
passed. Rust formatting and Clippy passed. Productive regional builds are not
switched by this change.
