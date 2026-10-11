"""Proof adapter for native Way and water-control relation event projection."""
import math

from .graph import GEOD
from .graph_rust import _run
from .model import RiverEvent
from .structure_relations import WAY_EVENT_RULES, STRUCTURE_EVENT_RULES


def project_events(dataset, path, distances, node_events, passages, *, backend="python",
                   rust_command=None, relations_only=False):
    from .passages import project_way_events_python, project_structure_relation_events_python
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown structure events backend: {backend}")

    def reference():
        if relations_only:
            return project_structure_relation_events_python(dataset, path, distances, node_events)
        return project_way_events_python(dataset, path, distances, node_events, passages)

    if backend == "python":
        return reference()
    request = {"schema_version": 15, "relations_only": relations_only,
               "nodes": [{"id": n.osm_id, "lon": n.lon, "lat": n.lat} for n in dataset.nodes.values()],
               "ways": [{"id": w.osm_id, "nodes": w.node_ids, "tags": w.tags} for w in dataset.ways.values()],
               "relations": [{"id": r.osm_id, "tags": r.tags,
                              "way_ids": [int(m["ref"]) for m in r.members if m.get("type") == "way" and m.get("ref") is not None],
                              "node_ids": [int(m["ref"]) for m in r.members if m.get("type") == "node" and m.get("ref") is not None]}
                             for r in dataset.relations.values()],
               "path": [{"id": n, "distance_m": distances[n]} for n in path],
               "segments": [{"nodes": [a, b], "start_distance_m": distances[a],
                             "length_m": abs(GEOD.inv(dataset.nodes[a].lon, dataset.nodes[a].lat,
                                                       dataset.nodes[b].lon, dataset.nodes[b].lat)[2])}
                            for a, b in zip(path, path[1:]) if a in dataset.nodes and b in dataset.nodes],
               "node_events": [{"id": n, "kind": e.kind} for n, e in node_events.items()],
               "passages": [{k: getattr(p, k) for k in ("object_type", "osm_id", "downstream_node_id",
                                                       "upstream_node_id", "downstream_km", "upstream_km")}
                            for p in passages],
               "way_rules": WAY_EVENT_RULES, "relation_rules": STRUCTURE_EVENT_RULES}
    objects = {("way", w.osm_id): (w, (0, i), WAY_EVENT_RULES) for i, w in enumerate(dataset.ways.values())}
    objects.update({("relation", r.osm_id): (r, (1, i), STRUCTURE_EVENT_RULES) for i, r in enumerate(dataset.relations.values())})
    boundaries = {}
    for p in passages:
        boundaries.setdefault((p.object_type, p.osm_id), []).append(p)
    main_index = {n: i for i, n in enumerate(path)}
    fields = {"osm_id", "object_type", "km", "kind", "label", "match_method", "matched_node_ids",
              "matched_km_range", "boundary_object_type", "boundary_osm_id"}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "events"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["events"]) is not list):
            raise ValueError("invalid structure events schema")
        events, seen, previous = [], set(), (-1, -1)
        for item in value["events"]:
            if (type(item) is not dict or set(item) != fields or type(item["osm_id"]) is not int
                    or type(item["object_type"]) is not str or item["object_type"] not in {"way", "relation"}
                    or type(item["kind"]) is not str or item["kind"] not in {"dam", "weir"}
                    or type(item["label"]) is not str
                    or type(item["km"]) not in (int, float) or not math.isfinite(item["km"])
                    or type(item["matched_node_ids"]) is not list
                    or any(type(n) is not int for n in item["matched_node_ids"])
                    or len(set(item["matched_node_ids"])) != len(item["matched_node_ids"])
                    or type(item["matched_km_range"]) is not list or len(item["matched_km_range"]) != 2
                    or any(type(k) not in (int, float) or not math.isfinite(k) for k in item["matched_km_range"])
                    or type(item["match_method"]) is not str
                    or item["match_method"] not in {"shared_main_nodes", "geometric_intersection", "waterbody_boundary"}):
                raise ValueError("invalid structure event")
            identity = item["object_type"], item["osm_id"]
            if identity not in objects or identity in seen:
                raise ValueError("unknown or duplicate structure event")
            obj, order, rules = objects[identity]
            kind = next((kind for key, tag, kind in rules if obj.tags.get(key) == tag), None)
            if (order <= previous or (relations_only and identity[0] != "relation")
                    or item["kind"] != kind or item["label"] != obj.tags.get("name", "")):
                raise ValueError("invalid structure classification, label or order")
            lower, upper = item["matched_km_range"]
            if lower > upper:
                raise ValueError("invalid structure range")
            matched = item["matched_node_ids"]
            boundary = item["boundary_object_type"], item["boundary_osm_id"]
            if item["match_method"] == "waterbody_boundary":
                if (identity[0] != "way" or kind != "dam" or type(boundary[0]) is not str
                        or type(boundary[1]) is not int or boundary not in boundaries
                        or not matched or matched != sorted(matched)
                        or lower != upper or lower != item["km"]
                        or lower not in {km for p in boundaries[boundary] for km in (p.downstream_km, p.upstream_km)}):
                    raise ValueError("invalid waterbody boundary provenance")
                if boundary[0] == "way":
                    ids = {boundary[1]}
                else:
                    rel = dataset.relations.get(boundary[1])
                    ids = {int(m['ref']) for m in rel.members if m.get('type') == 'way' and m.get('ref') is not None} if rel else set()
                boundary_nodes = {n for wid in ids if wid in dataset.ways for n in dataset.ways[wid].node_ids}
                if any(n not in obj.node_ids or n not in boundary_nodes or n not in dataset.nodes for n in matched):
                    raise ValueError("invalid boundary nodes")
            else:
                if boundary != (None, None) or item["km"] != (lower + upper) / 2:
                    raise ValueError("invalid structure midpoint or boundary fields")
                ids = obj.node_ids if identity[0] == "way" else [
                    n for m in obj.members if m.get("type") == "way" and m.get("ref") is not None
                    and int(m['ref']) in dataset.ways for n in dataset.ways[int(m['ref'])].node_ids] + [
                    int(m['ref']) for m in obj.members if m.get('type') == 'node' and m.get('ref') is not None]
                expected_hits = sorted(set(ids).intersection(main_index), key=main_index.get)
                if (matched != expected_hits or item["match_method"] != (
                        "shared_main_nodes" if matched else "geometric_intersection")
                        or (identity[0] == "way" and not matched)
                        or any(n in node_events and node_events[n].kind == kind for n in matched)):
                    raise ValueError("invalid matched main nodes or duplicate node event")
                values = [distances[n] / 1000 for n in matched]
                if values and (min(values) < lower or max(values) > upper):
                    raise ValueError("invalid matched node range")
                if identity[0] == "way" and [lower, upper] != [min(values), max(values)]:
                    raise ValueError("invalid way range")
            events.append(RiverEvent(None, float(item["km"]), kind, item["label"], object_type=identity[0],
                                     osm_id=identity[1], match_method=item["match_method"],
                                     matched_node_ids=matched, matched_km_range=item["matched_km_range"],
                                     boundary_object_type=boundary[0], boundary_osm_id=boundary[1]))
            seen.add(identity)
            previous = order
        represented = {int(m['ref']) for e in events if e.object_type == 'relation'
                       for m in dataset.relations[e.osm_id].members if m.get('type') == 'way' and m.get('ref') is not None}
        if any(e.object_type == 'way' and e.osm_id in represented for e in events):
            raise ValueError("duplicate relation member event")
        return events

    actual = _run(rust_command, "--structure-events", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        if actual != expected:
            raise ValueError("Rust/Python structure events mismatch: position, order or provenance")
        return expected
    return actual
