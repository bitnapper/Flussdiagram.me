"""Native GeoJSON feature assembly and strict compatibility serialization."""
import math
import hashlib
import json
import os
from pathlib import Path
from .graph_rust import _run
from .artifact_writes import staged_artifact


def write(model, dataset, path, progress=None, *, rust_command, backend="rust", reference=None,
          retained_model_key=None, prepared_geojson=None):
    """Write an artifact through the native GeoJSON adapter."""
    if backend == "python":
        raise ValueError("GeoJSON file adapter requires a native backend")
    path = Path(path)
    collect(model, dataset, backend=backend, rust_command=rust_command, reference=reference,
            output_path=path, retained_model_key=retained_model_key, prepared_geojson=prepared_geojson)
    if progress is not None:
        progress(f"GeoJSON: geschrieben nach {path}")
    return path


def _read_staged_geojson(session, path, river_id, acknowledgement):
    value = acknowledgement
    if (type(value) is not dict or set(value) != {"schema_version", "river_id", "output_path", "bytes"}
            or type(value["schema_version"]) is not int or value["schema_version"] != 92
            or value["river_id"] != river_id or value["output_path"] != os.fspath(path)
            or type(value["bytes"]) is not int or value["bytes"] <= 0):
        raise ValueError("invalid GeoJSON file acknowledgement")
    # The existing session payload limit also bounds file reads; an acknowledgement
    # cannot turn a large file into an unbounded Python allocation.
    if value["bytes"] > session._response_limit:
        raise ValueError("GeoJSON file byte limit exceeded")
    try:
        with path.open("rb") as stream:
            content = stream.read(value["bytes"] + 1)
    except OSError as error:
        raise ValueError("cannot read staged GeoJSON file") from error
    if len(content) != value["bytes"]:
        raise ValueError("invalid GeoJSON file byte count")
    try:
        return content, json.loads(content)
    except (ValueError, UnicodeDecodeError) as error:
        raise ValueError("invalid GeoJSON file JSON") from error


