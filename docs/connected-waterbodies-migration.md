# Native connected standing waters

Schema 54 prepares connected standing-water groups, extracts directed ports and
refreshes saved geometry metrics. Rust selects candidate ways/relations, assembles
multipolygons with islands, queries the same GEOS STRtree in its reference order,
checks intersections/shared nodes, groups identities, unions geometry and computes
area and shoreline length using the reference PROJ C ABI. Python's plain/compensated
sum mode is explicit. Polygon orientation requires GEOS 3.12 or newer; missing or
mismatched runtimes remain errors, with the explicit Python backend available.

The ports mode uses directed main stems, terminal-waterbody evidence and QA vetoes.
Tangencies do not create flowing connections. Fallback catalogue contacts retain
unknown direction; primary outlets require the same sole/through-watercourse
proof as Python. All point geometry and port ranking execute natively.

Preparation and port responses validate identities, metadata provenance, field
order and finite measurements. JSON uses the native ordered serializer and atomic
file publication. The subsequent [native radial SVG renderer](radial-svg-migration.md)
now consumes the identical diagram data and handles lake layout/serialization.
Saved lake diagrams can be refreshed in rust/compare mode without loading a PBF.

110 focused standing-water, legacy and complete-pipeline tests pass, plus 12
directed-port cases for terminal evidence, QA vetoes, ambiguous outlets and
unique through-watercourses. They compare
full files for islands, split rings, grouped/overlapping areas, missing members,
nonfinite coordinates, identity collisions, boundary tangencies, one/two-process
regional builds, standalone SVGs and refreshes. Blocked Python selectors/geometry/
measurement functions prove the native route; invalid requests cannot publish a
plan. Full-suite verification is recorded in the static-artifact migration proof.

References: GEOS public C API (https://libgeos.org/doxygen/geos__c_8h.html) and the
installed PyProj `_geod.pxd` / `_geod.pyx` ABI used by the exact reference runtime.
