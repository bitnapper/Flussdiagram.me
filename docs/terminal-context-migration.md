# Terminal context assignment

Schema 24 / `--terminal-assignment` assigns the mouth receiver and source donor
from an already proven returning-waterway context. `context_backend` and the
reference CLI's `--context-backend python|rust|compare` are explicit opt-ins.
Python remains the default. Parent proof, area precedence, diversion donor
construction and final source/model assembly remain separate boundaries.

Mouth selection uses sorted parent Way IDs, the first mouth occurrence and a
following node. Missing Ways are skipped. The original local receiver bank
calculation and its missing-coordinate order are retained. Source direction
uses the first junction visit and the previous outer neighbour before the next;
main-path first-visit tangents and the strict `abs(cross) < 1e-15` test remain.
Finite coordinates may overflow intermediates; the original NaN/right result
is retained. Tags are passed through, including empty strings. The receiving
Way ID is returned as provenance and validated by the adapter; it is not a model
field. Worker errors remain errors, with no implicit fallback.

Validation: 103 new Python tests, 23 Rust tests, clippy with warnings denied.
Two real PBF models test both canal directions and block the Python assignment.
Eight frozen full models in three compare runs have no differences. See
`docs/migration-proofs/terminal-context-reference-20261012.json`.

The scoped geometry calculation is also available to subsequent side-branch
migration. Per-stage JSON worker calls remain a reference interface; this is
not a productive full-build switch or a performance claim.
