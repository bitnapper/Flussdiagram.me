"""Compact single-river facts preserve QA and publication outputs."""
from pathlib import Path
import pytest
from riverfahrplan import native_model, pipeline
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm_acquisition import load_dataset_file
from riverfahrplan.publication_graph import PublicationGraph
from riverfahrplan.qa import collect_osm_qa_findings_python
from test_graph_rust import worker

FIXTURE = Path(__file__).parent / 'fixtures/simple_river.json'


def facts(graph):
    return PublicationGraph(graph.graph.number_of_nodes(), graph.graph.number_of_edges(),
                            graph.main_way_ids, graph.main_edge_keys)


@pytest.mark.parametrize('damaged', [False, True])
def test_reference_qa_accepts_compact_facts(damaged):
    dataset = load_dataset_file(FIXTURE)
    if damaged:
        dataset.relations[900].members.extend([
            {'type': 'way', 'ref': 100, 'role': 'main_stream'},
            {'type': 'way', 'ref': 99999, 'role': 'main_stream'},
        ])
    graph = build_graph(dataset, 'QTEST')
    model = build_river_model(dataset, graph, 'QTEST')
    expected = collect_osm_qa_findings_python(dataset, graph, model)
    actual = collect_osm_qa_findings_python(dataset, facts(graph), model)
    assert [f.as_dict() for f in actual] == [f.as_dict() for f in expected]
    if damaged:
        assert {'missing_main_relation_members', 'duplicate_main_relation_members'} <= {f.code for f in actual}


@pytest.mark.parametrize('layout,scale,link_mode,embedded', [
    ('compact', 'uniform', 'direct', False),
    ('wide', 'proportional', 'none', False),
    ('metro', 'uniform', 'host', True),
    ('metro', 'proportional', 'standalone', False),
])
def test_native_output_matches_full_graph_transfer(worker, tmp_path, monkeypatch,
                                                   layout, scale, link_mode, embedded):
    dataset = load_dataset_file(FIXTURE)
    original = native_model.native_model_result

    def full_transfer(*args, **kwargs):
        assert kwargs.pop('publication_graph') is True
        graph, model = original(*args, **kwargs)
        return facts(graph), model

    def run(label):
        root = tmp_path / label
        root.mkdir()
        return pipeline.process('QTEST', dataset, root/'river.json', root/'river.svg',
            geojson_path=root/'river.geojson', model_backend='native', rust_command=worker,
            layout_preset=layout, vertical_scale=scale, waterway_link_mode=link_mode,
            embedded=embedded, debug=True, legend=True, show_unnamed_tributaries=True,
            show_fish_passes=True, stylesheet_reference='custom.css')

    monkeypatch.setattr(native_model, 'native_model_result', full_transfer)
    expected = run('full')
    monkeypatch.setattr(native_model, 'native_model_result', original)

    def forbidden(*args, **kwargs):
        raise AssertionError('single-river publication reconstructed a full graph')

    monkeypatch.setattr(native_model, '_decode', forbidden)
    actual = run('compact')
    assert actual.as_dict() == expected.as_dict()
    for name in ('river.json', 'river.geojson', 'river.svg'):
        assert (tmp_path/'compact'/name).read_bytes() == (tmp_path/'full'/name).read_bytes()
