"""Complete model QA parity: topology, diagnostics and named candidates."""
from types import SimpleNamespace as NS
import json
import subprocess
import pytest
from riverfahrplan import qa
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.model import RiverPassage
from riverfahrplan.osm import OsmNode, OsmWay, OsmRelation
from test_structural_qa_rust import data
from test_passage_nodes_rust import fixtures

worker = fixtures.worker
reference = fixtures.reference


def prepared(case):
    dataset = data("base")
    result = NS(main_way_ids={10}, main_edge_keys={(1, 2), (2, 3)})
    model = NS(wikidata_id="Q1", main_path=[3, 2, 1], branches=[], source_branches=[],
               passages=[], source_waterbody=None, mouth_receiver=None, metadata={})
    def branch(name="Named 🦦", relation=None, ways=None, kind="stream"):
        return NS(label=name, name=name, relation_id=relation, way_id=11,
                  way_ids=ways or [], waterway_type=kind)
    if case == "multiple": dataset.relations[19] = OsmRelation(19, dict(dataset.relations[20].tags), [])
    if case == "missing": dataset.relations[20].members += [{"type": "way", "ref": 99}]
    if case == "duplicate": dataset.relations[20].members *= 2
    if case == "unsupported": dataset.ways[10].tags = {"waterway": "dam"}
    if case == "untyped": dataset.ways[10].tags = {}
    if case == "empty_type": dataset.ways[10].tags = {"waterway": ""}
    if case == "pressurised": dataset.ways[10].tags["waterway"] = "pressurised"
    if case == "missing_node": dataset.ways[10].node_ids = [1, 98, 99, 99]
    if case == "disconnected": result.main_edge_keys.add((98, 99))
    if case == "no_edges": result.main_edge_keys.clear()
    if case == "self_edge": result.main_edge_keys.add((98, 98))
    if case == "reversed": dataset.ways[10].node_ids = [3, 2, 1]
    if case == "mixed": dataset.ways[10].node_ids = [1, 2, 3, 2]
    if case == "repeated_path": model.main_path = [3, 2, 1, 2]
    if case == "missing_way": result.main_way_ids.add(999)
    if case.startswith("named"):
        model.branches = [branch()]
        if case == "named_duplicate": model.branches *= 2
        if case == "named_multi":
            dataset.ways[12] = OsmWay(12, [2, 1], {})
            model.branches[0].way_ids = [12, 11, 12, 999]
        if case == "named_qt": dataset.ways[11].tags["wikidata"] = "Q2"
        if case == "named_empty_qt": dataset.ways[11].tags["wikidata"] = ""
        if case == "named_fish": model.branches[0].waterway_type = "fish_pass"
        if case == "named_empty": model.branches[0].label = ""
        if case == "named_missing": model.branches[0].way_id = 999
        if case in {"named_relation", "named_partial", "named_relation_qt", "named_relation_way_qt"}:
            dataset.relations[21] = OsmRelation(21, {}, [{"type": "way", "ref": 11}])
            model.branches[0].relation_id = 21
            if case == "named_partial": dataset.relations[21].members.append({"type": "way", "ref": 999})
            if case == "named_relation_qt": dataset.relations[21].tags["wikidata"] = "Q2"
            if case == "named_relation_way_qt": dataset.ways[11].tags["wikidata"] = "Q2"
    if case == "sources": model.source_branches = [branch(), branch(kind="fish_pass")]
    if case == "objects":
        model.passages = [NS(label="P", object_type="way", osm_id=11), NS(label="Other", object_type="node", osm_id=1)]
        model.source_waterbody = NS(name="Source", object_type="relation", osm_id=20)
        model.mouth_receiver = NS(name="Mouth", object_type="way", osm_id=11)
    if case == "diagnostics":
        model.metadata = {
            "unresolved_side_stream_components": [dict(reason=reason, way_id=11, canal_id="W11",
                outlet_node_id=1, inlet_node_id=3, node_ids=[1, 3], way_ids=[11], node_count=10,
                limit=9, parent_relation_id=20) for reason in ["cycle", "too_large", "path_limit", "reversed_canal_way", "unknown"]],
            "terminal_connection_diagnostics": [dict(reason=reason, relation_id=20, relation_ids=[], extra="opaque")
                for reason in ["overlapping_identity", "additional_contacts", "uncertain_parent_direction",
                               "incomplete_parent_continuation", "multiple_parent_rivers", "unknown"]],
            "incomplete_side_stream_paths": [{"way_id": 11, "missing_segments": [[1, 98], [98, 3]], "missing_nodes": [98]}]}
    if case == "zero_parent": model.metadata = {"terminal_connection_diagnostics": [{"reason": "unknown", "relation_id": 0}]}
    if case == "null_parent": model.metadata = {"terminal_connection_diagnostics": [{"reason": "unknown", "relation_id": None}]}
    if case == "null_reason": model.metadata = {"terminal_connection_diagnostics": [{"reason": None, "relation_id": 20}]}
    if case == "identity_fallback": model.wikidata_id = "R20"; dataset.relations[20].tags.pop("wikidata")
    if case.startswith("receiver_"):
        model.mouth_node_id = 3
        if case == "receiver_present":
            model.mouth_receiver = NS(name="Receiver", object_type="way", osm_id=11)
        if case == "receiver_unloaded":
            del dataset.nodes[3]
        if case == "receiver_not_endpoint":
            model.mouth_node_id = 2
        if case == "receiver_empty_path":
            model.main_path = []
        if case == "receiver_unset":
            model.mouth_node_id = None
    if case.startswith("mouth_"):
        model.mouth_node_id = 1
        relation = dataset.relations[20]
        if case == "mouth_present":
            relation.members.append({"type": "node", "ref": "1", "role": "mouth"})
        if case == "mouth_wrong_member":
            relation.members.extend([
                {"type": "node", "ref": 2, "role": "mouth"},
                {"type": "node", "ref": 1, "role": "spring"},
                {"type": "way", "ref": 1, "role": "mouth"},
            ])
        if case == "mouth_unloaded":
            model.mouth_node_id = 999
        if case == "mouth_ambiguous":
            dataset.relations[21] = OsmRelation(21, dict(relation.tags), list(relation.members))
        if case == "mouth_osm_only":
            model.wikidata_id = "R20"
            relation.tags.pop("wikidata")
    if case.startswith("spring_role_"):
        relation = dataset.relations[20]
        dataset.nodes[2].tags["natural"] = "spring"
        dataset.nodes[3].tags["natural"] = "spring"
        dataset.nodes[1].tags["natural"] = "hot_spring"
        dataset.nodes[4] = OsmNode(4, 10, 50, {"natural": "spring"})
        if case in {"spring_role_partial", "spring_role_present"}:
            relation.members.append({"type": "node", "ref": "3", "role": "spring"})
        if case == "spring_role_present":
            relation.members.append({"type": "node", "ref": 2, "role": "spring"})
        if case == "spring_role_wrong_member":
            relation.members.extend([
                {"type": "node", "ref": 3, "role": "mouth"},
                {"type": "way", "ref": 2, "role": "spring"},
            ])
        if case == "spring_role_ambiguous":
            dataset.relations[21] = OsmRelation(21, dict(relation.tags), list(relation.members))
        if case == "spring_role_osm_only":
            model.wikidata_id = "R20"
            relation.tags.pop("wikidata")
    if case.startswith("flowline_"):
        model.main_path = [5, 1, 2, 3, 6]
        dataset.nodes[5] = OsmNode(5, 9, 50)
        dataset.nodes[6] = OsmNode(6, 11, 50)
        dataset.nodes[7] = OsmNode(7, 10, 51)
        dataset.ways[30] = OsmWay(30, [1, 3, 7, 1], {"natural": "water", "water": "lake"})
        dataset.ways[10].tags["waterway"] = "flowline"
        model.passages = [RiverPassage("way", 30, "lake", None, 1, 3, 1., 3.)]
        if case == "flowline_wrong_type":
            dataset.ways[10].tags["waterway"] = "stream"
        if case == "flowline_unsplit":
            dataset.ways[10].node_ids = [5, 1, 2, 3]
        if case == "flowline_missing_shore":
            dataset.ways[30].node_ids = [1, 6, 7, 1]
        if case in {"flowline_multipolygon", "flowline_incomplete"}:
            members = [{"type": "way", "ref": 30, "role": "outer"}]
            if case == "flowline_incomplete":
                members.append({"type": "way", "ref": 99, "role": "outer"})
            dataset.relations[31] = OsmRelation(31, {"type": "multipolygon"}, members)
            model.passages[0].object_type = "relation"
            model.passages[0].osm_id = 31
        if case == "flowline_terminal":
            model.mouth_receiver = NS(object_type="way", osm_id=30, name=None)
    if case.startswith("water_geometry_"):
        model.main_path = [1, 2, 3]
        for node_id, lon, lat in [
            (1, 0, 2), (2, 2, 2), (3, 4, 2), (4, 4, 4), (5, 0, 4),
            (6, 0, 0), (7, 4, 0), (8, 1, 1), (9, 1, 3), (10, 3, 3), (12, 3, 1),
        ]:
            dataset.nodes[node_id] = OsmNode(node_id, lon, lat)
        dataset.ways[30] = OsmWay(30, [1, 6, 7, 3, 4, 5, 1], {"natural": "water", "water": "lake"})
        dataset.ways[10].tags["waterway"] = "flowline"
        model.passages = [RiverPassage("way", 30, "lake", None, 1, 3, 0., 4.)]
        if case == "water_geometry_outside":
            dataset.nodes[2].lat = 5
        if case == "water_geometry_boundary_touch":
            dataset.nodes[2].lat = 4
        if case == "water_geometry_invalid":
            dataset.ways[30].node_ids = [1, 7, 4, 3, 6, 5, 1]
        if case in {"water_geometry_island", "water_geometry_open_inner"}:
            dataset.ways[31] = OsmWay(31, [8, 9, 10, 12, 8], {})
            if case == "water_geometry_open_inner":
                dataset.ways[31].node_ids.pop()
            dataset.relations[32] = OsmRelation(32, {"type": "multipolygon"}, [
                {"type": "way", "ref": 30, "role": "outer"},
                {"type": "way", "ref": 31, "role": "inner"},
            ])
            model.passages[0].object_type = "relation"
            model.passages[0].osm_id = 32
    return dataset, result, model


