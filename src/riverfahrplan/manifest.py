import argparse
import json
from pathlib import Path

from . import __version__
from .geojson import GEOJSON_SCHEMA_VERSION


MANIFEST_SCHEMA_VERSION = 1
OSM_SEARCH_NAME_KEYS = (
    "name", "name:de", "name:en", "nickname", "full_name", "short_name",
    "alt_name", "old_name", "official_name", "loc_name", "reg_name",
    "nat_name", "int_name",
)
DIAGRAM_IDENTITY_KEYS = (
    "osm_node_ids",
    "osm_way_ids",
    "osm_relation_ids",
)


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _relative_path(path, base_dir):
    path = Path(path).resolve()
    base_dir = Path(base_dir).resolve()
    try:
        return path.relative_to(base_dir).as_posix()
    except ValueError as exc:
        raise ValueError(
            f"Artefakt liegt außerhalb des Manifestverzeichnisses: {path}"
        ) from exc


def _validate_diagram_identities(properties, feature_id, path):
    identity_count = 0
    for key in DIAGRAM_IDENTITY_KEYS:
        values = properties.get(key)
        if not isinstance(values, list):
            raise ValueError(
                f"GeoJSON-Diagrammobjekt {feature_id} benötigt {key} als Liste: "
                f"{path}"
            )
        if any(type(osm_id) is not int or osm_id <= 0 for osm_id in values):
            raise ValueError(
                f"GeoJSON-Diagrammobjekt {feature_id} enthält ungültige "
                f"OSM-IDs in {key}: {path}"
            )
        if len(values) != len(set(values)):
            raise ValueError(
                f"GeoJSON-Diagrammobjekt {feature_id} enthält doppelte "
                f"OSM-IDs in {key}: {path}"
            )
        identity_count += len(values)
    if identity_count == 0:
        raise ValueError(
            f"GeoJSON-Diagrammobjekt {feature_id} enthält keine OSM-Identität: "
            f"{path}"
        )


def _validate_river_geojson(geojson, path):
    if not isinstance(geojson, dict):
        raise ValueError(f"Ungültige GeoJSON-Collection: {path}")
    if geojson.get("schema_version") != GEOJSON_SCHEMA_VERSION:
        raise ValueError(
            f"Nicht unterstützte River-GeoJSON-Schemaversion: "
            f"{geojson.get('schema_version')!r}; erwartet "
            f"{GEOJSON_SCHEMA_VERSION}: {path}"
        )
    features = geojson.get("features")
    if geojson.get("type") != "FeatureCollection" or not isinstance(
        features, list
    ) or not features:
        raise ValueError(f"Ungültige GeoJSON-Collection: {path}")

    for index, feature in enumerate(features):
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise ValueError(f"Ungültiges GeoJSON-Feature an Position {index}: {path}")
        feature_id = feature.get("id")
        if not isinstance(feature_id, str) or not feature_id:
            raise ValueError(f"GeoJSON-Feature ohne gültige ID an Position {index}: {path}")
        properties = feature.get("properties")
        if not isinstance(properties, dict):
            raise ValueError(f"GeoJSON-Feature {feature_id} ohne Properties: {path}")
        expected_type = "main_stem" if index == 0 else "diagram_object"
        if properties.get("feature_type") != expected_type:
            raise ValueError(
                f"GeoJSON-Feature {feature_id} benötigt feature_type="
                f"{expected_type}: {path}"
            )
        if expected_type == "diagram_object":
            object_type = properties.get("diagram_object_type")
            if not isinstance(object_type, str) or not object_type:
                raise ValueError(
                    f"GeoJSON-Diagrammobjekt {feature_id} ohne gültigen "
                    f"diagram_object_type: {path}"
                )
            _validate_diagram_identities(properties, feature_id, path)

    bbox = geojson.get("bbox")
    if not isinstance(bbox, list) or len(bbox) != 4:
        raise ValueError(f"GeoJSON ohne gültige bbox: {path}")
    return features[0]["properties"], bbox


def _main_osm_objects(model):
    return (
        record for record in model.get("metadata", {}).get("osm_objects", [])
        if "main" in record.get("roles", [])
    )


def osm_search_names(model):
    """Return distinct OSM name variants on the indexed waterway or waterbody."""
    names = set()
    for record in _main_osm_objects(model):
        if record.get("object_type") not in {"way", "relation"}:
            continue
        tags = record.get("tags", {})
        for key in OSM_SEARCH_NAME_KEYS:
            value = tags.get(key)
            if isinstance(value, str):
                names.update(name for part in value.split(";") if (name := part.strip()))
    names.discard(model.get("name"))
    return sorted(names)


def _lawa_ids(model):
    """Index OSM ref:fgkz values belonging to the main watercourse."""
    values = set()
    for record in _main_osm_objects(model):
        if record["object_type"] not in {"way", "relation"}:
            continue
        for value in record.get("tags", {}).get("ref:fgkz", "").split(";"):
            value = value.strip()
            if value:
                values.add(value)
    return sorted(values)


def manifest_entry(case_dir, base_dir, *, backend="python", rust_command=None):
    from .manifest_rust import collect
    return collect([case_dir], base_dir, mode="entry", backend=backend, rust_command=rust_command,
                   reference=lambda: manifest_entry_python(case_dir, base_dir))


