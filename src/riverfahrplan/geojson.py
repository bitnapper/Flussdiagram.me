import json
from pathlib import Path

from .relation_members import relation_way_ids


GEOJSON_SCHEMA_VERSION = 2


def _node_coordinates(dataset, node_ids):
    if any(node_id not in dataset.nodes for node_id in node_ids):
        return None
    return [
        [dataset.nodes[node_id].lon, dataset.nodes[node_id].lat]
        for node_id in node_ids
    ]


def _way_geometry(dataset, way_id, force_line=False):
    way = dataset.ways.get(way_id)
    if way is None:
        return None
    coordinates = _node_coordinates(dataset, way.node_ids)
    if coordinates is None or len(coordinates) < 2:
        return None
    is_area = (
        not force_line
        and len(coordinates) >= 4
        and way.node_ids[0] == way.node_ids[-1]
        and (
            way.tags.get("area") == "yes"
            or way.tags.get("natural") == "water"
            or way.tags.get("water") is not None
        )
    )
    if is_area:
        return {"type": "Polygon", "coordinates": [coordinates]}
    return {"type": "LineString", "coordinates": coordinates}


def _ways_geometry(dataset, way_ids, force_line=False):
    geometries = [
        geometry
        for way_id in dict.fromkeys(way_ids)
        if (geometry := _way_geometry(dataset, way_id, force_line)) is not None
    ]
    if not geometries:
        return None
    if len(geometries) == 1:
        return geometries[0]
    if all(geometry["type"] == "LineString" for geometry in geometries):
        return {
            "type": "MultiLineString",
            "coordinates": [geometry["coordinates"] for geometry in geometries],
        }
    return {"type": "GeometryCollection", "geometries": geometries}


def _object_geometry(dataset, object_type, osm_id):
    if object_type == "node":
        node = dataset.nodes.get(osm_id)
        if node is None:
            return None
        return {"type": "Point", "coordinates": [node.lon, node.lat]}
    if object_type == "way":
        return _way_geometry(dataset, osm_id)
    if object_type == "relation":
        relation = dataset.relations.get(osm_id)
        if relation is None:
            return None
        member_way_ids, _ = relation_way_ids(dataset, relation)
        return _ways_geometry(dataset, member_way_ids)
    return None


def _identity_properties(node_ids=(), way_ids=(), relation_ids=()):
    return {
        "osm_node_ids": sorted(set(node_ids)),
        "osm_way_ids": sorted(set(way_ids)),
        "osm_relation_ids": sorted(set(relation_ids)),
    }


def _diagram_feature(
    feature_id,
    object_type,
    kind,
    label,
    geometry,
    *,
    node_ids=(),
    way_ids=(),
    relation_ids=(),
):
    if geometry is None:
        return None
    return {
        "type": "Feature",
        "id": feature_id,
        "properties": {
            "feature_type": "diagram_object",
            "diagram_object_type": object_type,
            "kind": kind,
            "label": label,
            **_identity_properties(node_ids, way_ids, relation_ids),
        },
        "geometry": geometry,
    }


