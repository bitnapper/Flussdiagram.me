import argparse
from copy import deepcopy
import json
from pathlib import Path
import time
import tempfile

from . import __version__
from .graph import CATALOGUE_WATERWAYS, is_flowing_waterway, untyped_waterway_member
from .osm import OsmDataset
from .pbf import load_pbf_dataset
from .relation_members import relation_way_ids
from .structure_relations import is_waterway_relation
from .river_identity import relation_river_id, actual_wikidata_id, way_only_components


CATALOGUE_SCHEMA_VERSION = 1
def parse_region_bbox(value):
    try:
        bbox = tuple(float(part.strip()) for part in value.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Bounding Box muss vier kommagetrennte Zahlen enthalten"
        ) from exc
    if len(bbox) != 4:
        raise argparse.ArgumentTypeError(
            "Bounding Box muss MIN_LON,MIN_LAT,MAX_LON,MAX_LAT enthalten"
        )
    if bbox[0] >= bbox[2] or bbox[1] >= bbox[3]:
        raise argparse.ArgumentTypeError(
            "Bounding Box benötigt MIN_LON < MAX_LON und MIN_LAT < MAX_LAT"
        )
    return bbox


def _is_waterway_relation(relation):
    return is_waterway_relation(relation)


def _renderable_osm_only_relation(dataset, relation):
    """An OSM-only diagram needs at least one supported, loaded main edge."""
    for member in relation.members:
        if (member.get("type") != "way" or member.get("ref") is None
                or (member.get("role") or "") not in {"", "main_stream"}):
            continue
        way = dataset.ways.get(int(member["ref"]))
        if way is None or not (
            is_flowing_waterway(way.tags, is_main=True)
            or (untyped_waterway_member(way.tags)
                and is_flowing_waterway(relation.tags, is_main=True))
        ):
            continue
        if any(
            a != b and a in dataset.nodes and b in dataset.nodes
            for a, b in zip(way.node_ids, way.node_ids[1:])
        ):
            return True
    return False


def _is_catalogue_geometry_member(member):
    return (member.get("role") or "") != "tributary"


def _way_segments(dataset, way_ids):
    segments = []
    missing_way_ids = []
    missing_node_ids = set()

    for way_id in sorted(way_ids):
        way = dataset.ways.get(way_id)
        if way is None:
            missing_way_ids.append(way_id)
            continue
        current_segment = []
        for node_id in way.node_ids:
            node = dataset.nodes.get(node_id)
            if node is None:
                missing_node_ids.add(node_id)
                if len(current_segment) >= 2:
                    segments.append(current_segment)
                current_segment = []
                continue
            current_segment.append([node.lon, node.lat])
        if len(current_segment) >= 2:
            segments.append(current_segment)

    return segments, missing_way_ids, sorted(missing_node_ids)


def _feature_geometry(segments):
    if not segments:
        return None
    if len(segments) == 1:
        return {"type": "LineString", "coordinates": segments[0]}
    return {"type": "MultiLineString", "coordinates": segments}


def _bbox(segments):
    coordinates = [coordinate for segment in segments for coordinate in segment]
    if not coordinates:
        return None
    longitudes = [coordinate[0] for coordinate in coordinates]
    latitudes = [coordinate[1] for coordinate in coordinates]
    return [
        min(longitudes),
        min(latitudes),
        max(longitudes),
        max(latitudes),
    ]


def _bbox_intersects(left, right):
    return not (
        left[2] < right[0]
        or left[0] > right[2]
        or left[3] < right[1]
        or left[1] > right[3]
    )


def _point_in_bbox(point, bbox):
    return bbox[0] <= point[0] <= bbox[2] and bbox[1] <= point[1] <= bbox[3]


def _segment_intersects_bbox(start, end, bbox):
    """Return whether a line segment intersects a closed rectangle."""
    if _point_in_bbox(start, bbox) or _point_in_bbox(end, bbox):
        return True
    delta_x = end[0] - start[0]
    delta_y = end[1] - start[1]
    lower = 0.0
    upper = 1.0
    for denominator, numerator in (
        (-delta_x, start[0] - bbox[0]),
        (delta_x, bbox[2] - start[0]),
        (-delta_y, start[1] - bbox[1]),
        (delta_y, bbox[3] - start[1]),
    ):
        if denominator == 0:
            if numerator < 0:
                return False
            continue
        ratio = numerator / denominator
        if denominator < 0:
            lower = max(lower, ratio)
        else:
            upper = min(upper, ratio)
        if lower > upper:
            return False
    return True


