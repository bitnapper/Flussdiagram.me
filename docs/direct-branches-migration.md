# Native complete direct main-stem branch assembly

Schema 42 / `--direct-branches` selects eligible unconsumed flowing Ways,
removes only adjacent duplicate nodes, classifies main contacts, checks every
side-stream segment for its own mapped membership, suppresses unproven mouth
stubs, ranks relation metadata, derives local side/through-running contacts,
emits directed ports and builds branch metadata/QA flags in original Way order.

Missing side segments remain diagnostics even when the resulting mouth contact
is suppressed. No false rejoin is created. Non-adjacent revisits, singleton
contacts, empty names/references/IDs, source-end contacts and original raw OSM
Ways retain their previous semantics. Pressurised Ways are not direct branches.

The native topology primitives and single-Way relation ranking are shared with
existing boundaries rather than maintaining a second policy. The independently
selected underground detector is applied to newly constructed branches using
the selected original Way/relation. Existing model objects and raw data are not
modified by this selection boundary.

`direct_branches_backend` / `--direct-branches-backend python|rust|compare` are
explicit. Python remains default/fallback and strict failures never fall back.
Native complete assembly owns classification, side and port decisions; the
topology backend still applies to the explicit legacy assembly path.

108 new tests cover directed branches, interior crossings, broken/foreign
segment evidence, suppression, repeated/missing nodes, metadata fallbacks,
exclusions, blocked Python algorithms and malformed protocols. The full suite
passes 4,003 tests; 363 targeted tests, 31 Rust tests, Clippy and rustfmt pass.
Three fully native and three compare corpus runs have zero differences.
Proof: `migration-proofs/direct-branches-reference-20261013.json`.

Metadata/QA/output generation and productive single-process regional-build
orchestration remain separate migration boundaries. Python is not switched as
the productive default by this change.
