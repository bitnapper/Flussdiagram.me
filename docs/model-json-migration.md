# Native ordered RiverModel JSON writing

Schema 52 transports a tagged tree with ordered object entries. Rust serializes
all values and writes the file; the adapter only projects dataclasses and preserves
input order. Integer text stays lossless beyond 64 bits. Float spelling, signed
zero, UTF-8 escaping, scalar dictionary keys and nested metadata match Python.

The model JSON backend follows the explicit model backend; a Python API override
remains available. Python stays the default. Native outputs require finite floats.
A temporary sibling artifact is decoded and, in compare mode, checked byte for
byte before atomic publication. Failure preserves the existing destination.

61 focused model writer and complete-pipeline tests pass, including eight frozen
references, roundtrips, 10,000 float bit patterns, free metadata and publication
failure probes. Python transport JSON is distinct from artifact serialization.
