# Native radial standing-water SVGs

Schema 55 accepts diagram data (name, identity, centre, evidenced ports and kind),
an optional primary outlet, embedded/standalone mode and the original area decimal
spelling. It does not receive Python-generated angles, text lines or layout.
Rust selects the anchor, orders ports by bearing, distributes equal radial pipes,
wraps text, separates labels, sizes the viewport and serializes the complete SVG.
Chevrons, primary-flow roles, Q/R/W hosted links, accessibility titles, scoped CSS
and the existing light/dark rules remain byte-identical on the reference corpus.
Area display preserves decimal upward rounding before float formatting.

`render_radial(..., backend="python|rust|compare", rust_command=...)` exposes the
explicit boundary. Python remains the default and reference. Regional standing-
water builds and refreshes inherit their existing backend selection; rust mode
now also renders both lake SVG variants natively. The existing executable hash
in the backend cache fingerprint invalidates older native outputs.

Native file output is staged beside its destination. The adapter checks protocol,
byte count, UTF-8/XML, diagram identity, port identities and finite dimensions;
compare mode additionally checks every byte against Python before atomic replace.
Carriage returns remain literal in the file (XML parsing normalizes them only for
identity checks). Invalid XML control characters are rejected in the native path
and cannot replace an existing SVG. The Python reference remains available with
its existing behavior. Atomicity applies to each artifact, not an entire build.

The new tests cover Oderteich and Eckertalsperre in both modes, 0–80 connections,
ambiguous/duplicate outlets, decimal boundaries, XML escaping, tabs/newlines,
Unicode, contextual hyphen splitting, long names and generated bearings/text.
Blocked Python render/wrap/bearing functions prove native execution, including a
regional build and saved-diagram refresh. Corrupted responses, invalid XML and
comparison failures preserve previous files. Character classes use the pinned
Rust regex Unicode tables; newer/unassigned Unicode categories across interpreter
versions remain subject to the explicit compare check, rather than a promise of
universal text parity.

The four real reference SVGs were rasterized and visually checked in light mode
and with the existing dark CSS rules applied: equal pipes, flow arrows, labels,
central title/area, compact cropping and standalone headings match the reference.
This check does not replace later browser/host-page and general river-layout QA.

The initial visual stress check found horizontal clipping and bottom-centre
collisions for 24 long connection names in both backends. The follow-up correction
now reserves separate side columns outside all radial pipe endpoints, moves the
complete top label above its endpoint, wraps standalone headings and expands the
viewport symmetrically. Elbow guides keep displaced labels connected without
crossing the bottom-centre text. Long central names also reserve more lake space.
Font-size-wide text envelopes conservatively include wide Unicode glyphs; browser
system-font differences are still subject to visual QA. Dense diagrams can become
taller rather than shortening names or omitting ports.

The correction changes reference SVG bytes deliberately; Python/Rust remain
byte-identical to each other. Forty-two added cases check full label-block bounds,
separation between every pair, pipe clearance, headings and native parity.
The final follow-up suite passes 4,913 tests, 32 Rust tests, Clippy, rustfmt and the
installed-wheel smoke test. See `migration-proofs/radial-label-bounds-20261014.json`
for updated hashes and `previews/radial-long-labels.svg` for the standalone stress
preview. The earlier proof below records the initial migration, before this fix.

Final validation: 4,871 full-suite tests (83 new radial cases), 32 Rust tests,
Clippy with warnings denied, rustfmt and the installed-wheel smoke test pass.
Final test counts, artifact hashes and source hashes are recorded in
`migration-proofs/radial-svg-reference-20261014.json`. The common river render plan,
compact/wide/metro serializers and general river-label placement remain Python
and are the next migration boundary. No backend default or speed claim changes.
