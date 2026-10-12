"""Native node-based passage detection with an explicit Python polygon stage."""
import math

from .graph_rust import _run
from .model import RiverPassage


def find_passages(dataset, path, distances, source_waterbody, *, candidates=None,
                  backend="python", polygons_backend="python", rust_command=None):
    from . import passages
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown passage nodes backend: {backend}")
    if polygons_backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown polygon passages backend: {polygons_backend}")
    if backend == "python":
        return passages.find_passages_python(dataset, path, distances, source_waterbody,
                                              candidates=candidates, polygons_backend=polygons_backend,
                                              rust_command=rust_command)
    if candidates is None:
        relations, ways, members = list(dataset.relations.values()), list(dataset.ways.values()), ()
    else:
        relations, ways, members = candidates
        relations, ways, members = list(relations), list(ways), tuple(members)
        candidates = relations, ways, members
    request = {
        "schema_version": 17,
        "nodes": [{"id": n.osm_id, "lon": n.lon, "lat": n.lat} for n in dataset.nodes.values()],
        "ways": [{"id": w.osm_id, "nodes": w.node_ids, "tags": w.tags} for w in dataset.ways.values()],
        "relations": [{"id": r.osm_id, "tags": r.tags,
                       "outer_way_ids": [int(m["ref"]) for m in r.members
                                         if m.get("type") == "way" and m.get("ref") is not None
                                         and m.get("role") != "inner"],
                       "inner_way_ids": [int(m["ref"]) for m in r.members
                                         if m.get("type") == "way" and m.get("ref") is not None
                                         and m.get("role") == "inner"]}
                      for r in dataset.relations.values()],
        "path": [{"id": n, "distance_m": distances[n]} for n in path],
        "relation_ids": [r.osm_id for r in relations], "way_ids": [w.osm_id for w in ways],
        "member_way_ids": sorted(members),
    }
    # Metadata checks validate completeness without performing point containment.
    objects, eligible, area_flags = {}, [], {}
    member_ids = set(members)
    for r in relations:
        if r.tags.get("type") != "multipolygon" or not passages._is_water_area(r.tags):
            continue
        identity = "relation", r.osm_id
        objects[identity] = r
        eligible.append(identity)
        area_flags[identity] = True
        member_ids.update(int(m["ref"]) for m in r.members
                          if m.get("type") == "way" and m.get("ref") is not None)
    for w in ways:
        area = (w.osm_id not in member_ids and len(w.node_ids) >= 4
                and w.node_ids[0] == w.node_ids[-1] and passages._is_water_area(w.tags))
        if not area and w.tags.get("waterway") != "rapids":
            continue
        identity = "way", w.osm_id
        objects[identity] = w
        eligible.append(identity)
        area_flags[identity] = area and all(n in dataset.nodes for n in w.node_ids)
    main_index = {n: i for i, n in enumerate(path)}
    passage_fields = {"object_type", "osm_id", "kind", "label", "downstream_node_id",
                      "upstream_node_id", "downstream_km", "upstream_km", "match_method",
                      "matched_node_ids"}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "plans"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["plans"]) is not list):
            raise ValueError("invalid passage nodes schema")
        result, identities = [], []
        for plan in value["plans"]:
            if (type(plan) is not dict or set(plan) != {"object_type", "osm_id", "passage", "needs_polygon"}
                    or type(plan["object_type"]) is not str or type(plan["osm_id"]) is not int
                    or type(plan["needs_polygon"]) is not bool):
                raise ValueError("invalid passage plan")
            identity = plan["object_type"], plan["osm_id"]
            if identity not in objects:
                raise ValueError("unknown passage plan identity")
            obj = objects[identity]
            p = plan["passage"]
            if p is not None:
                if (type(p) is not dict or set(p) != passage_fields
                        or type(p["object_type"]) is not str or type(p["osm_id"]) is not int
                        or (p["object_type"], p["osm_id"]) != identity
                        or type(p["kind"]) is not str or p["label"] != obj.tags.get("name")
                        or (p["label"] is not None and type(p["label"]) is not str)
                        or type(p["match_method"]) is not str
                        or p["match_method"] not in {"shared_main_nodes", "contained_main_nodes"}
                        or type(p["matched_node_ids"]) is not list
                        or any(type(n) is not int or n not in main_index for n in p["matched_node_ids"])
                        or len(p["matched_node_ids"]) < 2
                        or len(set(p["matched_node_ids"])) != len(p["matched_node_ids"])
                        or any(type(p[k]) not in (int, float) or not math.isfinite(p[k])
                               for k in ("downstream_km", "upstream_km"))
                        or any(type(p[k]) is not int for k in ("downstream_node_id", "upstream_node_id"))):
                    raise ValueError("invalid node-based passage")
                matched = p["matched_node_ids"]
                expected_order = sorted(matched, key=lambda n: (distances[n], main_index[n]))
                kind = ("rapids" if identity[0] == "way" and obj.tags.get("waterway") == "rapids"
                        else obj.tags.get("water") or "water")
                if (matched != expected_order or p["kind"] != kind
                        or p["downstream_node_id"] != matched[0] or p["upstream_node_id"] != matched[-1]
                        or p["downstream_km"] != distances[matched[0]] / 1000
                        or p["upstream_km"] != distances[matched[-1]] / 1000
                        or p["upstream_km"] <= p["downstream_km"] or plan["needs_polygon"]):
                    raise ValueError("invalid passage range, kind or hit order")
                if p["match_method"] == "shared_main_nodes":
                    if identity[0] == "way": boundary = set(obj.node_ids)
                    else:
                        boundary = {n for m in obj.members if m.get("type") == "way"
                                    and m.get("ref") is not None and int(m["ref"]) in dataset.ways
                                    for n in dataset.ways[int(m["ref"])].node_ids}
                    if any(n not in boundary for n in matched):
                        raise ValueError("invalid shared passage nodes")
                p = RiverPassage(**p)
            elif plan["needs_polygon"] != area_flags[identity]:
                raise ValueError("invalid polygon stage selection")
            result.append((identity, p, plan["needs_polygon"]))
            identities.append(identity)
        if identities != eligible:
            raise ValueError("missing, duplicate or unordered passage plans")
        return result

    plans = _run(rust_command, "--passage-nodes", request, 300, decoder=decode)
    source_identity = ((source_waterbody.object_type, source_waterbody.osm_id)
                       if source_waterbody is not None else None)
    spatial_index = passages._MainPathSpatialIndex(dataset, path)
    result = []
    for identity, p, needs_polygon in plans:
        if needs_polygon:
            obj = objects[identity]
            from .passage_polygons import polygon_passage
            p = polygon_passage(dataset, path, distances, identity[0], obj, spatial_index,
                                backend=polygons_backend, rust_command=rust_command)
        if p is not None and identity != source_identity:
            result.append(p)
    result.sort(key=lambda p: (p.downstream_km, -p.upstream_km, p.object_type, p.osm_id))
    if backend == "compare":
        expected = passages.find_passages_python(dataset, path, distances, source_waterbody,
                                                  candidates=candidates, polygons_backend=polygons_backend,
                                                  rust_command=rust_command)
        if result != expected:
            raise ValueError("Rust/Python passage nodes mismatch: range, order or provenance")
        return expected
    return result
