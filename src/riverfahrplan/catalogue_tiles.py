"""Static clipped catalogue tiles and a compact browser lookup index."""

from collections import defaultdict
from hashlib import sha256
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


def _polygons(geometry):
    """Keep area pieces, dropping line/point-only tile-boundary touches."""
    if geometry.is_empty:
        return None
    if geometry.geom_type in {"Polygon", "MultiPolygon"}:
        return geometry
    parts = [part for item in getattr(geometry, "geoms", ())
             for part in (_polygons(item),) if part is not None]
    if not parts:
        return None
    from shapely.ops import unary_union
    return unary_union(parts)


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
        if properties.get("entity_kind"):
            web_properties["entity_kind"] = properties["entity_kind"]
            web_properties["detail_available"] = properties.get("detail_available", False)
        west, south, east, north = bbox
        for x in range(floor(west / TILE_SIZE), floor(east / TILE_SIZE) + 1):
            for y in range(floor(south / TILE_SIZE), floor(north / TILE_SIZE) + 1):
                clipped = (_polygons if properties.get("entity_kind") == "waterbody" else _lines)(line.intersection(box(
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


def write_web_catalogue(catalogue, manifest, output_dir, *, backend="python", rust_command=None, input_files=False):
    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    if backend != "python":
        from .catalogue_tiles_rust import write
        return write(catalogue, manifest, output_dir, backend=backend, rust_command=rust_command,
                     input_files=input_files,
                     reference=lambda directory: write_web_catalogue_python(catalogue, manifest, directory))
    return write_web_catalogue_python(catalogue, manifest, output_dir)


def write_web_catalogue_python(catalogue, manifest, output_dir):
    """Keep full build artifacts; write only the lookup and tiles for browsers."""
    output_dir = Path(output_dir)
    tile_dir = output_dir / "catalogue-tiles"
    tile_dir.mkdir(parents=True, exist_ok=True)
    index_path = output_dir / "web-index.json"
    previous_tiles = set()
    if index_path.is_file():
        previous_index = json.loads(index_path.read_text(encoding="utf-8"))
        previous_tiles = {
            entry[2] for entry in previous_index.get("tiles", [])
            if len(entry) == 3 and Path(entry[2]).name == entry[2]
        }
    tiles = _tile_features(catalogue)
    keys = sorted(tiles)
    tile_entries = []
    for x, y in keys:
        content = json.dumps({"type": "FeatureCollection", "features": tiles[x, y]},
                             ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        filename = f"{x}_{y}-{sha256(content).hexdigest()[:12]}.geojson"
        path = tile_dir / filename
        if not path.is_file():
            path.write_bytes(content)
        tile_entries.append([x, y, filename])
    # Keep the immediately preceding version for browsers that still use its index.
    expected = {entry[2] for entry in tile_entries} | previous_tiles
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
        base = str(Path(entry.get("artifacts", {}).get("river_json") or entry.get("artifacts", {}).get("svg", f"rivers/{river_id}/{river_id}.svg")).parent)
        if base != f"rivers/{river_id}" or entry.get("entity_kind") == "waterbody":
            row.append(base)
        if entry.get("entity_kind") == "waterbody":
            row.extend(["waterbody", entry.get("connected_river_ids", [])])
            if entry.get("diagram_available") and entry.get("artifacts", {}).get("svg"):
                row.append(True)
        receiver = entry.get("mouth_receiver_name")
        if isinstance(receiver, str) and receiver:
            row.extend([None] * (9 - len(row)))
            row.append(receiver)
        mouth_way = entry.get("mouth_way_id")
        if type(mouth_way) is int:
            row.extend([None] * (10 - len(row)))
            row.append(mouth_way)
        names = entry.get("search_names")
        if isinstance(names, list) and names:
            row.extend([None] * (11 - len(row)))
            row.append(names)
        rivers.append(row)
    index = {
        "schema_version": 1, "bbox": catalogue.get("bbox"),
        "tile_size": TILE_SIZE, "tiles": tile_entries, "rivers": rivers,
    }
    temporary = index_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")) + "\n",
                         encoding="utf-8")
    temporary.replace(index_path)
    return index_path, len(keys)
