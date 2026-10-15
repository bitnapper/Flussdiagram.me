# Native compact/wide river render plans

Current protocol is 73: main-course event group boundaries preserve ordered native
identities. See river-svg-event-container-migration.md.
Protocol 72 added main-course event labels and interactions with final native
planning and text wrapping. See river-svg-event-annotation-migration.md.
Protocol 71 added passage containers and accessible titles with final native sides
and depths. See river-svg-passage-container-migration.md.
Protocol 70 added passage text and debug triggers with native escaping and final
label coordinates. See river-svg-passage-label-migration.md.
Earlier protocol/scope descriptions below record their historical migration stages.

Protocol 69 added native passage leaders and pointer targets. See
river-svg-passage-interaction-migration.md.

Protocol 68 added native passage surfaces in final placement order. See
river-svg-passage-shape-migration.md.

Protocol 67 added native paths and arrows of child tributaries attached to side
networks. See river-svg-side-tributary-migration.md.

Protocol 66 added native inner side-route paths, arrows and typed lane offsets.
See river-svg-side-route-migration.md.

Protocol 65 added native side-network event symbols and attachment coordinates.
See river-svg-side-event-migration.md.

Protocol 64 added branch fish-pass glyphs to native branch geometry. See
river-svg-branch-fish-migration.md.

Protocol 63 added the complete native legend layer. See
river-svg-legend-migration.md.

Protocol 62 added: main-course event symbols are also native. See
river-svg-event-symbol-migration.md. Earlier protocol/scope descriptions below
record their historical migration stages.

Protocol 61 added: source/mouth terminal paths, waterbody rims and flow
indicators are also native. See river-svg-terminal-migration.md. Earlier scope
and protocol descriptions below record their historical migration stages.

Protocol 60 added: metro branch paths, tunnel outlines and flow indicators
are also native. See river-svg-metro-branch-migration.md. Terminal branches and
remaining SVG elements stay Python; earlier protocol/scope descriptions below
are historical migration stages.

Protocol 59 added native compact/wide branch paths, underground outlines and
flow indicators; see river-svg-branch-migration.md. The scope statements below
record their respective historical migration stages.

Schema 58 (`--river-render-plan`; earlier plan protocols: 56/57) accepts the neutral RiverModel, a non-diagonal
layout preset and existing rendering options. It receives no Python-computed
visibility, anchor ranks, label sides or projected positions. Rust selects visible
branches/events, suppresses terminal continuations and a sole mouth co-inflow,
preserves legend order, computes top/bottom space, and collects main-stem anchors.
It calculates proportional/uniform coordinates, nested passage geometry, blocked
passage sides, crowding-based label sides, jointly spread baselines and ownership
of shared kilometre annotations.

Identifiers travel as canonical decimal strings so even integers larger than
u64 remain exact. Python reference-identity tokens preserve repeated event and
passage object references independently of their OSM identities. Numeric ID order,
Python tuple-string tie order and binary64/decimal rounding are retained.
The existing spreading algorithm can place dense labels in the footer; native
planning preserves that behavior rather than adding a new layout correction.

The adapter validates schema, finite dimensions, indices, object references,
label sides and coordinate-query identities before returning SvgRenderPlan.
Native mode never calls the Python planner. Compare checks every plan field and
all transported coordinates exactly. The request batches model distances used by
the serializer, including underground interval endpoints. An additional public
`plan.y(km)` query outside that batch is calculated by another native request and
cached; this preserves extrapolation without duplicating geometry in Python.
There is no speed claim for this process-per-request boundary.

`render_svg` retains the existing oxbow filtering before entering this boundary.

`render_svg(..., backend="python|rust|compare", rust_command=...)` uses this plan
for compact and wide (and, after the follow-up, metro). Pipeline, regional primary/standalone SVGs and saved-model
CLI rendering inherit `--model-backend`. Saved River-JSON can now select rust or
compare with `--rust-command`; it does not rerun OSM model extraction. Existing
worker and code hashes invalidate incremental caches; compare recomputes.
Python remains the default.

The main-stem SVG layer is now serialized in Rust with the native plan; see
river-svg-main-stem-migration.md. Other SVG markup, debugging cards, styles,
branch flow indicators, links and symbols still use the Python serializer. The follow-up metro step now also computes
rotated footprints, collision search and final labels in Rust; see
metro-render-plan-migration.md. Choosing rust is still not a claim of complete
Python removal. All presets use the native planner under rust/compare.

Offline evidence covers the eight existing graph/model regression cases, both
layouts/scales, embedded/export SVGs, debug/legend/optional visibility, crowded
shared nodes, nested passages, terminal suppression, source types, rounding,
zero-length models, large IDs, repeated references, public interpolation, saved
River-JSON CLI and complete pipeline/regional parity. Failed/invalid plans and
compare mismatches leave an existing SVG untouched because planning completes
before serialization writes the file. SVG publication itself is still the
existing Python write, not newly claimed to be atomic.

Exact test counts, source/worker hashes and reference SVG hashes are recorded in
`migration-proofs/river-render-plan-reference-20261014.json` for the initial
compact/wide stage. The subsequent metro evidence is in
`migration-proofs/metro-render-plan-reference-20261014.json`; current main-stem
serialization evidence is in `migration-proofs/main-stem-svg-reference-20261014.json`.