WATER_GEOMETRY_CASES = ["water_geometry_inside", "water_geometry_outside",
                        "water_geometry_boundary_touch", "water_geometry_island",
                        "water_geometry_open_inner", "water_geometry_invalid"]

FLOWLINE_CASES = ["flowline_valid", "flowline_wrong_type", "flowline_unsplit",
                  "flowline_missing_shore", "flowline_multipolygon",
                  "flowline_incomplete", "flowline_terminal"]

SPRING_CASES = ["spring_role_missing", "spring_role_partial", "spring_role_present",
                "spring_role_wrong_member", "spring_role_ambiguous", "spring_role_osm_only"]

MOUTH_CASES = ["mouth_missing", "mouth_present", "mouth_wrong_member",
               "mouth_unloaded", "mouth_ambiguous", "mouth_osm_only"]

RECEIVER_CASES = ["receiver_missing", "receiver_present", "receiver_unloaded",
                  "receiver_not_endpoint", "receiver_empty_path", "receiver_unset"]

CASES = [*RECEIVER_CASES, "base", "multiple", "missing", "duplicate", "unsupported", "untyped", "empty_type",
         "pressurised", "missing_node", "disconnected", "no_edges", "self_edge", "reversed", "mixed",
         "repeated_path", "missing_way", "named", "named_duplicate", "named_multi", "named_qt",
         "named_empty_qt", "named_fish", "named_empty", "named_missing", "named_relation",
         "named_partial", "named_relation_qt", "named_relation_way_qt", "sources", "objects",
         "diagnostics", "zero_parent", "null_parent", "null_reason", "identity_fallback", *MOUTH_CASES, *SPRING_CASES, *FLOWLINE_CASES, *WATER_GEOMETRY_CASES]


