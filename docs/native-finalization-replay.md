# Replay native finalization

A completed native build can supply the river artifacts for an isolated diagnostic
run of standing-water and website publication. This avoids model recomputation
when the Rust executable changes. Normal incremental cache validation is unchanged.

The source must contain its native ownership marker, lock file, completed
`build-report.json`, and the original `rivers/` files. The replay holds the source
build lock, verifies each successful river artifact against its recorded byte
count and SHA-256, and makes independent copies in a **new, separate** output
directory. Existing destinations and destinations nested inside the source are
rejected. Failed, deferred and review-required rivers remain in the report
in their original order. Only successful rivers are copied and published.

Replay reads the locked report once and computes its SHA-256 while parsing.
It keeps river IDs and file offsets in memory. Temporary files in the new output
directory hold the diagnostic rows in source order and the successful file lists
for the sorted catalogue. Allow extra disk space for both lists and the catalogue
handoff during replay. These temporary files are removed on success or error.
The worker streams the saved report to stdout, including the publication and
standing-water file lists.

## Run

From the repository root, using the Python environment used for normal builds:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml

PYTHONPATH=src python scripts/prepare-native-river-build.py \
  --pbf-input /absolute/path/to/the-original-dach.osm.pbf \
  --finalize-from dist-dach \
  --output dist-dach-finalization-test \
  --native-cache-mib 18830 \
  --plan finalization-test-plan.json

rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --build-rivers < finalization-test-plan.json \
  > finalization-test-report.json 2> finalization-test.log
printf 'Replay exit status: %s\n' "$?"
```

Replace the PBF path with the **unchanged input from the completed source build**.
Repeat `--pbf-input` for multiple original inputs. Use a new output directory and
plan filename for each comparison. The 18830 MiB value is an example from the
DACH measurements; use a budget appropriate for the available RAM. It is an
internal estimate budget, not an operating-system RSS limit. The helper does not
read `config/build.local.conf`; pass any custom `--osmium-command`, `--web-assets` and
`--site-url` explicitly. Its default PBF filters are the normal regional filters.
For nonstandard filters, use an explicitly prepared JSON request matching the
source build.

With `--finalize-from`, the helper checks successful river entries one at a
time against the installed website. Classic builds use `river.json`,
`river.geojson` and `river.svg` and can be replayed without an installed site.
For `river.json.gz`, the helper reads the active module name from the first
line of `site/app.js` and sets `website.browser_wasm` automatically. It checks
the WASM header and the SHA-256 prefix in the filename. Other renderer files
are ignored. Keep the source site in place until replay finishes. If the
renderer is missing or the formats conflict, preparation stops before writing
the plan.

The plan is small. Stdout contains the full diagnostic report as compact JSON,
which can be large. Stderr contains phase timings and memory checkpoints.
`timings.total_seconds` includes copying, PBF hashing/import and finalization.
Exit code 2 denotes inherited failed river rows. Check `completed` and
`diagnostic_only` in the report.

## What this verifies

The diagnostic report records the source report checksum, source/current runtime
identity, and current PBF checksums. Old source reports do not record PBF
checksums, so replay cannot prove that an input with equal object counts is the
original PBF. A count mismatch is rejected; equal counts are only a sanity check.
The report explicitly records `input_identity_verified_against_source: false`.
Publication bounds are inherited from the source report or its catalogue
selection. Older reports with manually supplied publication bounds must be
upgraded/rebuilt before relying on replay for that configuration.

Output is marked `.native-finalization-replay.json` and `diagnostic_only: true`;
it is not a normal incremental build cache. Do not upload this diagnostic tree.
It does not rerun river QA, area enrichment, GKZ/catchment helper scripts or other
post-build steps. It needs disk space for a separate copy of the river artifacts.
It imports the PBF again but creates no regional model/area index or model pool.
Consequently its memory baseline differs from a complete build. Use it to compare
finalization phases; validate a chosen fix with a full build afterwards.

## New diagnostics

Normal builds and replays log start/end RSS, peak RSS and swap for:

- `waterbody_catalogue`: raw catalogue construction and successful-river filtering;
- `waterbody_inputs`: retained publication selection and typed input construction;
- `waterbody_geometry_index`: river geometries, index and waterbody candidates;
- `waterbody_polygons`: polygon construction and river connections;
- `waterbody_union_metrics`: union and area/perimeter calculation;
- `waterbody_parse`: publication input parsing, validation and lookup preparation.

One `Rust: waterbody publication timing` JSON line reports summed times for
`parse_validate_seconds`, `river_inputs_seconds` (reading/parsing files and
fallback preparation), `ports_seconds`, and `output_seconds` (diagram generation,
serialization, writing and final installation), plus waterbody/connection counts.
These categories are disjoint but are not an exhaustive profiler: small loop
setup/cleanup costs remain in the enclosing `waterbody_publish` time. They do not
add per-river trace output. Existing JSON RPC callers remain quiet by default.
