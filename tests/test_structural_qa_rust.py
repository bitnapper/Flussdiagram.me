"""Exact structural QA messages, evidence and ordering from raw OSM records."""
import pytest
from riverfahrplan import qa
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures

worker = fixtures.worker
reference = fixtures.reference


def data(case):
    d = OsmDataset()
    for ident in [1, 2, 3]: d.nodes[ident] = OsmNode(ident, 10, 50)
    d.ways[10] = OsmWay(10, [1, 2, 3], {"waterway": "river"})
    d.ways[11] = OsmWay(11, [3, 2], {"waterway": "stream"})
    d.relations[20] = OsmRelation(20, {"type": "waterway", "waterway": "river", "wikidata": "Q1"},
                                 [{"type": "way", "ref": 10, "role": "main_stream"}])
    rel = d.relations[20]
    if case == "multiple":
        d.relations[19] = OsmRelation(19, dict(rel.tags), list(rel.members))
        d.relations[21] = OsmRelation(21, {**rel.tags, "wikidata": "Q0"}, [])
    if case == "side_only": rel.members = [{"type": "way", "ref": 11, "role": "side_stream"}]
    if case == "nested": rel.members = [{"type": "relation", "ref": 99, "role": "main_stream"}]
    if case == "empty": rel.members = []
    if case == "null_ref": rel.members = [{"type": "way", "ref": None, "role": "alien"}]
    if case == "unknown": rel.members += [{"type": "node", "ref": 1, "role": "Z"}, {"type": "way", "ref": 11, "role": "A"}]
    if case == "duplicate": rel.members += [dict(rel.members[0]), {"type": "node", "ref": 1}, {"type": "node", "ref": 1}]
    if case == "missing": rel.members += [{"type": kind, "ref": 99} for kind in ["way", "relation", "node", "unknown"]]
    if case == "missing_node": d.ways[10].node_ids = [1, 99, 98, 99]
    if case == "unsupported": d.ways[10].tags = {"waterway": "dam"}
    if case == "inherited": d.ways[10].tags = {}
    if case == "untyped_empty": d.ways[10].tags = {"waterway": ""}
    if case == "untyped_blocked": d.ways[10].tags = {"natural": ""}
    if case == "untyped_no_parent": d.ways[10].tags = {}; rel.tags["waterway"] = "other"
    if case == "pressurised": d.ways[10].tags["waterway"] = "pressurised"
    if case == "structure": rel.tags["barrier"] = "dam"
    if case == "deprecated_tributary":
        for ident, tags in [
            (23, {"type": "waterway", "waterway": "stream"}),
            (21, {"type": "waterway", "waterway": "stream"}),
            (22, {"type": "waterway", "waterway": "dam"}),
        ]:
            d.relations[ident] = OsmRelation(ident, tags, [])
            rel.members.append({"type": "relation", "ref": ident, "role": "tributary"})
        rel.members.extend([
            {"type": "relation", "ref": 23, "role": "tributary"},
            {"type": "way", "ref": 11, "role": "tributary"},
            {"type": "relation", "ref": 99, "role": "tributary"},
        ])
    if case.startswith("fgkz_"):
        rel.members.append({"type": "way", "ref": 11, "role": "main_stream"})
        d.ways[10].tags["ref:fgkz"] = "0012"
        if case in {"fgkz_common", "fgkz_incomplete", "fgkz_nested"}:
            d.ways[11].tags["ref:fgkz"] = "0012"
        if case in {"fgkz_duplicate", "fgkz_distinct"}:
            rel.tags["ref:fgkz"] = "0012"
            d.ways[11].tags["ref:fgkz"] = "00120"
        if case == "fgkz_distinct":
            d.ways[10].tags["ref:fgkz"] = "0012;0013"
        if case == "fgkz_distinct_without_relation":
            d.ways[11].tags["ref:fgkz"] = "00120"
        if case == "fgkz_list":
            rel.tags["ref:fgkz"] = " 0013; 0012 "
            d.ways[10].tags["ref:fgkz"] = "0012;0013"
        if case == "fgkz_incomplete":
            del d.ways[11]
        if case == "fgkz_nested":
            rel.members.append({"type": "relation", "ref": 99, "role": "main_stream"})
    if case == "main_way_metadata":
        d.ways[10].tags.update({
            "image": "https://example.org/river.jpg", "wikimedia_commons": "Category:River",
            "wikipedia": "de:Fluss", "tunnel": "yes", "layer": "-1",
            "name": "Fluss", "wikidata": "Q1", "operator": "Verband",
        })
        rel.tags["wikipedia"] = "de:Fluss"
        rel.members.append({"type": "way", "ref": 11, "role": "side_stream"})
        d.ways[11].tags["image"] = "https://example.org/side.jpg"
    if case == "main_way_metadata_distinct":
        rel.tags["image"] = "https://example.org/river.jpg"
        d.ways[10].tags.update({"image": "https://example.org/section.jpg", "wikipedia": " "})
    if case.startswith("continuation_"):
        rel.tags["name"] = "Testbach"
        d.nodes[4] = OsmNode(4, 10, 51)
        d.ways[11] = OsmWay(11, [3, 4], {"waterway": "stream", "name": " Testbach "})
        if case == "continuation_upstream":
            d.ways[11].node_ids = [4, 1]
        if case == "continuation_against_flow":
            d.ways[11].node_ids.reverse()
        if case == "continuation_inner_contact":
            d.ways[11].node_ids = [2, 4]
        if case == "continuation_other_relation":
            d.relations[21] = OsmRelation(21, {"type": "waterway", "wikidata": "Q2"}, [
                {"type": "way", "ref": "11", "role": "main_stream"},
            ])
        if case == "continuation_other_identity":
            d.ways[11].tags["wikidata"] = "Q2"
        if case == "continuation_ambiguous":
            d.ways[12] = OsmWay(12, [3, 4], dict(d.ways[11].tags))
        if case == "continuation_incomplete":
            rel.members.append({"type": "way", "ref": 99, "role": "main_stream"})
        if case == "continuation_existing_member":
            rel.members.append({"type": "way", "ref": 11, "role": "side_stream"})
    if case == "fallback": rel.tags.pop("wikidata")
    if case == "empty_identity": rel.tags["wikidata"] = ""
    if case == "unicode": rel.tags["wikidata"] = "Fluss 🦦"
    if case == "null_role": rel.members[0]["role"] = None
    if case == "numeric_ref": rel.members[0]["ref"] = "١_٠"
    if case == "unknown_type": rel.members = [{"ref": 10}, {"ref": 10}]
    return d