@pytest.mark.parametrize("case", RECEIVER_CASES)
def test_mouth_receiver_finding(case):
    dataset, result, model = prepared(case)
    findings = [f for f in qa.collect_osm_qa_findings(dataset, result, model)
                if f.code == "missing_mouth_receiver"]
    if case == "receiver_missing":
        assert len(findings) == 1
        assert findings[0].as_dict() == {
            "code": "missing_mouth_receiver", "severity": "error", "wikidata_id": "Q1",
            "object_type": "node", "osm_id": 3,
            "message": "Am Endknoten 3 wurde im OSM-Extrakt kein Anschluss an ein "
                       "Fließgewässer, ein stehendes Gewässer oder das Meer erkannt.",
        }
    else:
        assert not findings


@pytest.mark.parametrize("case", MOUTH_CASES)
def test_mouth_role_finding(case):
    dataset, result, model = prepared(case)
    findings = [f for f in qa.collect_osm_qa_findings(dataset, result, model)
                if f.code == "missing_mouth_relation_member"]
    if case in {"mouth_missing", "mouth_wrong_member", "mouth_osm_only"}:
        assert len(findings) == 1
        finding = findings[0]
        assert (finding.severity, finding.object_type, finding.osm_id) == ("warning", "relation", 20)
        assert finding.details == {"mouth_node_id": 1}
    else:
        assert not findings


