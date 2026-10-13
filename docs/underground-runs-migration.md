# Native mapped underground runs

Schema 30 / `--underground-runs` detects consecutive underground main- and
side-path edges, filters physical run length and projects side runs onto their
existing outlet/inlet span. The main threshold keeps `(end-start)/1000 >= minimum`;
the side threshold keeps `walked-start >= minimum*1000`. Sequential accumulation,
last matching port per role, zero/missing side length, absent ports and the strict
one-metre tolerance for a fully underground side spine remain unchanged.

Raw Way tags are classified natively. Python's Unicode whitespace table is
supplied as interpreter configuration; tunnel words use the original ASCII
literal decisions after stripping. `culvert` overrides covered/location flags;
other nonempty tunnel values except no/false/0 are positive. Covered and location
values stay case-sensitive. Numeric/bool port-ID equality retains the existing
endpoint rules; oversized integers cannot round onto a valid signed endpoint.
The shared native numeric equality routine is reused from transfer-donor selection.

`underground_backend` and `--underground-backend python|rust|compare` select these
mapped-run boundaries. Python remains default and explicit fallback. Worker and
protocol errors stay visible. Direct tributary Way-length and relation-component
geodesic flags remain a separate boundary; no claim is made that all underground
classification is already native. Regional-Build orchestration stays Python.

88 new tests, 100 generated tag/length/port cases, exact threshold neighbours,
full-span tolerance, Unicode tags, culverts, duplicate roles and numeric IDs,
malformed requests/responses, blocked Python run/tag helpers, real PBF full models
and eight frozen models. Full Rust and compare runs remain equal in three repeats.
Proof: `migration-proofs/underground-runs-reference-20261013.json`.
