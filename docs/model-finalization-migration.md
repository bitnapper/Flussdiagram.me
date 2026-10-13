# Native source and model finalization

Schema 35 / `--model-finalize` covers terminal diversion receiver construction,
source-kind precedence and donor source overrides, Way-only river identity
updates, and stable event/branch ordering. The adapter applies index permutations
and identity updates to the original model objects; no opaque feature fields are
reconstructed or lost. Without a donor, the existing source descriptor object
is retained even when its kind is named_source or spring and model source_kind
is point. Donor overrides clear source subtype as before.

Empty mapping values remain valid unique identities. Missing values block a
branch identity update; existing truthy river/Wikidata IDs and every non-null
relation ID (including zero) block it. A Way mouth may explicitly receive None.
Same-station ties retain input order, including negative zero and absent/zero IDs.
UTF-8 ordering retains Python Unicode string ordering for object types.

`finalize_backend` and `--finalize-backend python|rust|compare` are independent.
Python remains default and explicit fallback. Strict protocol errors are errors;
no automatic fallback. This reference protocol does not yet replace productive
regional build orchestration or claim end-to-end performance.

88 new tests cover identities, source precedence, donor fields, original object
identity, blocked Python plans, invalid protocols and eight frozen models.
Three fully native and three compare corpus runs show zero differences.
Proof: `migration-proofs/model-finalization-reference-20261013.json`.

Inverse canal orientation, side-feature assembly, metadata/QA/output generation
and regional build orchestration remain separate Python boundaries.
