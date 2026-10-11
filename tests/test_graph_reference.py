"""A reference check must detect drift rather than silently refresh snapshots."""
import importlib.util
import json
from pathlib import Path

import pytest


SPEC = importlib.util.spec_from_file_location(
    "graph_reference", Path(__file__).parents[1] / "scripts/check-graph-reference.py")
reference = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reference)
BASELINE = Path(__file__).parent / "fixtures/graph_reference.json"


def test_current_corpus_matches_reviewed_reference():
    actual, timings = reference.run_corpus(1)
    assert reference.differences(json.loads(BASELINE.read_text()), actual) == []
    assert len(timings) == 8


def test_graph_contract_keeps_ids_votes_and_excludes_invalid_segments():
    dataset = reference.load_case("graph_contract_edges.json")
    graph = reference.snapshot(dataset, "R100", include_model=False)["graph"]
    assert 9007199254740993 in graph["node_order"]
    assert 999 not in graph["node_order"]
    assert all(a != b for a, b in (edge["nodes"] for edge in graph["edges"]))
    shared = next(e for e in graph["edges"] if e["nodes"] == [5, 9007199254740993])
    assert shared["way_ids"] == [10, 12]
    assert shared["is_main"] is True
    assert graph["main_way_ids"] == [10, 11]
    assert any(v["nodes"] == [5, 9007199254740993] for v in graph["directed_votes"])
    assert any(v["nodes"] == [9007199254740993, 5] for v in graph["directed_votes"])
    dataset.ways[12].node_ids = [5, 9007199254740993, 5, 9007199254740993]
    votes = reference.snapshot(dataset, "R100", include_model=False)["graph"]["directed_votes"]
    assert next(v["votes"] for v in votes if v["nodes"] == [5, 9007199254740993]) == 2
    assert next(v["votes"] for v in votes if v["nodes"] == [9007199254740993, 5]) == 2


def test_comparison_does_not_tolerate_changed_identity_order_or_roles():
    assert reference.differences({"node_id": 9007199254740993}, {"node_id": 9007199254740994})
    assert reference.differences({"main_path": [1, 2, 3]}, {"main_path": [3, 2, 1]})
    assert reference.differences({"kind": "tributary"}, {"kind": "side_stream"})
    assert reference.differences({"node_id": 1}, {"node_id": 1.0})
    assert reference.differences({"value": None}, {})


def test_length_tolerance_is_absolute_and_limited_to_named_measurements():
    assert not reference.differences({"length_m": 100.0}, {"length_m": 100.0000005})
    assert reference.differences({"length_m": 100.0}, {"length_m": 100.000002})
    assert reference.differences({"coordinate": 10.0}, {"coordinate": 10.000000001})
    assert reference.differences({"km": 1.0}, {"km": float("nan")})
    assert reference.differences({"km": float("inf")}, {"km": float("inf")})


def test_failed_check_preserves_reference_and_reports_exact_field(tmp_path, capsys):
    baseline = json.loads(BASELINE.read_text())
    baseline["cases"]["simple"]["output"]["model"]["main_path"].reverse()
    path, report = tmp_path / "reference.json", tmp_path / "report.json"
    path.write_text(json.dumps(baseline))
    original = path.read_bytes()
    assert reference.main(["--check", str(path), "--runs", "1", "--report", str(report)]) == 1
    assert path.read_bytes() == original
    assert "/cases/simple/output/model/main_path/" in capsys.readouterr().out
    assert json.loads(report.read_text())["differences"]


def test_report_cannot_overwrite_reference(tmp_path):
    path = tmp_path / "reference.json"
    path.write_text("keep")
    with pytest.raises(SystemExit) as error:
        reference.main(["--record", str(path), "--report", str(path)])
    assert error.value.code == 2
    assert path.read_text() == "keep"
