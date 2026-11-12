"""Compact single-river facts preserve QA and publication outputs."""
from pathlib import Path
import pytest
from riverfahrplan import graph_rust, native_model, pipeline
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


@pytest.mark.parametrize('held', [False, True])
def test_full_native_svg_matches_existing_renderer(worker, tmp_path, held):
    from riverfahrplan.native_svg import render_saved_svg
    from riverfahrplan.svg_renderer import render_svg

    dataset = load_dataset_file(FIXTURE)
    options = dict(layout_preset='metro', vertical_scale='proportional', embedded=True,
                   waterway_link_mode='host', debug=True, legend=True,
                   stylesheet_reference='custom.css')
    with native_model.retained_native_model(dataset, 'QTEST', rust_command=worker) as (session, key):
        _, model = native_model.read_retained_native_publication(session, key, 'QTEST')
        options.update(rust_command=session, retained_model_key=key if held else None)
        expected = render_svg(model, tmp_path / 'existing.svg', backend='rust', **options)
        actual = render_saved_svg(model, tmp_path / 'native.svg', **options)
    assert actual.read_bytes() == expected.read_bytes()


@pytest.mark.parametrize('held_dataset', [False, True])
def test_regional_single_publication_matches_full_model_pipeline(worker, tmp_path, monkeypatch, held_dataset):
    from riverfahrplan import regional
    from riverfahrplan.native_svg import render_saved_svg
    from riverfahrplan.worker_session import RustWorkerSession

    dataset = load_dataset_file(FIXTURE)
    expected = tmp_path / 'full'
    actual = tmp_path / 'native'
    expected.mkdir()
    links = {200: 'QOTHER'}
    dataset_key = 'subset' if held_dataset else None
    with RustWorkerSession(worker) as session:
        if dataset_key is not None:
            session.import_dataset(dataset_key, dataset)
        before = session.stats()
        model = pipeline.process(
            'QTEST', dataset, expected / 'river.json', expected / 'QTEST.svg',
            geojson_path=expected / 'QTEST.geojson', model_backend='native',
            rust_command=session, native_dataset_key=dataset_key, way_river_ids=links,
            layout_preset='wide', vertical_scale='uniform', embedded=True,
            waterway_link_mode='host',
        )
        render_saved_svg(
            model, expected / 'QTEST-standalone.svg', rust_command=session,
            layout_preset='wide', vertical_scale='uniform', waterway_link_mode='standalone',
        )

        def forbidden(*args, **kwargs):
            raise AssertionError('Regional publication requested a full Python model')

        monkeypatch.setattr(pipeline, 'process', forbidden)
        monkeypatch.setattr(native_model, '_restore', forbidden)
        result, _, _, _, timings = regional._render_river_case(
            'QTEST', dataset, actual, 'wide', 'uniform', None, links, standalone_svg=True,
            model_backend='native', rust_command=session, native_dataset_key=dataset_key,
        )
        assert result['status'] == 'ok', result
        assert session.stats() == before
    assert ('native_import_seconds' in timings['model_stages_seconds']) == (not held_dataset)
    assert {'metadata_seconds', 'qa_seconds', 'data_export_seconds',
            'svg_seconds', 'standalone_svg_seconds'} <= timings.keys()
    for path in expected.iterdir():
        assert (actual / path.name).read_bytes() == path.read_bytes(), path.name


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

    monkeypatch.setattr(graph_rust, '_decode', forbidden)
    actual = run('compact')
    assert actual.as_dict() == expected.as_dict()
    for name in ('river.json', 'river.geojson', 'river.svg'):
        assert (tmp_path/'compact'/name).read_bytes() == (tmp_path/'full'/name).read_bytes()


@pytest.mark.parametrize('layout,scale,link_mode,embedded', [
    ('compact', 'uniform', 'direct', False),
    ('wide', 'proportional', 'none', False),
    ('metro', 'uniform', 'host', True),
    ('metro', 'proportional', 'standalone', False),
])
@pytest.mark.parametrize('geojson', [False, True])
def test_single_retained_publication_avoids_model_restore(worker, tmp_path, monkeypatch,
                                                        layout, scale, link_mode, embedded, geojson):
    from riverfahrplan.native_publication import process_single
    from riverfahrplan.worker_session import RustWorkerSession
    dataset = load_dataset_file(FIXTURE)
    options = dict(layout_preset=layout, vertical_scale=scale, waterway_link_mode=link_mode,
                   embedded=embedded, debug=True, legend=True, show_unnamed_tributaries=True,
                   show_fish_passes=True, stylesheet_reference='custom.css' if geojson else None)
    expected_messages, actual_messages = [], []
    for name in ('before', 'after'):
        (tmp_path/name).mkdir()
    before, after = tmp_path/'before', tmp_path/'after'
    expected = pipeline.process('QTEST', dataset, before/'river.json', before/'river.svg',
        model_backend='native', rust_command=worker, progress=expected_messages.append,
        geojson_path=before/'river.geojson' if geojson else None, **options)
    def forbidden(*args, **kwargs):
        raise AssertionError('full Python model/graph reconstruction')
    monkeypatch.setattr(native_model, '_restore', forbidden)
    monkeypatch.setattr(graph_rust, '_decode', forbidden)
    original_get = RustWorkerSession.get
    def guarded_get(self, key, *, pointer='', **kwargs):
        assert pointer == '/model/metadata'
        return original_get(self, key, pointer=pointer, **kwargs)
    monkeypatch.setattr(RustWorkerSession, 'get', guarded_get)
    actual = process_single('QTEST', dataset, after/'river.json', after/'river.svg',
        rust_command=worker, progress=actual_messages.append,
        geojson_path=after/'river.geojson' if geojson else None, **options)
    assert (actual.name, actual.wikidata_id, actual.main_length_km) == (
        expected.name, expected.wikidata_id, expected.main_length_km)
    for name in ['river.json', 'river.svg'] + (['river.geojson'] if geojson else []):
        assert (before/name).read_bytes() == (after/name).read_bytes()
    assert [s.replace(str(before), 'OUT') for s in expected_messages] == [
        s.replace(str(after), 'OUT') for s in actual_messages]


def test_native_cli_uses_retained_model(worker, tmp_path, monkeypatch, capsys):
    import sys
    from riverfahrplan import cli
    def forbidden(*args, **kwargs):
        raise AssertionError('CLI reconstructed full model')
    monkeypatch.setattr(native_model, '_restore', forbidden)
    monkeypatch.setattr(pipeline, 'process', forbidden)
    monkeypatch.setattr(sys, 'argv', ['riverfahrplan', 'QTEST', '--osm-input', str(FIXTURE),
        '--model-backend', 'native', '--rust-command', str(worker),
        '--river-json-output', str(tmp_path/'river.json'), '--svg-output', str(tmp_path/'river.svg'),
        '--quiet'])
    assert cli.main() == 0
    assert (tmp_path/'river.json').is_file() and (tmp_path/'river.svg').is_file()
    assert 'Fertig:' in capsys.readouterr().out
