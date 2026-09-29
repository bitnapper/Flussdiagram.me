"""Static clipped catalogue tiles and a compact browser lookup index."""

from collections import defaultdict
import json
from math import floor
from pathlib import Path

from shapely.geometry import box, mapping, shape


TILE_SIZE = 0.25  # degrees; fixed grid independent of browser zoom


def _lines(geometry):
    """Discard point-only boundary touches after clipping a line."""
    if geometry.is_empty:
        return None
    if geometry.geom_type in {"LineString", "MultiLineString"}:
        return geometry
    parts = [part for item in getattr(geometry, "geoms", ())
             for part in (_lines(item),) if part is not None]
    if not parts:
        return None
    from shapely.geometry import MultiLineString
    lines = [line for part in parts for line in
             (part.geoms if part.geom_type == "MultiLineString" else (part,))]
    return MultiLineString(lines)


def _tile_features(catalogue):
    tiles = defaultdict(list)
    for feature in catalogue["features"]:
        geometry = feature.get("geometry")
        bbox = feature.get("bbox")
        if not geometry or not bbox:
            continue
        line = shape(geometry)
        if line.is_empty:
            continue
        properties = feature["properties"]
        web_properties = {key: properties.get(key) for key in (
            "wikidata_id", "river_id", "name", "diagram_available", "osm_relation_ids",
        )}
        west, south, east, north = bbox
        for x in range(floor(west / TILE_SIZE), floor(east / TILE_SIZE) + 1):
            for y in range(floor(south / TILE_SIZE), floor(north / TILE_SIZE) + 1):
                clipped = _lines(line.intersection(box(
                    x * TILE_SIZE, y * TILE_SIZE,
                    (x + 1) * TILE_SIZE, (y + 1) * TILE_SIZE,
                )))
                if clipped is None:
                    continue
                bounds = clipped.bounds
                tiles[(x, y)].append({
                    "type": "Feature", "id": feature["id"],
                    "properties": web_properties,
                    "bbox": list(bounds), "geometry": mapping(clipped),
                })
    return tiles


def write_web_catalogue(catalogue, manifest, output_dir):
    """Keep full build artifacts; write only the lookup and tiles for browsers."""
    output_dir = Path(output_dir)
    tile_dir = output_dir / "catalogue-tiles"
    tile_dir.mkdir(parents=True, exist_ok=True)
    tiles = _tile_features(catalogue)
    keys = sorted(tiles)
    for x, y in keys:
        path = tile_dir / f"{x}_{y}.geojson"
        path.write_text(json.dumps({"type": "FeatureCollection", "features": tiles[x, y]},
                                   ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    # Remove tiles from previous builds that no longer belong to the region.
    expected = {f"{x}_{y}.geojson" for x, y in keys}
    for path in tile_dir.glob("*.geojson"):
        if path.name not in expected:
            path.unlink()
    rivers = []
    for entry in manifest["rivers"]:
        river_id = entry.get("river_id") or entry["wikidata_id"]
        row = [
            river_id, entry["name"], entry["osm_relation_ids"],
            entry["osm_way_ids"], entry["lawa_ids"],
        ]
        base = str(Path(entry.get("artifacts", {}).get("svg", f"rivers/{river_id}/{river_id}.svg")).parent)
        if base != f"rivers/{river_id}":
            row.append(base)
        rivers.append(row)
    index = {
        "schema_version": 1, "bbox": catalogue.get("bbox"),
        "tile_size": TILE_SIZE, "tiles": keys, "rivers": rivers,
    }
    path = output_dir / "web-index.json"
    path.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")) + "\n",
                    encoding="utf-8")
    return path, len(keys)
