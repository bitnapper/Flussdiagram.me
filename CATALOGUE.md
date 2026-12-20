# River catalogue

`catalogue.geojson` is the spatial discovery index for the map view.
It is deliberately separate from `manifest.json`:

- the catalogue answers which supported waterways exist in the supplied OSM
  data and where they are;
- the manifest answers which validated diagram artefacts are available and
  where they can be loaded.

The catalogue contains one GeoJSON feature per `river_id`: a Wikidata QID where available, otherwise an OSM-only `R<relation ID>` or `W<lowest connected Way ID>` identity. Outside waterway relations, a connected group of named ways without a QID inherits the QID of a same-name waterway sharing a node if all such tagged neighbours agree. Conflicting QIDs leave the group under its local W identity. Disconnected named Way components remain separate. A partially tagged main course without a matching waterway relation produces one `incomplete_waterway_wikidata` error listing the missing ways. Fully untagged courses do not trigger this error. A feature combines
all matching waterway relations and directly tagged waterway ways found across
the input files. Nested waterway relations are followed recursively, while
members with `role=tributary` are excluded from the parent geometry.

## Schema version 1

The root object is a GeoJSON `FeatureCollection` with these additional members:

- `schema_version`: catalogue schema version;
- `generator`: generator name and version;
- `bbox`: bounds of every available feature geometry;
- optional `region_bbox`: requested publication extent.

Each feature uses `waterway-<river_id>` as its stable ID and provides:

- `river_id`, optional `wikidata_id` and `name`;
- `waterway_types`, `osm_relation_ids` and `osm_way_ids`;
- `geometry_complete`, which is false if referenced ways, relations, or nodes
  are missing from the supplied data;
- `diagram_available` when an artefact manifest was supplied.

Incomplete features remain in the catalogue instead of silently disappearing.
Their geometry may be partial or null, so consumers must check
`geometry_complete` before treating it as the full course.

## Generation

One or more Overpass JSON files can be merged without another network request:

```bash
flussdiagramme-catalogue \
  --osm-input test-output/oder/osm.json \
  --osm-input test-output/oker/osm.json \
  --manifest test-output/manifest.json \
  --output test-output/catalogue.geojson
```

The test-series script performs this step automatically. Its standalone runs
store the OSM datasets they already fetched, then reuse those files for the
catalogue. This does not add Overpass requests.

## Regional PBF input

For an area-wide catalogue, use a local `.osm.pbf` extract instead of issuing
one Overpass request per river. The build machine needs the OSS
[`osmium-tool`](https://osmcode.org/osmium-tool/) command; it is not required by
the browser or web server.

```bash
flussdiagramme-catalogue \
  --pbf-input data/harz.osm.pbf \
  --manifest test-output/manifest.json \
  --output test-output/catalogue.geojson
```

`--pbf-input` may be repeated and can be combined with `--osm-input`.
`--osmium-command` selects a non-default executable path. The adapter streams
OSM XML from `osmium tags-filter` into the existing `OsmDataset`; it does not
convert waterway relations to generic GeoJSON and therefore retains their
members and roles.

The extraction keeps QID-tagged ways and relations plus waterway relations and
their referenced members. The Python catalogue builder then applies the same
waterway and QID rules as for Overpass JSON. Boundary-spanning relations can
still be incomplete when the source PBF itself is clipped, so area extracts
should include a suitable buffer. Such entries remain visible with
`geometry_complete: false`.

The output can be restricted to waterways that actually intersect a
publication rectangle:

```bash
flussdiagramme-catalogue \
  --pbf-input data/niedersachsen-latest.osm.pbf \
  --pbf-input data/sachsen-anhalt-latest.osm.pbf \
  --pbf-input data/thueringen-latest.osm.pbf \
  --region-bbox 9.8,51.3,11.7,52.1 \
  --output test-output/catalogue.geojson
```

Selection checks the actual LineString segments rather than only each river's
overall bounding box. A selected river retains its full geometry from the
source PBFs; `--region-bbox` selects features but does not clip them.

For a modest regional dataset, the browser can filter the GeoJSON by the
current map bounds. A national or larger deployment should partition or tile
the same logical catalogue rather than sending one large file.

## Optional native Rust export

The default is `--backend auto`: PBF-only inputs use Rust; JSON or mixed JSON/PBF inputs use Python. Explicit `--backend python` and `--backend rust` remain available. The Rust worker is resolved from `--rust-command`, then the checkout release binary, then `flussdiagramme-catalogue-geometry` on PATH. Missing workers fail before input processing; no automatic compilation or Python fallback occurs. For a standalone catalogue from PBF files, Rust imports filtered PBF streams directly and builds the complete catalogue natively:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
flussdiagramme-catalogue \
  --backend rust \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --pbf-input var/pbf/dach-latest.osm.pbf \
  --output build/catalogue-rust.geojson
```

The native path requires POSIX process groups and osmium. It uses exactly the standalone CLI's `OSMIUM_FILTER_EXPRESSIONS`, rather than the broader regional extraction used in the benchmark. Repeated PBF inputs keep their argument order; `--manifest`, `--region-bbox`, `--osmium-command` and `--rust-timeout` retain their meanings. The timeout defaults to 300 seconds. Output is staged beside the destination and atomically replaces an existing file only after a successful export and summary validation. Temporary files are removed on failure. There is no automatic Python retry; select `--backend python` explicitly if needed.

JSON or mixed JSON/PBF input uses the Python backend. The older experimental `--geometry-backend rust/compare` options still operate on a Python-loaded dataset and require explicit `--backend python` for PBF-only input and cannot be combined with `--backend rust`. The native CLI reads the completed GeoJSON for the existing summary only after the Rust worker exits; it does not construct a Python OSM dataset or import the PBF again.

This selection applies only to `flussdiagramme-catalogue`. The regional renderer, website generation and hydrology remain unchanged. See the [migration evidence and integration boundary](docs/catalogue-migration.md).

## Deployable static directory

Once diagram case directories and their `manifest.json` exist in an output
directory, the helper below generates the regional catalogue and prepares the
static web client with content-versioned local asset URLs in the same directory:

```bash
scripts/build-regional-site.sh data/harz.osm.pbf test-output
```

The result can be served as static files. The helper does not fetch from
Overpass and does not add server-side runtime code. For local testing, use an
HTTP server rather than opening `index.html` through a `file:` URL:

```bash
python -m http.server --directory test-output 8000
```

For an end-to-end batch that also renders every QID-linked waterway from the
same PBF data, use `flussdiagramme-regional-build`. Its broader extraction,
per-river scoping, partial-failure report, and deployable output are documented
in [`REGIONAL.md`](REGIONAL.md).

