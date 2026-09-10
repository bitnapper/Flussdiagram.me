import argparse
import json
from pathlib import Path

from . import __version__


MANIFEST_SCHEMA_VERSION = 1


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


def manifest_entry(case_dir, base_dir):
    """Build and validate one manifest entry from a rendered case directory."""
    case_dir = Path(case_dir)
    model_path = case_dir / "river.json"
    if not model_path.is_file():
        raise ValueError(f"River-JSON fehlt: {model_path}")

    model = _read_json(model_path)
    wikidata_id = model.get("wikidata_id")
    name = model.get("name")
    if not wikidata_id or not name:
        raise ValueError(f"River-JSON ohne wikidata_id oder name: {model_path}")

    paths = {
        "svg": case_dir / f"{wikidata_id}.svg",
        "embedded_svg": case_dir / f"{wikidata_id}-embedded.svg",
        "river_json": model_path,
        "geojson": case_dir / f"{wikidata_id}.geojson",
    }
    missing = [key for key, path in paths.items() if not path.is_file()]
    if missing:
        raise ValueError(
            f"Unvollständige Artefakte für {wikidata_id}: {', '.join(missing)}"
        )

    geojson = _read_json(paths["geojson"])
    if geojson.get("type") != "FeatureCollection" or not geojson.get("features"):
        raise ValueError(f"Ungültige GeoJSON-Collection: {paths['geojson']}")
    feature = geojson["features"][0]
    properties = feature.get("properties", {})
    if properties.get("wikidata_id") != wikidata_id:
        raise ValueError(
            f"QID stimmt zwischen River-JSON und GeoJSON nicht überein: "
            f"{wikidata_id} != {properties.get('wikidata_id')}"
        )
    bbox = geojson.get("bbox")
    if not isinstance(bbox, list) or len(bbox) != 4:
        raise ValueError(f"GeoJSON ohne gültige bbox: {paths['geojson']}")

    return {
        "wikidata_id": wikidata_id,
        "name": name,
        "length_km": model.get("main_length_km"),
        "source_kind": model.get("source_kind"),
        "bbox": bbox,
        "osm_relation_ids": properties.get("osm_relation_ids", []),
        "geojson_schema_version": geojson.get("schema_version"),
        "artifacts": {
            key: _relative_path(path, base_dir) for key, path in paths.items()
        },
    }


def build_manifest(case_dirs, base_dir):
    entries = [manifest_entry(case_dir, base_dir) for case_dir in case_dirs]
    entries.sort(key=lambda entry: entry["wikidata_id"])
    wikidata_ids = [entry["wikidata_id"] for entry in entries]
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


def write_manifest(case_dirs, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest = build_manifest(case_dirs, path.parent)
    path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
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
    return parser


def main():
    args = make_parser().parse_args()
    try:
        path, manifest = write_manifest(args.case_dirs, args.output)
        print(f"Manifest: {len(manifest['rivers'])} Flüsse geschrieben nach {path}")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Fehler: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