def collect(model, dataset, *, backend, rust_command, reference, output_path=None, retained_model_key=None, prepared_geojson=None):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError("unknown river GeoJSON backend")
    if prepared_geojson is not None and (retained_model_key is None or output_path is None or backend == "python"):
        raise ValueError("Prepared GeoJSON requires its retained model and native file adapter")
    if backend == "python":
        return reference()

    def event(e):
        return {k: getattr(e, k) for k in ("object_type", "osm_id", "node_id", "kind", "label")}

    def branch(b, child=False):
        return {**{k: getattr(b, k) for k in ("way_id", "way_ids", "relation_id", "kind", "label")},
                "side_paths": [] if child else [{"way_ids": r["way_ids"]} for r in b.side_paths],
                "side_tributaries": [] if child else [branch(c, True) for c in b.side_tributaries],
                "side_events": [] if child else [event(e) for e in b.side_events]}

    def obj(o, name):
        return None if o is None else {"object_type": o.object_type, "osm_id": o.osm_id,
                                      "kind": o.kind, "label": name}

    request = None
    if prepared_geojson is None:
        from .geojson_geometry_subset import geometry_request
        roots = None
        if retained_model_key is not None:
            from .worker_session import RustWorkerSession
            if not isinstance(rust_command, RustWorkerSession):
                raise ValueError("retained GeoJSON requires a caller-owned worker session")
            roots = rust_command.model_geojson_roots(retained_model_key, model.wikidata_id)
        dataset_request = geometry_request(dataset, roots, model.wikidata_id)
        if retained_model_key is None:
            request = {"schema_version": 47, **dataset_request,
                       "model": {**{k: getattr(model, k) for k in ("wikidata_id", "name", "main_path", "source_node_id", "mouth_node_id", "main_length_km")},
                                 "events": [event(e) for e in model.events],
                                 "branches": [branch(b) for b in model.branches],
                                 "passages": [obj(p, p.label) for p in model.passages],
                                 "mouth_receiver": obj(model.mouth_receiver, model.mouth_receiver.name if model.mouth_receiver else None),
                                 "source_waterbody": obj(model.source_waterbody, model.source_waterbody.name if model.source_waterbody else None),
                                 "source_branches": [{k: getattr(b, k) for k in ("way_id", "way_ids", "relation_id", "waterway_type", "name")}
                                                     for b in model.source_branches]}}
        else:
            request = dataset_request
        if output_path is not None:
            if retained_model_key is None:
                request["schema_version"] = 50
            request["output_path"] = os.fspath(output_path)
    known_coordinates = {(n.lon, n.lat) for n in dataset.nodes.values()}

    def number(n):
        return type(n) in (int, float) and math.isfinite(n)

    def pair(p):
        if type(p) is not list or len(p) != 2 or not all(number(n) for n in p) or tuple(p) not in known_coordinates:
            raise ValueError("invalid GeoJSON coordinate provenance")

    def line(points):
        if type(points) is not list or len(points) < 2:
            raise ValueError("invalid GeoJSON line")
        for p in points:
            pair(p)

    def geometry(g):
        if type(g) is not dict or type(g.get("type")) is not str:
            raise ValueError("invalid GeoJSON geometry")
        kind = g["type"]
        if kind == "GeometryCollection":
            if set(g) != {"type", "geometries"} or type(g["geometries"]) is not list or len(g["geometries"]) < 2:
                raise ValueError("invalid GeoJSON geometry collection")
            return {"type": kind, "geometries": [geometry(x) for x in g["geometries"]]}
        if set(g) != {"type", "coordinates"}:
            raise ValueError("invalid GeoJSON geometry fields")
        coordinates = g["coordinates"]
        if kind == "Point": pair(coordinates)
        elif kind == "LineString": line(coordinates)
        elif kind in {"Polygon", "MultiLineString"}:
            if type(coordinates) is not list or not coordinates:
                raise ValueError("invalid GeoJSON multipart geometry")
            for points in coordinates:
                line(points)
                if kind == "Polygon" and (len(points) < 4 or points[0] != points[-1]):
                    raise ValueError("invalid GeoJSON polygon ring")
        else:
            raise ValueError("unsupported GeoJSON geometry")
        return {"type": kind, "coordinates": coordinates}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "geojson"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1):
            raise ValueError("invalid river GeoJSON response")
        data = value["geojson"]
        if (type(data) is not dict or set(data) != {"type", "schema_version", "bbox", "features"}
                or data["type"] != "FeatureCollection" or type(data["schema_version"]) is not int
                or data["schema_version"] != 2 or type(data["bbox"]) is not list
                or len(data["bbox"]) != 4 or not all(number(n) for n in data["bbox"])
                or type(data["features"]) is not list or not data["features"]):
            raise ValueError("invalid river GeoJSON collection")
        features = []
        for index, f in enumerate(data["features"]):
            if (type(f) is not dict or set(f) != {"type", "id", "properties", "geometry"}
                    or f["type"] != "Feature" or type(f["id"]) is not str or type(f["properties"]) is not dict):
                raise ValueError("invalid river GeoJSON feature")
            props = f["properties"]
            if index == 0:
                order = ["feature_type", "name", "wikidata_id"]
                if model.wikidata_id.startswith(("R", "W")): order.append("river_id")
                order += ["osm_relation_ids", "source_node_id", "mouth_node_id", "length_km", "coordinate_order"]
                if (set(props) != set(order) or props["feature_type"] != "main_stem"
                        or f["id"] != "river-" + model.wikidata_id or props["name"] != model.name
                        or props["source_node_id"] != model.source_node_id or props["mouth_node_id"] != model.mouth_node_id
                        or props["length_km"] != model.main_length_km or props["coordinate_order"] != "source_to_mouth"
                        or props["wikidata_id"] != (model.wikidata_id if model.wikidata_id.startswith("Q") else None)
                        or "river_id" in props and props["river_id"] != model.wikidata_id):
                    raise ValueError("invalid GeoJSON main identity")
            else:
                order = ["feature_type", "diagram_object_type", "kind", "label", "osm_node_ids", "osm_way_ids", "osm_relation_ids"]
                if (set(props) != set(order) or props["feature_type"] != "diagram_object"
                        or type(props["diagram_object_type"]) is not str
                        or props["diagram_object_type"] not in {"event", "branch", "passage", "mouth_receiver", "source_waterbody", "source_branch"}
                        or props["kind"] is not None and type(props["kind"]) is not str
                        or props["label"] is not None and type(props["label"]) is not str):
                    raise ValueError("invalid diagram GeoJSON properties")
            for key in ("osm_node_ids", "osm_way_ids", "osm_relation_ids"):
                if key in props and (type(props[key]) is not list or any(type(n) is not int for n in props[key])
                                     or props[key] != (sorted(props[key]) if index == 0 else sorted(set(props[key])))):
                    raise ValueError("invalid GeoJSON object identities")
            if index == 0:
                expected_coordinates = [[dataset.nodes[n].lon, dataset.nodes[n].lat] for n in reversed(model.main_path)]
                if f["geometry"] != {"type": "LineString", "coordinates": expected_coordinates}:
                    raise ValueError("invalid GeoJSON main coordinate order")
                xs, ys = [p[0] for p in expected_coordinates], [p[1] for p in expected_coordinates]
                if not xs or data["bbox"] != [min(xs), min(ys), max(xs), max(ys)]:
                    raise ValueError("invalid GeoJSON bounds")
            features.append({"type": "Feature", "id": f["id"],
                             "properties": {k: props[k] for k in order}, "geometry": geometry(f["geometry"])})
        # Restore the established serializer's field order for byte-for-byte files.
        return {"type": "FeatureCollection", "schema_version": 2, "bbox": data["bbox"], "features": features}

    file_bytes = None
    with staged_artifact(output_path) as staged:
        if staged is not None and prepared_geojson is None:
            request["output_path"] = os.fspath(staged)
        if prepared_geojson is not None:
            from .worker_session import RustWorkerSession
            if not isinstance(rust_command, RustWorkerSession):
                raise ValueError("prepared GeoJSON requires a caller-owned worker session")
            if type(prepared_geojson) is not dict or set(prepared_geojson) != {'path','ack'}:
                raise ValueError("invalid prepared GeoJSON handoff")
            ack = prepared_geojson['ack']
            if (type(ack) is not dict or set(ack) != {'key','file','sha256'}
                    or ack['key'] != retained_model_key or type(ack['sha256']) is not str
                    or len(ack['sha256']) != 64 or any(c not in '0123456789abcdef' for c in ack['sha256'])):
                raise ValueError("invalid prepared GeoJSON acknowledgement")
            file_bytes, data = _read_staged_geojson(rust_command, Path(prepared_geojson['path']), model.wikidata_id, ack['file'])
            if hashlib.sha256(file_bytes).hexdigest() != ack['sha256']:
                raise ValueError("invalid prepared GeoJSON hash")
            actual = decode({'schema_version':1,'geojson':data})
            staged.write_bytes(file_bytes)
        elif retained_model_key is None:
            actual = _run(rust_command, "--river-geojson", request, 300, decoder=decode)
        else:
            from .worker_session import RustWorkerSession
            if not isinstance(rust_command, RustWorkerSession):
                raise ValueError("retained GeoJSON requires a caller-owned worker session")
            if staged is None:
                actual = decode(rust_command.model_geojson(retained_model_key, model.wikidata_id, request))
            else:
                acknowledgement = rust_command.model_geojson_file(retained_model_key, model.wikidata_id, request)
                file_bytes, data = _read_staged_geojson(rust_command, staged, model.wikidata_id, acknowledgement)
                actual = decode({"schema_version": 1, "geojson": data})
        if backend == "compare":
            expected = reference()
            if actual != expected:
                raise ValueError("Rust/Python river GeoJSON mismatch")
            if output_path is not None and (file_bytes if file_bytes is not None else staged.read_bytes()) != json.dumps(expected, ensure_ascii=False, separators=(",", ":")).encode("utf-8"):
                raise ValueError("Rust/Python GeoJSON file mismatch")
            return expected
        return actual
