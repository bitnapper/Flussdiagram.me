# River catalogue

`catalogue.geojson` is the spatial discovery index for the planned map view.
It is deliberately separate from `manifest.json`:

- the catalogue answers which QID-linked waterways exist in the supplied OSM
  data and where they are;
- the manifest answers which validated diagram artefacts are available and
  where they can be loaded.

The catalogue contains one GeoJSON feature per Wikidata ID. A feature combines
all matching waterway relations and directly tagged waterway ways found across
the input files. Nested waterway relations are followed recursively, while
members with `role=tributary` are excluded from the parent geometry.

## Schema version 1

The root object is a GeoJSON `FeatureCollection` with these additional members:

- `schema_version`: catalogue schema version;
- `generator`: generator name and version;
- `bbox`: bounds of every available feature geometry.

Each feature uses `waterway-<QID>` as its stable ID and provides:

- `wikidata_id` and `name`;
- `waterway_types` and `osm_relation_ids`;
- `geometry_complete`, which is false if referenced ways, relations, or nodes
  are missing from the supplied data;
- `diagram_available` when an artefact manifest was supplied.

Incomplete features remain in the catalogue instead of silently disappearing.
Their geometry may be partial or null, so consumers must check
`geometry_complete` before treating it as the full course.

## Generation

One or more Overpass JSON files can be merged without another network request:

```bash
riverfahrplan-catalogue \
  --osm-input test-output/oder/osm.json \
  --osm-input test-output/oker/osm.json \
  --manifest test-output/manifest.json \
  --output test-output/catalogue.geojson
```

The test-series script performs this step automatically. Its standalone runs
store the OSM datasets they already fetched, then reuse those files for the
catalogue. This does not add Overpass requests.

The current JSON reader is intentionally an input adapter. A future regional
PBF pipeline should populate the same `OsmDataset` model and reuse the catalogue
builder. For a modest regional dataset, the browser can filter the GeoJSON by
the current map bounds. A national or larger deployment should partition or
tile the same logical catalogue rather than sending one large file.