def manifest_entry_python(case_dir, base_dir):
    """Build and validate one manifest entry from a rendered case directory."""
    case_dir = Path(case_dir)
    model_path = case_dir / "river.json"
    if not model_path.is_file():
        raise ValueError(f"River-JSON fehlt: {model_path}")

    model = _read_json(model_path)
    wikidata_id = model.get("river_id") or model.get("wikidata_id")
    name = model.get("name")
    if not wikidata_id or not name:
        raise ValueError(f"River-JSON ohne wikidata_id oder name: {model_path}")

    paths = {
        "svg": case_dir / f"{wikidata_id}.svg",
        "river_json": model_path,
        "geojson": case_dir / f"{wikidata_id}.geojson",
    }
    missing = [key for key, path in paths.items() if not path.is_file()]
    if missing:
        raise ValueError(
            f"Unvollständige Artefakte für {wikidata_id}: {', '.join(missing)}"
        )
    # The web always needs the embedded variant at the unsuffixed URL.
    with paths["svg"].open("rb") as svg_file:
        if b'data-embedded="true"' not in svg_file.read(1024 * 1024):
            raise ValueError(f"Web-SVG ist nicht eingebettet: {paths['svg']}")
    standalone = case_dir / f"{wikidata_id}-standalone.svg"
    if standalone.is_file():
        paths["standalone_svg"] = standalone

    geojson = _read_json(paths["geojson"])
    properties, bbox = _validate_river_geojson(geojson, paths["geojson"])
    if (properties.get("river_id") or properties.get("wikidata_id")) != wikidata_id:
        raise ValueError(
            f"QID stimmt zwischen River-JSON und GeoJSON nicht überein: "
            f"{wikidata_id} != {properties.get('wikidata_id')}"
        )

    entry = {
        "wikidata_id": model.get("wikidata_id"),
        "name": name,
        "length_km": model.get("main_length_km"),
        "source_kind": model.get("source_kind"),
        "bbox": bbox,
        "osm_way_ids": sorted(
            record["osm_id"] for record in _main_osm_objects(model)
            if record["object_type"] == "way"
        ),
        "osm_relation_ids": properties.get("osm_relation_ids", []),
        "lawa_ids": _lawa_ids(model),
        "geojson_schema_version": geojson.get("schema_version"),
        "artifacts": {
            key: _relative_path(path, base_dir) for key, path in paths.items()
        },
    }
    if model.get("river_id"):
        entry["river_id"] = wikidata_id
    receiver = model.get("mouth_receiver")
    if isinstance(receiver, dict):
        receiver_name = receiver.get("name")
        if isinstance(receiver_name, str) and receiver_name:
            entry["mouth_receiver_name"] = receiver_name
    if wikidata_id.startswith("W"):
        mouth_way = model.get("metadata", {}).get("mouth_way_id")
        if type(mouth_way) is int and mouth_way in entry["osm_way_ids"]:
            entry["mouth_way_id"] = mouth_way
    if names := osm_search_names(model):
        entry["search_names"] = names
    return entry


def build_manifest(case_dirs, base_dir, *, backend="python", rust_command=None):
    from .manifest_rust import collect
    case_dirs = tuple(case_dirs)
    return collect(case_dirs, base_dir, mode="build", backend=backend, rust_command=rust_command,
                   reference=lambda: build_manifest_python(case_dirs, base_dir))


def build_manifest_python(case_dirs, base_dir):
    entries = [manifest_entry(case_dir, base_dir) for case_dir in case_dirs]
    entries.sort(key=lambda entry: entry.get("river_id") or entry["wikidata_id"])
    wikidata_ids = [entry.get("river_id") or entry["wikidata_id"] for entry in entries]
    duplicates = sorted(
        wikidata_id
        for wikidata_id in set(wikidata_ids)
        if wikidata_ids.count(wikidata_id) > 1
    )
    if duplicates:
        raise ValueError(
            "Wikidata-ID mehrfach im Manifest: " + ", ".join(duplicates)
        )
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "generator": {
            "name": "osm-river-fahrplan",
            "version": __version__,
        },
        "rivers": entries,
    }


def write_manifest(case_dirs, path, *, backend="python", rust_command=None):
    path = Path(path)
    if backend != "python":
        from .manifest_rust import collect
        case_dirs = tuple(case_dirs)
        manifest = collect(case_dirs, path.parent, mode="write", backend=backend,
                           rust_command=rust_command, output_path=path,
                           reference=lambda: build_manifest_python(case_dirs, path.parent))
        return path, manifest
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest = build_manifest(case_dirs, path.parent, backend=backend, rust_command=rust_command)
    path.write_text(
        json.dumps(manifest, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return path, manifest


def make_parser():
    parser = argparse.ArgumentParser(
        description="Web-Manifest aus vollständig gerenderten Flussfällen erzeugen"
    )
    parser.add_argument(
        "case_dirs",
        nargs="*",
        type=Path,
        help="Fallverzeichnisse mit river.json, SVGs und GeoJSON",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Zieldatei des Manifests",
    )
    parser.add_argument("--backend", choices=("python", "rust", "compare"), default="rust",
                        help="Manifest-Backend (Standard: rust)")
    parser.add_argument("--rust-command", type=Path,
                        help="Worker-Pfad; sonst Release-Binary im Checkout, danach PATH")
    return parser


def main(argv=None):
    args = make_parser().parse_args(argv)
    try:
        if args.backend != "python":
            from .cli import resolve_rust_command
            args.rust_command = resolve_rust_command(args.rust_command, python_option="--backend python")
        path, manifest = write_manifest(args.case_dirs, args.output,
                                       backend=args.backend, rust_command=args.rust_command)
        print(f"Manifest: {len(manifest['rivers'])} Flüsse geschrieben nach {path}")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Fehler: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