def _feature_intersects_bbox(feature, bbox):
    feature_bbox = feature.get("bbox")
    if not feature_bbox or not _bbox_intersects(feature_bbox, bbox):
        return False
    geometry = feature.get("geometry") or {}
    if geometry.get("type") == "LineString":
        segments = [geometry.get("coordinates", [])]
    elif geometry.get("type") == "MultiLineString":
        segments = geometry.get("coordinates", [])
    else:
        return False
    return any(
        _point_in_bbox(segment[0], bbox)
        if len(segment) == 1
        else any(
            _segment_intersects_bbox(start, end, bbox)
            for start, end in zip(segment, segment[1:])
        )
        for segment in segments
        if segment
    )


def filter_catalogue(catalogue, region_bbox):
    """Return a Catalogue containing waterways that cross the region."""
    if region_bbox is None:
        return catalogue
    region_bbox = tuple(region_bbox)
    filtered = {
        key: value
        for key, value in catalogue.items()
        if key not in {"features", "bbox", "region_bbox"}
    }
    filtered["region_bbox"] = list(region_bbox)
    filtered["features"] = [
        feature
        for feature in catalogue["features"]
        if _feature_intersects_bbox(feature, region_bbox)
    ]
    feature_bboxes = [
        feature["bbox"]
        for feature in filtered["features"]
        if feature.get("bbox")
    ]
    if feature_bboxes:
        filtered["bbox"] = [
            min(bbox[0] for bbox in feature_bboxes),
            min(bbox[1] for bbox in feature_bboxes),
            max(bbox[2] for bbox in feature_bboxes),
            max(bbox[3] for bbox in feature_bboxes),
        ]
    return filtered


def _catalogue_groups(dataset):
    groups = {}

    for relation in sorted(dataset.relations.values(), key=lambda item: item.osm_id):
        if not _is_waterway_relation(relation):
            continue
        if (not relation.tags.get("wikidata")
                and not _renderable_osm_only_relation(dataset, relation)):
            continue
        wikidata_id = relation_river_id(relation)
        group = groups.setdefault(
            wikidata_id,
            {
                "relations": [],
                "direct_ways": [],
                "way_ids": set(),
                "missing_relation_ids": set(),
            },
        )
        group["relations"].append(relation)
        way_ids, missing_relation_ids = relation_way_ids(
            dataset,
            relation,
            include_member=_is_catalogue_geometry_member,
        )
        group["way_ids"].update(way_ids)
        group["missing_relation_ids"].update(missing_relation_ids)

    for way in sorted(dataset.ways.values(), key=lambda item: item.osm_id):
        wikidata_id = way.tags.get("wikidata")
        if not wikidata_id or way.tags.get("waterway") not in CATALOGUE_WATERWAYS:
            continue
        group = groups.setdefault(
            wikidata_id,
            {
                "relations": [],
                "direct_ways": [],
                "way_ids": set(),
                "missing_relation_ids": set(),
            },
        )
        group["direct_ways"].append(way)
        group["way_ids"].add(way.osm_id)

    for river_id, way_ids in way_only_components(dataset, CATALOGUE_WATERWAYS).items():
        groups[river_id] = {
            "relations": [],
            "direct_ways": [dataset.ways[way_id] for way_id in sorted(way_ids)],
            "way_ids": way_ids,
            "missing_relation_ids": set(),
        }

    return groups


def _group_properties(wikidata_id, group, diagram_wikidata_ids, geometry_complete):
    names = []
    waterway_types = set()
    for element in [*group["relations"], *group["direct_ways"]]:
        name = element.tags.get("name")
        if name and name not in names:
            names.append(name)
        waterway_type = element.tags.get("waterway")
        if waterway_type:
            waterway_types.add(waterway_type)
    properties = {
        "feature_type": "waterway", "wikidata_id": actual_wikidata_id(wikidata_id),
        "name": names[0] if names else None, "waterway_types": sorted(waterway_types),
        "osm_relation_ids": sorted(relation.osm_id for relation in group["relations"]),
        "osm_way_ids": sorted(group["way_ids"]), "geometry_complete": geometry_complete,
    }
    if actual_wikidata_id(wikidata_id) is None:
        properties["river_id"] = wikidata_id
    if diagram_wikidata_ids is not None:
        properties["diagram_available"] = wikidata_id in diagram_wikidata_ids
    return properties


