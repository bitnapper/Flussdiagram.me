"""Strict proof boundary for source/mouth area selection; no geometry handoff."""
from .graph_rust import _run
from .model import MouthReceiver
from .water_features import is_flowing_water_area, water_kind, water_area_event_kind


def select_waterbody(dataset, node_id, main_way_ids, mode, *, backend, rust_command, reference):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown terminal waterbodies backend: {backend}")
    if mode not in {"source", "mouth"}:
        raise ValueError("invalid terminal waterbodies mode")
    if backend == "python":
        return reference()
    request = {"schema_version": 19, "mode": mode, "node_id": node_id,
               "main_way_ids": sorted(main_way_ids),
               "nodes": [{"id": n.osm_id, "lon": n.lon, "lat": n.lat} for n in dataset.nodes.values()],
               "ways": [{"id": w.osm_id, "nodes": w.node_ids, "tags": w.tags} for w in dataset.ways.values()],
               "relations": [{"id": r.osm_id, "tags": r.tags,
                              "members": [{"object_type": m.get("type"),
                                           "reference": int(m["ref"]) if m.get("ref") is not None else None,
                                           "role": m.get("role")} for m in r.members]}
                             for r in dataset.relations.values()]}
    fields = {"object_type", "osm_id", "name", "kind", "bank", "wikidata_id"}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "candidates"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["candidates"]) is not list):
            raise ValueError("invalid terminal waterbodies schema")
        candidates, seen = [], set()
        for c in value["candidates"]:
            if (type(c) is not dict or set(c) != fields
                    or type(c["object_type"]) is not str or c["object_type"] not in {"way", "relation"}
                    or type(c["osm_id"]) is not int
                    or any(c[k] is not None and type(c[k]) is not str for k in ("name", "kind", "wikidata_id"))
                    or c["bank"] is not None):
                raise ValueError("invalid terminal waterbody candidate")
            key = c["object_type"], c["osm_id"]
            objects = dataset.ways if c["object_type"] == "way" else dataset.relations
            if key in seen or c["osm_id"] not in objects:
                raise ValueError("duplicate or unknown terminal waterbody identity")
            seen.add(key)
            obj = objects[c["osm_id"]]
            tags = obj.tags
            eligible = ((tags.get("natural") == "water" or bool(tags.get("water"))
                         or (mode == "source" and tags.get("natural") == "wetland"))
                        and not is_flowing_water_area(tags)
                        and not water_area_event_kind(tags.get('water'))
                        and (mode == "source" or tags.get("waterway") not in {"river", "stream", "canal", "ditch", "drain"}))
            if (not eligible or (c["object_type"] == "relation" and tags.get("type") != "multipolygon")
                    or (c["object_type"] == "way" and (len(obj.node_ids) < 4 or obj.node_ids[0] != obj.node_ids[-1]
                                                       or (mode == "source" and c["osm_id"] in main_way_ids)))):
                raise ValueError("ineligible terminal waterbody candidate")
            expected_kind = ((tags.get("wetland") or "wetland")
                             if mode == "source" and tags.get("natural") == "wetland" else water_kind(tags))
            if (c["name"] != tags.get("name") or c["kind"] != expected_kind
                    or c["wikidata_id"] != tags.get("wikidata")):
                raise ValueError("invalid terminal waterbody tag provenance")
            candidates.append(MouthReceiver(**c))
        if mode == "source":
            order = lambda c: (not bool(c.name), not bool(c.wikidata_id), c.object_type != "relation", c.osm_id)
        else:
            order = lambda c: (c.object_type != "relation", not bool(c.name), c.osm_id)
        if candidates != sorted(candidates, key=order):
            raise ValueError("invalid terminal waterbody candidate order")
        selected = candidates[0] if candidates else None
        return (selected, candidates) if mode == "source" else selected

    actual = _run(rust_command, "--terminal-waterbodies", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        if actual != expected:
            raise ValueError("Rust/Python terminal waterbodies mismatch: selection, tags or candidate order")
        return expected
    return actual
