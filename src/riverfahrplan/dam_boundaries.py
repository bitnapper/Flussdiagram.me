"""Independent proof boundary for downstream dam alignment; Python is default."""
from copy import deepcopy
import math

from .graph_rust import _run


def snap_dams(events, passages, *, backend="python", rust_command=None):
    from .passages import snap_dams_to_passage_boundaries_python

    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown dam boundaries backend: {backend}")
    if backend == "python":
        return snap_dams_to_passage_boundaries_python(events, passages)

    request = {
        "schema_version": 16,
        "events": [{"kind": e.kind, "matched_node_ids": e.matched_node_ids} for e in events],
        "passages": [{k: getattr(p, k) for k in (
            "object_type", "osm_id", "downstream_node_id", "downstream_km", "upstream_km"
        )} for p in passages],
    }
    for event in request["events"]:
        if (type(event["kind"]) is not str or type(event["matched_node_ids"]) is not list
                or any(type(n) is not int or not -(2**63) <= n < 2**63
                       for n in event["matched_node_ids"])):
            raise ValueError("invalid dam boundary event")
    for passage in request["passages"]:
        if (type(passage["object_type"]) is not str
                or passage["object_type"] not in {"way", "relation"}
                or any(type(passage[k]) is not int or not -(2**63) <= passage[k] < 2**63
                       for k in ("osm_id", "downstream_node_id"))
                or any(type(passage[k]) not in (int, float) or not math.isfinite(passage[k])
                       for k in ("downstream_km", "upstream_km"))
                or passage["downstream_km"] > passage["upstream_km"]
                or not math.isfinite(passage["upstream_km"] - passage["downstream_km"])):
            raise ValueError("invalid dam boundary passage")

    boundary_nodes = {p.downstream_node_id for p in passages}
    eligible = [i for i, e in enumerate(events)
                if e.kind == "dam" and boundary_nodes.intersection(e.matched_node_ids)]

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "updates"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["updates"]) is not list):
            raise ValueError("invalid dam boundaries schema")
        updates = []
        for item in value["updates"]:
            if (type(item) is not dict or set(item) != {"event_index", "passage_index"}
                    or any(type(item[k]) is not int for k in item)
                    or not 0 <= item["event_index"] < len(events)
                    or not 0 <= item["passage_index"] < len(passages)):
                raise ValueError("invalid dam boundary update")
            event, passage = events[item["event_index"]], passages[item["passage_index"]]
            if event.kind != "dam" or passage.downstream_node_id not in event.matched_node_ids:
                raise ValueError("invalid dam boundary provenance")
            updates.append((item["event_index"], item["passage_index"]))
        if [i for i, _ in updates] != eligible:
            raise ValueError("missing, duplicate or unordered dam boundary updates")
        return updates

    updates = _run(rust_command, "--dam-boundaries", request, 300, decoder=decode)

    def apply(target):
        for event_index, passage_index in updates:
            event, passage = target[event_index], passages[passage_index]
            event.km = passage.downstream_km
            event.match_method = "passage_downstream_boundary"
            event.boundary_object_type = passage.object_type
            event.boundary_osm_id = passage.osm_id

    if backend == "compare":
        actual, expected = deepcopy(events), deepcopy(events)
        apply(actual)
        snap_dams_to_passage_boundaries_python(expected, passages)
        if actual != expected:
            raise ValueError("Rust/Python dam boundaries mismatch: position or provenance")
    apply(events)