@pytest.mark.parametrize("case", SPRING_CASES)
def test_waterway_spring_members(case):
    dataset, result, model = prepared(case)
    findings = [finding for finding in qa.collect_osm_qa_findings(dataset, result, model)
                if finding.code == "missing_spring_relation_members"]
    if case in {"spring_role_present", "spring_role_ambiguous"}:
        assert not findings
    else:
        finding, = findings
        assert (finding.severity, finding.object_type, finding.osm_id) == ("warning", "relation", 20)
        expected = [2] if case == "spring_role_partial" else [2, 3]
        assert finding.details == {"spring_node_ids": expected}


@pytest.mark.parametrize("case", FLOWLINE_CASES)
def test_standing_water_passage_flowline(case):
    dataset, result, model = prepared(case)
    findings = [f for f in qa.collect_osm_qa_findings(dataset, result, model)
                if f.code == "standing_water_passage_flowline"]
    if case in {"flowline_wrong_type", "flowline_unsplit", "flowline_missing_shore"}:
        finding, = findings
        assert (finding.severity, finding.object_type, finding.osm_id) == ("warning", "way", 30)
        assert finding.details == {"endpoint_node_ids": [1, 3],
                                   "missing_boundary_node_ids": [3] if case == "flowline_missing_shore" else []}
    else:
        assert not findings


@pytest.mark.parametrize("case", WATER_GEOMETRY_CASES)
def test_water_geometry_finding(case):
    dataset, result, model = prepared(case)
    findings = [f for f in qa.collect_osm_qa_findings(dataset, result, model)
                if f.code == "standing_water_passage_leaves_water"]
    if case in {"water_geometry_outside", "water_geometry_island"}:
        finding, = findings
        assert finding.severity == "warning"
        assert finding.details == {"endpoint_node_ids": [1, 3]}
        assert (finding.object_type, finding.osm_id) == (
            ("relation", 32) if case == "water_geometry_island" else ("way", 30))
    else:
        assert not findings


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_complete_model_qa(case, backend, worker):
    dataset, result, model = prepared(case)
    expected = qa.collect_osm_qa_findings(dataset, result, model)
    actual = qa.collect_osm_qa_findings(dataset, result, model, backend=backend, rust_command=worker)
    assert actual == expected
    assert [f.as_dict() for f in actual] == [f.as_dict() for f in expected]


