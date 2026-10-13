# Native terminal standing-water veto

The terminal-parent proof now passes the independent waterbody backend through
to the existing schema 19 standing-area selector. With both stem and waterbody
backends set to Rust, neither the Python parent proof nor Python standing-water
geometry executes. An area at either terminal vetoes both a candidate connection
and its diagnostics, including incomplete or ambiguous parent candidates.

Python remains default and explicit fallback. Strict native geometry errors are
not hidden. No new geometry or terminal protocol is introduced. Canal inverse
orientation remains a separate Python boundary.

34 tests cover inside/boundary points, flowing-area exclusion, missing rings,
ambiguous/incomplete parents, full models and eight frozen references in Rust
and compare mode. Three full-native and three compare runs have zero differences.
Proof: `migration-proofs/terminal-water-veto-reference-20261013.json`.
