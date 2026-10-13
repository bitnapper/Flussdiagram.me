# Native structural relation QA

Schema 45 (`--structural-qa`) performs cheap relation checks from raw OSM records
without a rendered model. Native rules cover duplicate river identities, absent
main members, exclusively nested main relations, unknown roles, repeated members,
missing objects, unsupported main Way types and missing Way nodes. Shared native
waterway and inheritance rules retain main pressurised connectors and exclude
structure relations. Finding order, German messages, severities and details match
the Python reference exactly, including empty Wikidata fallback identities.

The API and regional builder accept explicit Python, Rust and compare modes.
Python remains default. Identifier iteration is captured once, preserving
generator inputs during comparison. Invalid references in unselected relations
are not evaluated. No Python QA predicates run in strict Rust mode.

Validation: 85 new tests cover 23 raw-dataset variants, selection and generator
inputs, eight frozen datasets, blocked Python rules, malformed responses and an
end-to-end regional build. Full suite before the final regional integration test:
4,193 passed. All 115 targeted structural and regional QA tests then passed.
Rust formatting, Clippy and all 31 Rust unit tests passed. Model-dependent QA is
a separate remaining migration boundary.
