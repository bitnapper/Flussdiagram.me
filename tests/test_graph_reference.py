"""A reference check must detect drift rather than silently refresh snapshots."""
import importlib.util
import json
from pathlib import Path
from test_graph_rust import worker,reference as corpus
import pytest
SPEC = importlib.util.spec_from_file_location(
    "graph_reference", Path(__file__).parents[1] / "scripts/check-graph-reference.py")
reference = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reference)
BASELINE = Path(__file__).parent / "fixtures/graph_reference.json"

def test_graph_contract_keeps_ids_votes_and_excludes_invalid_segments(worker):
    dataset = reference.load_case('graph_contract_edges.json')
    graph = reference.snapshot(dataset, 'R100', include_model=False)['graph']
    assert 9007199254740993 in graph['node_order']
    assert 999 not in graph['node_order']
    assert all((a != b for a, b in (edge['nodes'] for edge in graph['edges'])))
    shared = next((e for e in graph['edges'] if e['nodes'] == [5, 9007199254740993]))
    assert shared['way_ids'] == [10, 12]
    assert shared['is_main'] is True
    assert graph['main_way_ids'] == [10, 11]
    assert any((v['nodes'] == [5, 9007199254740993] for v in graph['directed_votes']))
    assert any((v['nodes'] == [9007199254740993, 5] for v in graph['directed_votes']))
    dataset.ways[12].node_ids = [5, 9007199254740993, 5, 9007199254740993]
    votes = reference.snapshot(dataset, 'R100', include_model=False)['graph']['directed_votes']
    assert next((v['votes'] for v in votes if v['nodes'] == [5, 9007199254740993])) == 2
    assert next((v['votes'] for v in votes if v['nodes'] == [9007199254740993, 5])) == 2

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

@pytest.mark.parametrize('name,filename,identity,old',corpus.CASES)
def test_frozen_topology_and_main_path(name,filename,identity,old,worker):
    dataset=corpus.load_case(filename,old)
    if name=='equal_paths':del dataset.ways[13]
    expected=json.loads(BASELINE.read_text())['cases'][name]['output']
    actual=reference.snapshot(dataset,identity,rust_command=worker)
    assert reference.differences(expected['graph'],actual['graph'])==[]
    for key in ('wikidata_id','name','main_path','source_node_id','mouth_node_id','main_length_km'):
        assert reference.differences(expected['model'][key],actual['model'][key],field=key)==[]
