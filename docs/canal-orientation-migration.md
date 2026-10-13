# Native inverse orientation of proven returning canals

Schema 40 / `--canal-orientation` nominates adjacent canal identities, resolves
main members and named Way-only components, rejects excluded/conflicting Ways,
checks linear-tree topology and terminal contacts, and emits raw reversal
diagnostics plus precise temporary graph edits. Existing native component/path
selection and the native directed parent proof perform the intervening proofs.
Schema 39 / `--main-path` adds an explicit starting node for that reuse; legacy
schema 9 retains its direction-vote-selected starting node.

The adapter recreates Python set/view iteration from native identity parts and
replays the native edit plan. It does not select identities, components, paths,
trees or parent connections in Python. The original mapped Ways and main graph
are never modified. Co-located unrelated memberships retain their direction.
First weighted component ties, disconnected raw Way fragments, zero-length
path ties and diagnostic/edge insertion order remain unchanged.

`canal_backend` / `--canal-backend python|rust|compare` are explicit and independent.
The standing-water veto uses the separately selected waterbody backend. Python
remains default and explicit fallback; strict native failures do not fall back.

78 new tests cover raw reversals, Way-only and relation-only identities, Unicode
names, contradictory relations, excluded transfers, missing nodes, orphan
segments, co-located unrelated edges, frozen/full inverse models, forced path
ties, blocked Python algorithms and malformed requests/responses.
Three fully native and three compare corpus runs have zero differences.
Proof: `migration-proofs/canal-orientation-reference-20261013.json`.

The expanded worker exposes a reproducible Rust 1.99 multi-CGU Release linker
failure, including in a fresh target directory. The Release profile therefore
uses one codegen unit, which builds successfully with the normal cargo command.
This changes compilation configuration, not a runtime fallback or math tolerance.

Full side-feature assembly, metadata/QA/output generation and productive regional
build orchestration remain separate migration boundaries.