def build_catalogue(dataset, diagram_wikidata_ids=None, region_bbox=None, *,
                    geometry_backend="python", rust_command=None, rust_timeout=300):
    if geometry_backend not in {"python", "rust", "compare"}:
        raise ValueError("Unbekanntes Katalog-Geometriebackend")
    groups = _catalogue_groups(dataset)
    rust_output = None
    if geometry_backend != "python":
        from .catalogue_rust import rust_geometries
        rust_output = rust_geometries(dataset, groups, rust_command, rust_timeout)

    features = []
    for wikidata_id, group in sorted(groups.items()):
        if geometry_backend == "rust":
            geometry = rust_output[wikidata_id]
            segments = geometry["segments"]
            missing_way_ids = geometry["missing_way_ids"]
            missing_node_ids = geometry["missing_node_ids"]
            bbox = geometry["bbox"]
        else:
            segments, missing_way_ids, missing_node_ids = _way_segments(dataset, group["way_ids"])
            bbox = _bbox(segments)
            if geometry_backend == "compare":
                expected = {"id": wikidata_id, "segments": segments,
                            "missing_way_ids": missing_way_ids,
                            "missing_node_ids": missing_node_ids, "bbox": bbox}
                # Preserve list order, exact coordinate values and signed zero.
                encode = lambda value: json.dumps(value, sort_keys=True, allow_nan=False)
                if encode(expected) != encode(rust_output[wikidata_id]):
                    raise ValueError(f"Rust-Katalog weicht bei {wikidata_id} von Python ab")
        properties = _group_properties(wikidata_id, group, diagram_wikidata_ids,
            not (missing_way_ids or missing_node_ids or group["missing_relation_ids"]))

        feature = {
            "type": "Feature",
            "id": f"waterway-{wikidata_id}",
            "properties": properties,
            "geometry": _feature_geometry(segments),
        }
        if bbox is not None:
            feature["bbox"] = bbox
        features.append(feature)

    catalogue = {
        "type": "FeatureCollection",
        "schema_version": CATALOGUE_SCHEMA_VERSION,
        "generator": {
            "name": "osm-river-fahrplan",
            "version": __version__,
        },
        "features": features,
    }
    feature_bboxes = [feature.get("bbox") for feature in features if feature.get("bbox")]
    if feature_bboxes:
        catalogue["bbox"] = [
            min(bbox[0] for bbox in feature_bboxes),
            min(bbox[1] for bbox in feature_bboxes),
            max(bbox[2] for bbox in feature_bboxes),
            max(bbox[3] for bbox in feature_bboxes),
        ]
    return filter_catalogue(catalogue, region_bbox)


def manifest_wikidata_ids(path):
    manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    return {
        entry.get("river_id") or entry["wikidata_id"]
        for entry in manifest.get("rivers", [])
        if entry.get("wikidata_id")
    }


def catalogue_for_publication(source_catalogue, diagram_wikidata_ids=None, region_bbox=None):
    """Reuse immutable geometry; isolate mutable publication metadata/features.

    The source is the unfiltered catalogue built from the same unchanged dataset.
    Coordinate arrays are shared and must remain read-only in publication steps.
    """
    catalogue = {key: ([] if key == "features" else deepcopy(value))
                 for key, value in source_catalogue.items()}
    for source in source_catalogue["features"]:
        feature = dict(source)
        properties = deepcopy(source["properties"])
        properties.pop("diagram_available", None)
        if diagram_wikidata_ids is not None:
            river_id = properties.get("river_id") or properties["wikidata_id"]
            properties["diagram_available"] = river_id in diagram_wikidata_ids
        feature["properties"] = properties
        if "bbox" in feature:
            feature["bbox"] = list(feature["bbox"])
        catalogue["features"].append(feature)
    return filter_catalogue(catalogue, region_bbox)


def write_catalogue(
    dataset,
    path,
    diagram_wikidata_ids=None,
    region_bbox=None,
    *,
    source_catalogue=None,
    geometry_backend="python",
    rust_command=None,
    rust_timeout=300,
    phase_times=None,
):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if source_catalogue is not None and geometry_backend != "python":
        raise ValueError("Backendvergleich benötigt einen frischen Katalogaufbau")
    started = time.perf_counter()
    catalogue = (build_catalogue(dataset, diagram_wikidata_ids, region_bbox,
                                geometry_backend=geometry_backend,
                                rust_command=rust_command, rust_timeout=rust_timeout)
                 if source_catalogue is None else
                 catalogue_for_publication(source_catalogue, diagram_wikidata_ids, region_bbox))
    if phase_times is not None:
        phase_times['catalogue_build_seconds'] = time.perf_counter() - started
    started = time.perf_counter()
    encoded = json.dumps(catalogue, ensure_ascii=False, separators=(",", ":")) + "\n"
    if phase_times is not None:
        phase_times['file_json_seconds'] = time.perf_counter() - started
    started = time.perf_counter()
    path.write_text(encoded, encoding="utf-8")
    if phase_times is not None:
        phase_times['file_write_seconds'] = time.perf_counter() - started
    return path, catalogue


