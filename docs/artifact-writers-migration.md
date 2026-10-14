# Native GeoJSON and manifest file writers

Rust now serializes and writes the existing GeoJSON and manifest artifacts.
Schema 50 writes river GeoJSON, schema 51 writes a manifest; the existing
read/build requests remain available. Schema 49 is a JSON compatibility probe.
Field order, UTF-8 escaping, integer/float distinction, signed zero and Python's
float exponent notation are preserved. Tests compare bytes, including 100,000
random finite float bit patterns and exponent boundaries.

The adapter requests a temporary artifact beside the destination. Response
decoding, and in compare mode model and byte comparison, must succeed before
an atomic replacement publishes the file. Worker errors, corrupt responses,
missing files and comparison differences preserve the previous artifact and
remove temporary files. Python remains the default and explicit fallback.

This completes the interrupted implementation from PR #418. Its recovery patch
is replaced with executable source and tests; the original checkpoint remains
in Git history. CI runs the complete suite with the native worker on Python
3.10, 3.12 and 3.14, avoiding omitted tests in a manually maintained file list.
Rust formatting and Clippy also run in CI.

Validation: current main's 3,486 tests passed with a native worker; the completed
stack passes 4,629 tests. All 247 focused artifact tests pass against a fresh
release build; 32 Rust tests and Clippy pass. See
[migration proof](migration-proofs/artifact-writers-reference-20261014.json).
The predecessor CI retry failed before any steps executed; this is not a
successful CI acceptance, and these changes must not be merged on that basis.

Remaining boundaries include the RiverModel serializer, catalogue tiles,
connected standing waters, render/layout code, persistent native execution and
regional orchestration. This change does not switch production defaults.