@pytest.mark.parametrize("name,filename,identity,old", reference.CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_frozen_model_qa(name, filename, identity, old, backend, worker):
    dataset = reference.load_case(filename, old)
    if name == "equal_paths": del dataset.ways[13]
    result = build_graph(dataset, identity)
    model = build_river_model(dataset, result, identity)
    expected = qa.collect_osm_qa_findings(dataset, result, model)
    assert qa.collect_osm_qa_findings(dataset, result, model, backend=backend, rust_command=worker) == expected


def test_native_qa_does_not_execute_python_rules(worker, monkeypatch):
    dataset, result, model = prepared("named_relation")
    expected = qa.collect_osm_qa_findings(dataset, result, model)
    def forbidden(*args, **kwargs): raise AssertionError("Python model QA executed")
    for name in ["collect_osm_qa_findings_python", "_target_waterway_relations", "_named_waterway_candidates", "_missing_wikidata_findings", "is_flowing_waterway"]:
        monkeypatch.setattr(qa, name, forbidden)
    monkeypatch.setattr(qa.nx, "Graph", forbidden)
    assert qa.collect_osm_qa_findings(dataset, result, model, backend="rust", rust_command=worker) == expected


def test_default_and_invalid_backends():
    dataset, result, model = prepared("missing")
    assert qa.collect_osm_qa_findings(dataset, result, model, rust_command="missing")
    with pytest.raises(ValueError, match="backend"):
        qa.collect_osm_qa_findings(dataset, result, model, backend="invalid")


@pytest.mark.parametrize("corruption", ["schema", "code", "message", "severity", "river", "identity", "node_type", "receiver_type", "details", "extra"])
def test_invalid_worker_responses(corruption, monkeypatch):
    from riverfahrplan import model_qa_rust
    dataset, result, model = prepared("missing")
    finding = {"code": "missing_main_way_nodes", "message": "Evidence", "severity": "error",
               "wikidata_id": "Q1", "object_type": "way", "osm_id": 10, "details": {"node_ids": [99]}}
    response = {"schema_version": 1, "findings": [finding]}
    if corruption == "schema": response["schema_version"] = True
    if corruption == "code": finding["code"] = "invented"
    if corruption == "message": finding["message"] = None
    if corruption == "severity": finding["severity"] = "fatal"
    if corruption == "river": finding["wikidata_id"] = "unknown"
    if corruption == "identity": finding["osm_id"] = True
    if corruption == "node_type": finding["object_type"] = "node"
    if corruption == "receiver_type": finding["code"] = "missing_mouth_receiver"
    if corruption == "details": finding["details"] = []
    if corruption == "extra": finding["extra"] = 1
    def fake(command, flag, payload, timeout, *, decoder): return decoder(response)
    monkeypatch.setattr(model_qa_rust, "_run", fake)
    with pytest.raises(ValueError):
        qa.collect_osm_qa_findings(dataset, result, model, backend="rust", rust_command="unused")


def test_pipeline_native_qa_and_metadata(worker, tmp_path):
    from riverfahrplan.pipeline import load_dataset_file, process
    dataset = load_dataset_file(fixtures.ROOT / "tests/fixtures/simple_river.json")
    outputs = []
    messages = []
    for backend in ["python", "rust"]:
        progress = []
        target = tmp_path / (backend + ".json")
        process("QTEST", dataset, target, tmp_path / (backend + ".svg"),
                qa_backend=backend, metadata_backend=backend, rust_command=worker, progress=progress.append)
        stored = json.loads(target.read_text())
        outputs.append((stored["metadata"]["qa_findings"], stored["metadata"]["osm_objects"]))
        messages.append([m for m in progress if m.startswith("QA-Hinweis")])
    assert outputs[0] == outputs[1]
    assert messages[0] == messages[1]


@pytest.mark.parametrize("corruption", ["schema", "node", "way", "relation", "extra", "diagnostic", "diagnostic_type", "reference"])
def test_invalid_requests(corruption, worker, monkeypatch):
    from riverfahrplan import model_qa_rust
    dataset, result, model = prepared("diagnostics")
    payload = {}
    def capture(command, flag, request_data, timeout, *, decoder):
        payload.update(request_data)
        return []
    monkeypatch.setattr(model_qa_rust, "_run", capture)
    qa.collect_osm_qa_findings(dataset, result, model, backend="rust", rust_command=worker)
    if corruption == "schema": payload["schema_version"] = 45
    if corruption == "node": payload["node_ids"].append(1)
    if corruption == "way": payload["ways"].append(payload["ways"][0])
    if corruption == "relation": payload["relations"].append(payload["relations"][0])
    if corruption == "extra": payload["extra"] = True
    if corruption == "diagnostic": del payload["model"]["metadata"]["unresolved_side_stream_components"][0]["outlet_node_id"]
    if corruption == "diagnostic_type": payload["model"]["metadata"]["unresolved_side_stream_components"] = {}
    if corruption == "reference": payload["relations"][0]["members"][0]["reference"] = "invalid"
    process = subprocess.run([str(worker), "--model-qa"], input=json.dumps(payload), text=True, capture_output=True)
    assert process.returncode != 0