def _diagram_features(model, dataset):
    features = []

    for event in model.events:
        object_type = event.object_type or "node"
        osm_id = event.osm_id if event.osm_id is not None else event.node_id
        if osm_id is None:
            continue
        identities = {f"{object_type}_ids": [osm_id]}
        feature = _diagram_feature(
            f"diagram-event-{object_type}-{osm_id}",
            "event",
            event.kind,
            event.label,
            _object_geometry(dataset, object_type, osm_id),
            **identities,
        )
        if feature is not None:
            features.append(feature)

    for branch in model.branches:
        way_ids = list(dict.fromkeys([branch.way_id, *branch.way_ids]))
        relation_ids = [branch.relation_id] if branch.relation_id is not None else []
        geometry = (
            _object_geometry(dataset, "relation", branch.relation_id)
            if branch.relation_id is not None
            else None
        ) or _ways_geometry(dataset, way_ids, force_line=True)
        feature = _diagram_feature(
            f"diagram-branch-way-{branch.way_id}",
            "branch",
            branch.kind,
            branch.label,
            geometry,
            way_ids=way_ids,
            relation_ids=relation_ids,
        )
        if feature is not None:
            features.append(feature)

        for index, route in enumerate(branch.side_paths):
            route_feature = _diagram_feature(
                f"diagram-side-route-{branch.way_id}-{index}",
                "branch", "side_route", branch.label,
                _ways_geometry(dataset, route["way_ids"], force_line=True),
                way_ids=route["way_ids"],
            )
            if route_feature is not None:
                features.append(route_feature)

        for child in branch.side_tributaries:
            child_way_ids = list(dict.fromkeys([child.way_id, *child.way_ids]))
            child_relation_ids = ([child.relation_id]
                                  if child.relation_id is not None else [])
            child_geometry = (
                _object_geometry(dataset, "relation", child.relation_id)
                if child.relation_id is not None else None
            ) or _ways_geometry(dataset, child_way_ids, force_line=True)
            child_feature = _diagram_feature(
                f"diagram-branch-way-{child.way_id}", "branch", child.kind,
                child.label, child_geometry, way_ids=child_way_ids,
                relation_ids=child_relation_ids,
            )
            if child_feature is not None:
                features.append(child_feature)

        for event in branch.side_events:
            object_type = event.object_type or "node"
            osm_id = event.osm_id if event.osm_id is not None else event.node_id
            if osm_id is None:
                continue
            event_feature = _diagram_feature(
                f"diagram-event-{object_type}-{osm_id}", "event", event.kind,
                event.label, _object_geometry(dataset, object_type, osm_id),
                **{f"{object_type}_ids": [osm_id]},
            )
            if event_feature is not None:
                features.append(event_feature)

    for passage in model.passages:
        identities = {f"{passage.object_type}_ids": [passage.osm_id]}
        feature = _diagram_feature(
            f"diagram-passage-{passage.object_type}-{passage.osm_id}",
            "passage",
            passage.kind,
            passage.label,
            _object_geometry(dataset, passage.object_type, passage.osm_id),
            **identities,
        )
        if feature is not None:
            features.append(feature)

    for object_type, record in (
        ("mouth_receiver", model.mouth_receiver),
        ("source_waterbody", model.source_waterbody),
    ):
        if record is None:
            continue
        identities = {f"{record.object_type}_ids": [record.osm_id]}
        feature_role = object_type.replace("_", "-")
        feature = _diagram_feature(
            f"diagram-{feature_role}-{record.object_type}-{record.osm_id}",
            object_type,
            record.kind,
            record.name,
            _object_geometry(dataset, record.object_type, record.osm_id),
            **identities,
        )
        if feature is not None:
            features.append(feature)

    for branch in model.source_branches:
        way_ids = list(dict.fromkeys([branch.way_id, *branch.way_ids]))
        relation_ids = [branch.relation_id] if branch.relation_id is not None else []
        geometry = (
            _object_geometry(dataset, "relation", branch.relation_id)
            if branch.relation_id is not None
            else None
        ) or _ways_geometry(dataset, way_ids, force_line=True)
        feature = _diagram_feature(
            f"diagram-source-branch-way-{branch.way_id}",
            "source_branch",
            branch.waterway_type,
            branch.name,
            geometry,
            way_ids=way_ids,
            relation_ids=relation_ids,
        )
        if feature is not None:
            features.append(feature)

    return features


def river_geojson(model, dataset, *, backend="python", rust_command=None, retained_model_key=None):
    from .river_geojson_rust import collect
    return collect(model, dataset, backend=backend, rust_command=rust_command,
                   reference=lambda: river_geojson_python(model, dataset), retained_model_key=retained_model_key)


def river_geojson_python(model, dataset):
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
        if (relation.tags.get("wikidata") == model.wikidata_id
            or f"R{relation.osm_id}" == model.wikidata_id)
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
                    "wikidata_id": model.wikidata_id if model.wikidata_id.startswith("Q") else None,
                    **({"river_id": model.wikidata_id} if model.wikidata_id.startswith(("R", "W")) else {}),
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
            },
            *_diagram_features(model, dataset),
        ],
    }


def write_river_geojson(model, dataset, path, progress=None, *, backend="python", rust_command=None, retained_model_key=None, prepared_geojson=None):
    if prepared_geojson is not None and backend == "python":
        raise ValueError("Prepared GeoJSON requires a native adapter")
    path = Path(path)
    if backend != "python":
        from .river_geojson_rust import collect
        collect(model, dataset, backend=backend, rust_command=rust_command, output_path=path, retained_model_key=retained_model_key,
                **({"prepared_geojson":prepared_geojson} if prepared_geojson is not None else {}),
                reference=lambda: river_geojson_python(model, dataset))
        if progress is not None:
            progress(f"GeoJSON: geschrieben nach {path}")
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(river_geojson(model, dataset, backend=backend, rust_command=rust_command), ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    if progress is not None:
        progress(f"GeoJSON: geschrieben nach {path}")
    return path