def make_parser():
    parser = argparse.ArgumentParser(
        description="Räumlichen Katalog der Gewässer mit Wikidata-ID erzeugen"
    )
    parser.add_argument(
        "--osm-input",
        action="append",
        type=Path,
        default=[],
        help="OSM-Rohdatendatei; kann mehrfach angegeben werden",
    )
    parser.add_argument(
        "--pbf-input",
        action="append",
        type=Path,
        default=[],
        help="regionaler OSM-PBF-Extrakt; kann mehrfach angegeben werden",
    )
    parser.add_argument(
        "--osmium-command",
        default="osmium",
        help="Pfad zum osmium-Executable (Standard: osmium)",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        help="optionales Artefaktmanifest für diagram_available",
    )
    parser.add_argument(
        "--region-bbox",
        type=parse_region_bbox,
        metavar="MIN_LON,MIN_LAT,MAX_LON,MAX_LAT",
        help="nur Gewässer mit tatsächlicher Geometrie in diesem Bereich",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--backend", choices=["python", "rust"], default="python",
                        help="vollständiger Katalogexport; Rust nur für reine PBF-Eingaben, Standard Python")
    parser.add_argument("--geometry-backend", choices=["python", "rust", "compare"],
                        default="python", help="optionaler Katalogprototyp; Standard Python")
    parser.add_argument("--rust-command", type=Path, help="Pfad zum Rust-Katalogworker")
    parser.add_argument("--rust-timeout", type=float, default=300,
                        help="Timeout des Rust-Workers in Sekunden")
    return parser


def main(argv=None):
    parser = make_parser()
    args = parser.parse_args(argv)
    if args.backend == "rust":
        if not args.pbf_input or args.osm_input:
            parser.error("--backend rust benötigt reine --pbf-input-Eingaben; für JSON/Mischdaten --backend python verwenden")
        if not args.rust_command:
            parser.error("--backend rust benötigt --rust-command")
        if args.geometry_backend != "python":
            parser.error("--backend rust kann nicht mit --geometry-backend rust/compare kombiniert werden")
    try:
        available = manifest_wikidata_ids(args.manifest) if args.manifest else None
        if args.backend == "rust":
            from .catalogue_rust import write_pbf_rust_catalogue
            from .pbf import OSMIUM_FILTER_EXPRESSIONS
            args.output.parent.mkdir(parents=True, exist_ok=True)
            # Preserve the CLI's overwrite behavior, publish only after success.
            with tempfile.TemporaryDirectory(dir=args.output.parent, prefix="catalogue-cli-") as directory:
                temporary = Path(directory) / "catalogue.geojson"
                result = write_pbf_rust_catalogue(
                    args.pbf_input, temporary, command=args.rust_command.resolve(),
                    osmium_command=args.osmium_command, filters=OSMIUM_FILTER_EXPRESSIONS,
                    timeout=args.rust_timeout, diagram_wikidata_ids=available,
                    region_bbox=args.region_bbox,
                )
                # The native worker has exited before the final summary is read.
                # No Python OSM dataset or second PBF import is constructed.
                catalogue = json.loads(temporary.read_text(encoding="utf-8"))
                features = catalogue.get("features") if type(catalogue) is dict else None
                if (type(catalogue) is not dict
                        or catalogue.get("type") != "FeatureCollection"
                        or catalogue.get("schema_version") != CATALOGUE_SCHEMA_VERSION
                        or type(features) is not list or len(features) != result["features"]
                        or any(type(feature) is not dict
                               or type(feature.get("properties")) is not dict
                               or type(feature["properties"].get("geometry_complete")) is not bool
                               for feature in features)):
                    raise ValueError("Rust-Katalogausgabe entspricht nicht der Exportbestätigung")
                incomplete = sum(not feature["properties"]["geometry_complete"]
                                 for feature in catalogue["features"])
                temporary.replace(args.output)
                path = args.output
        else:
            dataset = OsmDataset()
            for path in args.osm_input:
                dataset.merge_json(json.loads(path.read_text(encoding="utf-8")))
            for path in args.pbf_input:
                dataset.merge_dataset(load_pbf_dataset(path, args.osmium_command))
            path, catalogue = write_catalogue(
                dataset, args.output, available, args.region_bbox,
                geometry_backend=args.geometry_backend, rust_command=args.rust_command,
                rust_timeout=args.rust_timeout,
            )
        if args.backend == "python":
            incomplete = sum(
                not feature["properties"]["geometry_complete"]
                for feature in catalogue["features"]
            )
        print(
            f"Gewässerkatalog: {len(catalogue['features'])} Gewässer nach {path}; "
            f"{incomplete} unvollständige Geometrien"
        )
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Fehler: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

