# Side-network identity and metadata

Schema 28 / `--side-metadata` selects the relation from original outlet Ways,
using matching outlet Wikidata IDs, Wikidata presence, overlap count, name
presence and numeric relation ID. Explicit index duplicates count as repeated
votes; default membership indexing deduplicates Way references per relation.
The chosen relation is not reselected after filtering routes.

Every primary and alternative route must be wholly contained in the selected
relation's raw member-Way set when that set is nonempty. Without relation members,
alternatives must use only primary-route Ways. Raw string references can select
a relation through the normalized index but do not count as numeric membership;
integer-equivalent numeric references retain Python equality. No geometry or
flow direction is repaired here. Original path and alternate objects are retained.

Used Ways are still consumed before the anonymous-multi-Way publication veto,
matching the historical pipeline even when no branch is published. Metadata
retains relation-name priority, exact main-name suppression, sorted outlet-name
fallback, fish-pass priority and sorted Way fallback for type, ref and Wikidata.
Empty tags retain their original `or`/None behaviour. The adapter validates route,
Way, publication and tag provenance; compare also checks relation/path identity.

`side_metadata_backend` and `--side-metadata-backend python|rust|compare` are
explicit boundaries. Python remains default and fallback; strict worker/protocol
errors are not hidden. The Regional-Build is unchanged.

101 new tests cover ranking, partial and rejected routes, string/float/null member
references, empty tags, duplicate index votes, original objects, 100 generated
metadata/membership variations, malformed requests/responses and blocked Python
metadata/relation selection. Real PBFs and eight frozen models retain parity.
All native stages run three times in Rust and compare modes with zero differences.
Proof: `migration-proofs/side-metadata-reference-20261013.json`.

Representative/alternate side-route assembly, side features and final RiverBranch
construction remain Python. No productive full-build or performance claim is made.
