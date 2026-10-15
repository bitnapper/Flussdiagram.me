# Native metro river render planning

Current protocol is 60: metro branch paths, tunnel outlines and flow indicators
are also native. See river-svg-metro-branch-migration.md. Terminal branches and
remaining SVG elements stay Python; earlier protocol/scope descriptions below
are historical migration stages.

Protocol 59 added native compact/wide branch paths, underground outlines and
flow indicators; see river-svg-branch-migration.md. The scope statements below
record their respective historical migration stages.

The metro stage introduced schema 57, subsequently extended by schema 58 for
the native main-stem SVG layer. The shared boundary extends the river-render-plan worker boundary to all three presets.
Compact/wide continue to use the shared native visibility, anchor, passage,
label-side and shared-kilometre rules. Metro adds model-derived rotated label
footprints, equal-kilometre fanout, anchor spacing, terminal/source reservations,
viewport expansion, final label coordinates and collision search for flat labels.
The request carries model values, object identity tokens and options; it contains
no Python-produced text boxes, angles, rows, visible-object lists or placements.

The native metro planner shares the initial projection and common planning code
with compact/wide. It calculates the original uniform/proportional projection,
reserves full rotated extents, handles interpolation/extrapolation between the
prepared rows and retains the original reference's extra source-formation shift.
Flat labels try their desired row, horizontal obstacle clearance and alternating
lower/upper rows. The existing dedicated final-row fallback remains unchanged.
Event wrapping splits the kilometre/name separator exactly like the reference.
Default Python textwrap behavior is shared with the previously proved radial
wrapper; compare remains the guard for Unicode category/version differences.

The adapter checks finite boxes, connector dimensions, booleans, model identities,
sides, offsets, wrapped text and viewport fields before reconstructing MetroLabel
objects. No Python position/prepare/finalize/overlap/wrapping algorithm runs in the
native planning path. Public extra y(km) queries remain native and cached.

Python's integer/float spelling for top, plot, bottom and height is preserved,
including unchanged integral fields when a max operation keeps the integer
reference value. Integer/float spelling of event offsets also follows the
selected obstacle edge, including ties resolved in original insertion order. This matters because the existing SVG writer uses raw height
spelling in its viewBox. Pipeline, regional embedded/standalone SVGs and saved
River-JSON CLI rendering inherit the existing backend selection. Python remains
the default and reference; compare checks every plan field and projected value.

The main-stem layer is now emitted by the native worker with schema 58; see
river-svg-main-stem-migration.md. Other SVG markup, branch/terminal path serializers,
styles, symbols, debug cards and links remain Python. Reconstructed MetroLabel.markup still formats the
SVG text using the existing serializer. This step does not claim complete native
SVG output, a new layout fix, universal font behavior or a measured speedup.

Validation includes the existing graph/model cases, bridge/side-network label
regressions, both banks/scales, source/receiver footprints, Unicode and long-name
fanout, crowded/shared nodes, large IDs, native execution with blocked Python
planners, and invalid responses leaving an existing SVG untouched. Exact counts,
source/worker hashes and reference SVG hashes are recorded after final validation
in migration-proofs/metro-render-plan-reference-20261014.json.
