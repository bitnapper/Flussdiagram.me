"""Locate missing waterways in an existing regional build without rebuilding."""

import argparse
import json
from pathlib import Path
from .detail_io import read_json


def _diagram_matches(manifest, output_dir, key, value):
    """Look up OSM objects rendered within another river's diagram."""
    if output_dir is None:
        return []
    matches = []
    root = Path(output_dir).resolve()
    for river in manifest.get("rivers", []):
        artifacts = river.get("artifacts", {})
        relative = artifacts.get("river_json" if artifacts.get("browser_diagram") else "geojson")
        if not relative:
            continue
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"GeoJSON-Pfad außerhalb des Builds: {relative}")
        document = read_json(path)
        for feature in document.get("geojson", document).get("features", []):
            properties = feature.get("properties", {})
            if properties.get("feature_type") == "diagram_object" and value in properties.get(key, []):
                matches.append({"wikidata_id": river["wikidata_id"],
                                "name": river.get("name"),
                                "kind": properties.get("kind"),
                                "label": properties.get("label")})
    return matches


def diagnose(report, catalogue, manifest, *, output_dir=None, wikidata_id=None, osm_relation_id=None, osm_way_id=None):
    """Classify the build stage reached by one QID or OSM object."""
    if sum(value is not None for value in (wikidata_id, osm_relation_id, osm_way_id)) != 1:
        raise ValueError("Genau eine QID oder OSM-ID angeben")
    key, value = (
        ("wikidata_id", wikidata_id) if wikidata_id is not None else
        ("osm_relation_ids", osm_relation_id) if osm_relation_id is not None else
        ("osm_way_ids", osm_way_id)
    )
    features = [feature for feature in catalogue.get("features", [])
                if (feature.get("properties", {}).get(key) == value if key == "wikidata_id"
                    else value in feature.get("properties", {}).get(key, []))]
    if not features and wikidata_id is None:
        matches = _diagram_matches(manifest, output_dir, key, value)
        if matches:
            return {"status": "rendered_as_branch", "query": {key: value},
                    "diagrams": matches,
                    "detail": "OSM-Objekt erscheint in einem Gewässerdiagramm; Darstellung dort prüfen."}
        return {"status": "not_in_catalogue", "query": {key: value},
                "detail": "OSM-Objekt fehlt im veröffentlichten Katalog; PBF-Abdeckung, Wikidata-Tag und Regionsfilter prüfen."}
    qid = wikidata_id or features[0]["properties"].get("river_id") or features[0]["properties"]["wikidata_id"]
    result = next((item for item in report.get("rivers", []) if item.get("wikidata_id") == qid), None)
    feature = next((item for item in features if (item["properties"].get("river_id") or item["properties"].get("wikidata_id")) == qid), None)
    response = {"wikidata_id": qid, "query": {key: value}}
    if result and result.get("status") == "error":
        return {**response, "status": "render_failed", "error_type": result.get("error_type"),
                "detail": result.get("message")}
    if not feature:
        return {**response, "status": "not_in_catalogue",
                "detail": "QID fehlt im veröffentlichten Katalog; PBF-Abdeckung, Wikidata-Tag und Regionsfilter prüfen."}
    response["geometry_complete"] = feature["properties"].get("geometry_complete")
    if result is None:
        return {**response, "status": "not_selected",
                "detail": "Im Katalog vorhanden, aber in diesem Lauf nicht zum Rendern ausgewählt."}
    entry = next((item for item in manifest.get("rivers", []) if (item.get("river_id") or item.get("wikidata_id")) == qid), None)
    if entry is None:
        return {**response, "status": "missing_manifest_entry",
                "detail": "Renderlauf erfolgreich, aber Gewässer fehlt im Manifest."}
    return {**response, "status": "rendered", "name": entry.get("name"),
            "detail": "Im Katalog, Buildbericht und Manifest vorhanden; Darstellung im Frontend prüfen."}


def make_parser():
    parser = argparse.ArgumentParser(description="Fehlende Gewässer in einem bestehenden Regional-Build eingrenzen")
    parser.add_argument("--output-dir", type=Path, required=True, help="Verzeichnis mit build-report.json")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--wikidata-id")
    group.add_argument("--osm-relation-id", type=int)
    group.add_argument("--osm-way-id", type=int)
    return parser


def main(argv=None):
    parser = make_parser()
    args = parser.parse_args(argv)
    try:
        data = [json.loads((args.output_dir / name).read_text(encoding="utf-8"))
                for name in ("build-report.json", "catalogue.geojson", "manifest.json")]
        result = diagnose(*data, output_dir=args.output_dir, wikidata_id=args.wikidata_id,
                          osm_relation_id=args.osm_relation_id, osm_way_id=args.osm_way_id)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
