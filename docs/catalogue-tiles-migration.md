# Native browser index and catalogue tiles

Schema 53 clips line and polygon geometries using the same GEOS C runtime as
Python, preserves feature order, drops boundary-only pieces and creates compact
browser rows. Rust serializes files and computes SHA-256 tile names. Source IDs,
Q/R/W links, arbitrary detail directories and standing-water rows are preserved.

The adapter validates file hashes, identities and index structure before
publication. Tiles are installed before atomic index replacement; the preceding
tile generation remains available for clients using the old index. A failed native
request/comparison leaves the published generation intact. Compare uses separate
staging directories and compares all bytes. The default remains Python.

31 native/reference tile tests pass, covering negative cells, exact boundaries,
signed zero, multipart/collection lines, polygons, islands, two retained versions,
40 generated geometries and invalid responses. Regional workers inherit the
explicit model backend for this export, with an independent Python API override.
