import json
from pathlib import Path


GEOJSON_SCHEMA_VERSION = 1


def river_geojson(model, dataset):
    """Return the mapped main stem as a web-ready GeoJSON FeatureCollection.

    ``RiverModel.main_path`` is ordered from mouth to source because river
    kilometres are measured from the mouth. GeoJSON is deliberately emitted
    in flow direction, from source to mouth.
    """
    missing_node_ids = [
        node_id for node_id in model.main_path if node_id not in dataset.nodes
    ]
    if missing_node_ids:
        missing = ", ".join(str(node_id) for node_id in missing_node_ids[:10])
        suffix = "" if len(missing_node_ids) <= 10 else ", …"
        raise ValueError(
            "GeoJSON kann nicht erzeugt werden; Koordinaten fehlen für "
            f"Hauptlauf-Nodes: {missing}{suffix}"
        )

    coordinates = [
        [dataset.nodes[node_id].lon, dataset.nodes[node_id].lat]
        for node_id in reversed(model.main_path)
    ]
    if len(coordinates) < 2:
        raise ValueError("GeoJSON-Hauptlauf benötigt mindestens zwei Nodes")

    relation_ids = sorted(
        relation.osm_id
        for relation in dataset.relations.values()
        if relation.tags.get("wikidata") == model.wikidata_id
        and (
            relation.tags.get("type") == "waterway"
            or relation.tags.get("waterway") is not None
        )
    )
    longitudes = [coordinate[0] for coordinate in coordinates]
    latitudes = [coordinate[1] for coordinate in coordinates]

    return {
        "type": "FeatureCollection",
        "schema_version": GEOJSON_SCHEMA_VERSION,
        "bbox": [
            min(longitudes),
            min(latitudes),
            max(longitudes),
            max(latitudes),
        ],
        "features": [
            {
                "type": "Feature",
                "id": f"river-{model.wikidata_id}",
                "properties": {
                    "feature_type": "main_stem",
                    "name": model.name,
                    "wikidata_id": model.wikidata_id,
                    "osm_relation_ids": relation_ids,
                    "source_node_id": model.source_node_id,
                    "mouth_node_id": model.mouth_node_id,
                    "length_km": model.main_length_km,
                    "coordinate_order": "source_to_mouth",
                },
                "geometry": {
                    "type": "LineString",
                    "coordinates": coordinates,
                },
            }
        ],
    }


def write_river_geojson(model, dataset, path, progress=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(river_geojson(model, dataset), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if progress is not None:
        progress(f"GeoJSON: geschrieben nach {path}")
    return path