FGKZ_CASES = ["fgkz_common", "fgkz_duplicate", "fgkz_distinct", "fgkz_distinct_without_relation",
              "fgkz_list", "fgkz_incomplete", "fgkz_nested", "fgkz_partial"]

CONTINUATION_CASES = [
    "continuation_downstream", "continuation_upstream", "continuation_against_flow",
    "continuation_inner_contact", "continuation_other_relation", "continuation_other_identity",
    "continuation_ambiguous", "continuation_incomplete", "continuation_existing_member",
]

METADATA_CASES = ["main_way_metadata", "main_way_metadata_distinct"]

CASES = ["base", "multiple", "side_only", "nested", "empty", "null_ref", "unknown",
         "duplicate", "missing", "missing_node", "unsupported", "inherited", "untyped_empty",
         "untyped_blocked", "untyped_no_parent", "pressurised", "structure", "fallback",
         "empty_identity", "unicode", "null_role", "numeric_ref", "unknown_type", "deprecated_tributary", *FGKZ_CASES, *METADATA_CASES, *CONTINUATION_CASES]


@pytest.mark.parametrize("case", FGKZ_CASES)
def test_fgkz_member_findings(case):
    findings = qa.collect_structural_qa_findings(data(case), ["Q1"])
    findings = [f for f in findings if f.code in {"move_main_way_fgkz_to_relation", "redundant_main_way_fgkz"}]
    if case == "fgkz_common":
        finding, = findings
        assert (finding.code, finding.osm_id) == ("move_main_way_fgkz_to_relation", 20)
        assert finding.details == {"way_ids": [10, 11], "fgkz": "0012"}
    elif case in {"fgkz_duplicate", "fgkz_list"}:
        finding, = findings
        assert (finding.code, finding.osm_id) == ("redundant_main_way_fgkz", 10)
        codes = ["0012", "0013"] if case == "fgkz_list" else ["0012"]
        assert finding.details == {"relation_id": 20, "fgkz_codes": codes}
    else:
        assert not findings


@pytest.mark.parametrize("case", METADATA_CASES)
def test_main_way_metadata_finding(case):
    findings = [f for f in qa.collect_structural_qa_findings(data(case), ["Q1"])
                if f.code == "main_way_relation_metadata"]
    if case == "main_way_metadata_distinct":
        assert not findings
    else:
        finding, = findings
        assert (finding.severity, finding.object_type, finding.osm_id) == ("warning", "way", 10)
        assert finding.details == {"relation_id": 20, "tags": {
            "image": "https://example.org/river.jpg",
            "wikimedia_commons": "Category:River",
            "wikipedia": "de:Fluss",
        }}


