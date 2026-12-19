"""Sample a local terrain raster along an already generated main-stem GeoJSON."""

import argparse
import json
import math
from pathlib import Path

from pyproj import Geod, Transformer

_GEOD = Geod(ellps="WGS84")


def main_stem_coordinates(geojson):
    features = [
        feature for feature in geojson.get("features", [])
        if feature.get("properties", {}).get("feature_type") == "main_stem"
    ]
    if len(features) != 1:
        raise ValueError("GeoJSON benötigt genau einen main_stem")
    feature = features[0]
    if feature.get("properties", {}).get("coordinate_order") != "source_to_mouth":
        raise ValueError("Hauptlauf muss von Quelle zur Mündung geordnet sein")
    geometry = feature.get("geometry", {})
    if geometry.get("type") != "LineString":
        raise ValueError("Hauptlauf muss eine LineString-Geometrie sein")
    coordinates = geometry.get("coordinates", [])
    if len(coordinates) < 2 or any(
        len(point) < 2 or not all(math.isfinite(float(v)) for v in point[:2])
        or not (-180 <= point[0] <= 180 and -90 <= point[1] <= 90)
        for point in coordinates
    ):
        raise ValueError("Hauptlauf benötigt gültige WGS84-Koordinaten")
    return feature, coordinates


def sample_positions(coordinates, spacing_m, max_samples=100000):
    """Interpolate regular geodesic distances, including both endpoints."""
    if not math.isfinite(spacing_m) or spacing_m <= 0:
        raise ValueError("Abstand muss positiv und endlich sein")
    segments = []
    total = 0.0
    for start, end in zip(coordinates, coordinates[1:]):
        azimuth, _, length = _GEOD.inv(start[0], start[1], end[0], end[1])
        if length > 0:
            segments.append((total, total + length, start, azimuth))
            total += length
    if total == 0:
        raise ValueError("Hauptlauf hat keine messbare Länge")
    count = math.ceil(total / spacing_m) + 1
    if count > max_samples:
        raise ValueError(f"Zu viele Höhenpunkte ({count}); Abstand erhöhen")
    positions = []
    segment_index = 0
    for index in range(count):
        distance = min(index * spacing_m, total) if index < count - 1 else total
        while segment_index < len(segments) - 1 and distance > segments[segment_index][1]:
            segment_index += 1
        begin, _, start, azimuth = segments[segment_index]
        lon, lat, _ = _GEOD.fwd(start[0], start[1], azimuth, distance - begin)
        positions.append((distance, lon, lat))
    return positions


def build_profile(geojson, raster, source, spacing_m=100, vertical_datum=None):
    feature, coordinates = main_stem_coordinates(geojson)
    if not raster.crs:
        raise ValueError("Höhenraster benötigt ein Koordinatensystem (CRS)")
    if raster.count < 1:
        raise ValueError("Höhenraster benötigt mindestens ein Band")
    positions = sample_positions(coordinates, spacing_m)
    transformer = Transformer.from_crs("EPSG:4326", raster.crs, always_xy=True)
    xy = [transformer.transform(lon, lat) for _, lon, lat in positions]
    values = raster.sample(xy, indexes=1, masked=True)
    samples = []
    for (distance, lon, lat), value in zip(positions, values):
        height = value[0]
        elevation = None if bool(getattr(height, "mask", False)) or not math.isfinite(float(height)) else float(height)
        samples.append({
            "distance_from_source_m": round(distance, 2),
            "longitude": round(lon, 7),
            "latitude": round(lat, 7),
            "terrain_elevation_m": elevation,
        })
    if len(samples) != len(positions):
        raise ValueError("Höhenraster lieferte nicht für jeden Punkt einen Messwert")
    return {
        "schema_version": 1,
        "wikidata_id": feature["properties"].get("wikidata_id"),
        "profile_type": "terrain_surface_along_main_stem",
        "coordinate_order": "source_to_mouth",
        "distance_basis": "WGS84_geodesic_along_GeoJSON",
        "dem_source": source,
        "dem_crs": str(raster.crs),
        "vertical_datum": vertical_datum,
        "sample_spacing_m": spacing_m,
        "samples": samples,
    }


def make_parser():
    parser = argparse.ArgumentParser(description="Geländeprofil entlang des generierten Hauptlaufs")
    parser.add_argument("geojson", type=Path, help="Generierte river.geojson")
    parser.add_argument("--dem", type=Path, required=True, help="Lokales Georeferenz-Höhenraster")
    parser.add_argument("--source", required=True, help="Name und Herkunft des Höhenmodells")
    parser.add_argument("--vertical-datum", help="Höhenbezug laut Datenquelle")
    parser.add_argument("--spacing-m", type=float, default=100, help="Messabstand in Metern (Standard: 100)")
    parser.add_argument("--output", type=Path, required=True, help="Ziel für separates JSON-Profil")
    return parser


def main(argv=None):
    parser = make_parser()
    args = parser.parse_args(argv)
    try:
        import rasterio
    except ImportError as exc:
        parser.error("Rasterio fehlt; Installation: pip install '.[elevation]'")
    with rasterio.open(args.dem) as raster:
        profile = build_profile(
            json.loads(args.geojson.read_text(encoding="utf-8")), raster,
            args.source, args.spacing_m, args.vertical_datum,
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Geländeprofil: {len(profile['samples'])} Messpunkte nach {args.output}")


if __name__ == "__main__":
    main()
