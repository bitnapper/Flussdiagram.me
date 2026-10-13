"""Explicit terminal-context assignment after the existing parent proof."""
from dataclasses import fields
from .graph_rust import _run
from .model import MouthReceiver


def assign_context(dataset, path, context, parent_way_ids, mode, *, backend, rust_command, reference):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown terminal context backend: {backend}")
    if mode not in {"mouth", "source"}:
        raise ValueError("invalid terminal context mode")
    if backend == "python":
        return reference()
    parent = dataset.relations[context["relation_id"]]
    request = {"schema_version": 24, "mode": mode, "path": path,
               "route": context["route"] if mode == "source" else [],
               "parent": {"id": parent.osm_id, "tags": parent.tags},
               "parent_way_ids": sorted(parent_way_ids),
               "ways": [{"id": w.osm_id, "nodes": w.node_ids} for wid in sorted(parent_way_ids)
                        if (w := dataset.ways.get(wid)) is not None],
               "nodes": [{"id": n.osm_id, "lon": n.lon, "lat": n.lat} for n in dataset.nodes.values()]}
    receiver_fields = {f.name for f in fields(MouthReceiver)}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "receiver", "receiving_way_id"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1):
            raise ValueError("invalid terminal context response schema")
        c = value["receiver"]
        if (type(c) is not dict or set(c) != receiver_fields or c["object_type"] != "relation"
                or type(c["osm_id"]) is not int or c["osm_id"] != parent.osm_id
                or c["bank"] not in {None, "left", "right"}
                or c["flow_direction"] not in {None, "left", "right"}
                or c["connection_kind"] is not None or c["river_id"] is not None
                or any(c[k] != parent.tags.get(tag) for k, tag in
                       [("name", "name"), ("kind", "waterway"), ("wikidata_id", "wikidata")])):
            raise ValueError("invalid terminal context receiver or provenance")
        selected = next((wid for wid in sorted(parent_way_ids) if wid in dataset.ways
                         and path[0] in dataset.ways[wid].node_ids
                         and dataset.ways[wid].node_ids.index(path[0]) + 1 < len(dataset.ways[wid].node_ids)), None) if mode == "mouth" else None
        wid = value["receiving_way_id"]
        if ((wid is not None and type(wid) is not int) or wid != selected
                or (mode == "mouth" and c["flow_direction"] is not None)
                or (mode == "source" and c["bank"] is not None)):
            raise ValueError("invalid terminal receiving way or mode")
        return MouthReceiver(**c)

    actual = _run(rust_command, "--terminal-assignment", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        if actual != expected:
            raise ValueError("Rust/Python terminal context mismatch")
        return expected
    return actual
