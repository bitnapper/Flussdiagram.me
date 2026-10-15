# Native branch fish-pass glyphs

Protocol 64 extends the existing `branch_geometry` fragments with fish-pass
symbols, immediately after the branch paths and flow indicators. No additional
worker call or response field is needed. Compact/wide and metro use their native
final coordinates. Main-course events, branch glyphs and legend samples share
one native fish serializer, including right/down/left/up rotations and the
reference fallback rotation of zero.

Compact/wide ordinary branches put the fish at the horizontal midpoint and
choose direction by branch kind and side. Side streams use the native spine
midpoint and representative path direction, including reversed paths, duplicate
connection nodes, missing ports and collapsed spans. Metro ordinary branches use
the final label endpoint; metro side-stream glyphs retain the reference's downward
rotation and midpoint of the actual inner spine endpoints. Transfer roles do not
change the fish rotation: it retains the reference branch-kind fallback.

The Python reference glyph calls move into the geometry helpers without changing
SVG order. Rust rendering reads cached fragments; compare checks each entire
fragment string against the Python helper. The adapter additionally validates
required glyph count, branch identity, class, exact title/tail/body/eye structure,
allowed rotations and finite numeric transforms. Invalid responses fail before
writing and retain previous SVG files.

217 new tests cover sixteen branch configurations, three layouts, two scales
and both sides, duplicate Way IDs and visibility filtering; complete native SVGs with main-course fish, branch fish and
legends also work with the Python fish helper blocked. Invalid identities,
missing/duplicate glyphs, rotations, geometry, titles and nonfinite coordinates
are rejected. A missing connection role is tested without debug cards because
the pre-existing Python debug card requires that role.

The full suite and 96 frozen corpus SVG hashes are recorded in
`migration-proofs/branch-fish-svg-reference-20261015.json`. The corpus remains
byte-identical to both Python and the preceding legend stage. Additionally, all
192 synthetic fish configurations match the preceding committed Python renderer
byte for byte, checking that moving reference calls preserved output. Python remains
the default backend. Events and paths inside side networks, remaining labels,
links, accessibility, hitboxes, styles, debug cards and document assembly still
use Python. There is no performance claim or newly atomic complete SVG write.
