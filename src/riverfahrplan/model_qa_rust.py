"""Native model-dependent QA with exact public finding payloads."""
import math

from .graph_rust import _run
from .structural_qa_rust import reference_id


def collect(dataset, result, model, *, backend, rust_command, reference, retained_model_key=None, prepared_qa=None):
    from .qa_finding import QaFinding
    if backend not in {"python", "rust", "compare"}:
        raise ValueError("unknown model QA backend")
    if backend == "python":
        return reference()

    if prepared_qa is not None and retained_model_key is None:
        raise ValueError("Prepared QA requires its retained model")

    def branch(b, name):
        return {"name": name, "waterway_type": b.waterway_type,
                "relation_id": b.relation_id, "way_id": b.way_id, "way_ids": b.way_ids}

    def obj(o, name):
        return None if o is None else {"name": name, "object_type": o.object_type, "osm_id": o.osm_id}

    def passage(p):
        record = obj(p, p.label)
        for key in ("kind", "downstream_node_id", "upstream_node_id", "downstream_km", "upstream_km"):
            record[key] = getattr(p, key, None)
        return record

    dataset_request = None if prepared_qa is not None else {"node_ids": list(dataset.nodes),
               "spring_node_ids": [key for key, node in dataset.nodes.items()
                                   if node.tags.get("natural") == "spring"],
               "ways": [{"key": key, "nodes": way.node_ids, "tags": way.tags}
                        for key, way in dataset.ways.items()],
               "relations": [{"key": key, "id": rel.osm_id, "tags": rel.tags,
                              "members": [{"kind": m.get("type"), "reference": reference_id(m.get("ref")),
                                           "role": m.get("role")}
                                          for m in rel.members]} for key, rel in dataset.relations.items()]}
    if dataset_request is not None and any(
        getattr(p, "kind", None) in {"lake", "pond", "reservoir", "basin", "water"}
        for p in model.passages
    ):
        from .passage_polygons import geos_runtime
        dataset_request["geos_runtime"] = geos_runtime()
        dataset_request["node_coordinates"] = {
            node_id: [node.lon, node.lat] for node_id, node in dataset.nodes.items()
            if math.isfinite(node.lon) and math.isfinite(node.lat)
        }
    if retained_model_key is None:
        request = {"schema_version": 46, **dataset_request,
                   "main_way_ids": list(result.main_way_ids), "main_edges": list(result.main_edge_keys),
                   "model": {"wikidata_id": model.wikidata_id, "main_path": model.main_path,
                             "mouth_node_id": getattr(model, "mouth_node_id", None),
                             "branches": [branch(b, b.label) for b in model.branches],
                             "source_branches": [branch(b, b.name) for b in model.source_branches],
                             "passages": [passage(p) for p in model.passages],
                             "source_waterbody": obj(model.source_waterbody, model.source_waterbody.name if model.source_waterbody else None),
                             "mouth_receiver": obj(model.mouth_receiver, model.mouth_receiver.name if model.mouth_receiver else None),
                             "metadata": {key: model.metadata[key] for key in
                                          ("unresolved_side_stream_components", "terminal_connection_diagnostics", "incomplete_side_stream_paths")
                                          if key in model.metadata}}}
    fields = {"code", "message", "severity", "wikidata_id", "object_type", "osm_id", "details"}
    codes = {"missing_mouth_receiver", "multiple_main_relations", "missing_main_relation_members", "duplicate_main_relation_members",
             "unsupported_main_waterway_type", "missing_main_way_nodes", "disconnected_main_relation",
             "missing_mouth_relation_member", "missing_spring_relation_members",
             "side_network_reversed_canal_way", "side_network_cycle", "side_network_too_large", "side_network_path_limit",
             "uncertain_terminal_parent_connection", "incomplete_side_stream_path", "reversed_main_way",
             "mixed_main_way_direction", "standing_water_passage_flowline", "standing_water_passage_leaves_water", "named_waterway_without_wikidata"}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "findings"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["findings"]) is not list):
            raise ValueError("invalid model QA response")
        findings = []
        original_details = {
            'incomplete_side_stream_path': list(model.metadata.get('incomplete_side_stream_paths', [])),
            'uncertain_terminal_parent_connection': [
                {**d, 'relation_ids': d.get('relation_ids') or [d.get('relation_id')]}
                for d in model.metadata.get('terminal_connection_diagnostics', [])],
        }
        for f in value["findings"]:
            if (type(f) is not dict or set(f) != fields
                    or type(f["code"]) is not str or f["code"] not in codes
                    or type(f["message"]) is not str or not f["message"]
                    or type(f["severity"]) is not str or f["severity"] not in {"warning", "error"}
                    or f["wikidata_id"] != model.wikidata_id
                    or f["object_type"] is not None and type(f["object_type"]) is not str
                    or f["object_type"] not in {None, "way", "relation", "node"}
                    or (f["object_type"] == "node") != (f["code"] == "missing_mouth_receiver")
                    or f["osm_id"] is not None and type(f["osm_id"]) is not int
                    or f["details"] is not None and type(f["details"]) is not dict):
                raise ValueError("invalid model QA finding")
            if f['code'] in original_details:
                originals = original_details[f['code']]
                position = next((i for i, d in enumerate(originals) if d == f['details']), None)
                if position is None:
                    raise ValueError('invalid diagnostic provenance')
                f['details'] = originals.pop(position)
            elif f['code'].startswith('side_network_'):
                order = ('node_ids', 'way_ids', 'node_count', 'limit', 'canal_id', 'parent_relation_id')
                f['details'] = {key: f['details'][key] for key in order if key in f['details']}
            findings.append(QaFinding(**f))
        return findings

    if prepared_qa is not None:
        if retained_model_key is None:
            raise ValueError("Prepared QA requires its retained model")
        actual = decode(prepared_qa)
    elif retained_model_key is None:
        actual = _run(rust_command, "--model-qa", request, 300, decoder=decode)
    else:
        from .worker_session import RustWorkerSession
        if not isinstance(rust_command, RustWorkerSession):
            raise ValueError("retained model QA requires a caller-owned worker session")
        actual = decode(rust_command.model_qa(retained_model_key, model.wikidata_id, dataset_request))
    if backend == "compare":
        expected = reference()
        if actual != expected:
            raise ValueError("Rust/Python model QA mismatch")
        return expected
    return actual