@pytest.mark.parametrize("case", CONTINUATION_CASES)
def test_continuation_finding(case):
    findings = qa.collect_structural_qa_findings(data(case), ["Q1"])
    matches = [finding for finding in findings if finding.code == "same_name_waterway_continuation"]
    if case in {"continuation_downstream", "continuation_upstream"}:
        finding, = matches
        assert (finding.severity, finding.osm_id) == ("warning", 11)
        assert finding.details == {"relation_id": 20, "connection_node_ids": [
            3 if case == "continuation_downstream" else 1,
        ]}
    else:
        assert not matches


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_structural_findings(case, backend, worker):
    dataset = data(case)
    expected = qa.collect_structural_qa_findings(dataset)
    actual = qa.collect_structural_qa_findings(dataset, backend=backend, rust_command=worker)
    assert actual == expected
    assert [f.as_dict() for f in actual] == [f.as_dict() for f in expected]


def test_deprecated_tributary_relation_warns_with_sorted_waterway_ids():
    findings = qa.collect_structural_qa_findings(data("deprecated_tributary"), ["Q1"])
    tributaries = [f for f in findings if f.code == "deprecated_waterway_tributary_relation"]
    assert len(tributaries) == 1
    finding = tributaries[0]
    assert finding.severity == "warning"
    assert finding.object_type == "relation" and finding.osm_id == 20
    assert finding.details == {"relation_ids": [21, 23]}


@pytest.mark.parametrize("selected", [[], ["Q1"], ["Q0"], ["Q1", "Q0"], ["R20"], ["missing"]])
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_selection(selected, backend, worker):
    dataset = data("multiple")
    expected = qa.collect_structural_qa_findings(dataset, selected)
    assert qa.collect_structural_qa_findings(dataset, iter(selected), backend=backend, rust_command=worker) == expected


@pytest.mark.parametrize("name,filename,identity,old", reference.CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_frozen_dataset_qa(name, filename, identity, old, backend, worker):
    dataset = reference.load_case(filename, old)
    expected = qa.collect_structural_qa_findings(dataset)
    assert qa.collect_structural_qa_findings(dataset, backend=backend, rust_command=worker) == expected


def test_native_does_not_call_python_rules(worker, monkeypatch):
    dataset = data("missing")
    expected = qa.collect_structural_qa_findings(dataset)
    def forbidden(*args, **kwargs):
        raise AssertionError("Python structural QA executed")
    for name in ["collect_structural_qa_findings_python", "is_waterway_relation", "relation_river_id", "is_flowing_waterway", "untyped_waterway_member"]:
        monkeypatch.setattr(qa, name, forbidden)
    assert qa.collect_structural_qa_findings(dataset, backend="rust", rust_command=worker) == expected


def test_unselected_invalid_reference_is_not_evaluated(worker):
    dataset = data("base")
    dataset.relations[20].members[0]["ref"] = "invalid"
    assert qa.collect_structural_qa_findings(dataset, [], backend="compare", rust_command=worker) == []


def test_explicit_backends():
    assert qa.collect_structural_qa_findings(data("empty"), rust_command="missing")
    with pytest.raises(ValueError, match="backend"):
        qa.collect_structural_qa_findings(data("base"), backend="invalid")


@pytest.mark.parametrize("corruption", ["schema", "code", "message", "severity", "identity", "details", "extra"])
def test_invalid_worker_responses(corruption, monkeypatch):
    from riverfahrplan import structural_qa_rust
    finding = {"code": "missing_main_way_nodes", "message": "Evidence", "severity": "error",
               "wikidata_id": "Q1", "object_type": "way", "osm_id": 10, "details": {"node_ids": [99]}}
    response = {"schema_version": 1, "findings": [finding]}
    if corruption == "schema": response["schema_version"] = True
    if corruption == "code": finding["code"] = "invented"
    if corruption == "message": finding["message"] = None
    if corruption == "severity": finding["severity"] = "fatal"
    if corruption == "identity": finding["osm_id"] = True
    if corruption == "details": finding["details"] = []
    if corruption == "extra": finding["extra"] = 1
    def fake(command, flag, payload, timeout, *, decoder):
        return decoder(response)
    monkeypatch.setattr(structural_qa_rust, "_run", fake)
    with pytest.raises(ValueError):
        qa.collect_structural_qa_findings(data("base"), backend="rust", rust_command="unused")


def test_regional_build_native_structural_qa(worker, tmp_path):
    from riverfahrplan.pipeline import load_dataset_file
    from riverfahrplan.regional import build_regional_site
    from riverfahrplan.resources import default_web_dir
    dataset = load_dataset_file(fixtures.ROOT / "tests/fixtures/simple_river.json")
    reports = []
    for backend in ["python", "rust"]:
        report = build_regional_site(dataset, tmp_path / backend, default_web_dir(),
                                     wikidata_ids=["QTEST"], structural_qa_backend=backend,
                                     rust_command=worker)
        reports.append(report["qa"])
    assert reports[0] == reports[1]
