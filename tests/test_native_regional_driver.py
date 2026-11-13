"""Full serial regional output, cache contracts and retained-source ownership."""
from copy import deepcopy
import json
import pytest

from riverfahrplan import native_publication, regional, pipeline
from riverfahrplan.native_model import native_model_result
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from riverfahrplan.resources import default_web_dir
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference


def data():
    result = reference.load_case('simple_river.json')
    second = deepcopy(result.to_overpass_json())
    for item in second['elements']:
        item['id'] += 100000
        if item['type'] == 'node':
            item['lon'] += .1
        if 'nodes' in item:
            item['nodes'] = [node + 100000 for node in item['nodes']]
        for member in item.get('members', []):
            member['ref'] = int(member['ref']) + 100000
        if item.get('tags', {}).get('wikidata') == 'QTEST':
            item['tags']['wikidata'] = 'QOTHER'
    result.merge_json(second)
    return result


def boundary():
    result = OsmDataset()
    for oid, lon, lat in [(1, -180, -89), (2, 180, -89), (3, 180, 89), (4, -180, 89)]:
        result.nodes[oid] = OsmNode(oid, lon, lat)
    result.ways[50] = OsmWay(50, [1, 2, 3, 4, 1], {})
    result.relations[60] = OsmRelation(60, {'type': 'boundary', 'boundary': 'administrative', 'admin_level': '8', 'name': 'Testgebiet'}, [{'type': 'way', 'ref': 50, 'role': 'outer'}])
    return result


def build(dataset, target, worker, *, retained=False, **kwargs):
    return regional.build_regional_site(dataset, target, default_web_dir(),
        wikidata_ids=['QTEST', 'QOTHER'], jobs=1,
        model_backend='native' if retained else 'python', rust_command=worker,
        regional_backend='native' if retained else 'python', **kwargs)


def artifacts(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*')
            if p.is_file() and (p.name in {'river.json', 'manifest.json', 'catalogue.geojson'}
                               or p.suffix in {'.svg', '.geojson'})}


@pytest.mark.parametrize('pbf', [False, True])
def test_complete_build_and_single_import(pbf, worker, osmium, tmp_path, monkeypatch):
    dataset = data()
    options = {}
    if pbf:
        from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
        source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'input.pbf', osmium)
        dataset = load_pbf_dataset(source, osmium, REGIONAL_FILTER_EXPRESSIONS)
        options = dict(native_region_pbf_paths=[source], osmium_command=osmium)
    expected = build(dataset, tmp_path/'python', worker, boundary_dataset=boundary())
    assert expected['summary']['failed_rivers'] == 0
    def forbidden(*args, **kwargs):
        raise AssertionError('Python regional index or hydrology used')
    monkeypatch.setattr(regional, 'RegionalDatasetIndex', forbidden)
    monkeypatch.setattr(pipeline, 'build_graph', forbidden)
    monkeypatch.setattr(pipeline, 'build_river_model', forbidden)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        imported = []
        original = session.import_pbf if pbf else session.import_dataset
        def import_once(*args, **kwargs):
            imported.append(args[0])
            assert len(imported) == 1, 'Per-river import must be omitted'
            return original(*args, **kwargs)
        monkeypatch.setattr(session, 'import_pbf' if pbf else 'import_dataset', import_once)
        if pbf:
            monkeypatch.setattr(session, 'import_dataset', forbidden)
        actual = build(dataset, tmp_path/'native', session, retained=True, boundary_dataset=boundary(), **options)
        assert actual['summary']['rendered_rivers'] == 2
        assert actual['summary']['failed_rivers'] == 0
        assert actual['backends']['components']['regional'] == 'native'
        assert len(imported) == 1
        assert session.stats() == before
    assert artifacts(tmp_path/'native') == artifacts(tmp_path/'python')
    river = json.loads((tmp_path/'native/rivers/QTEST/river.json').read_text())
    assert river['metadata']['traversed_areas']


def test_incremental_reuses_and_switching_regional_backend_invalidates(worker, tmp_path, monkeypatch):
    dataset = data()
    def run(retained):
        return build(dataset, tmp_path/'site', worker, retained=retained, incremental=True)
    assert run(False)['summary']['reused_rivers'] == 0
    assert run(True)['summary']['reused_rivers'] == 0
    def forbidden(*args, **kwargs):
        raise AssertionError('Cached river was recomputed')
    with monkeypatch.context() as patch:
        patch.setattr(RustWorkerSession, 'dataset_regional_subset', forbidden)
        assert run(True)['summary']['reused_rivers'] == 2
    assert run(False)['summary']['reused_rivers'] == 0


@pytest.mark.parametrize('failure', ['catalogue', 'render', 'postprocess'])
def test_cleanup_on_build_or_river_failure(failure, worker, tmp_path, monkeypatch):
    dataset = data()
    def broken(*args, **kwargs):
        raise RuntimeError('deliberate failure')
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': 1})
        before = session.stats()
        if failure == 'render':
            monkeypatch.setattr(native_publication, 'process_single', broken)
            report = build(dataset, tmp_path/'site', session, retained=True)
            assert report['summary']['failed_rivers'] == 2
        else:
            monkeypatch.setattr(regional, {'catalogue': 'build_catalogue', 'postprocess': 'write_manifest'}[failure], broken)
            with pytest.raises(RuntimeError, match='deliberate failure'):
                build(dataset, tmp_path/'site', session, retained=True)
        assert session.stats() == before
        assert session.get('caller') == {'keep': 1}


def test_source_limit_failure_preserves_caller(worker, tmp_path):
    with RustWorkerSession(worker, cache_limit_bytes=1024) as session:
        session.put('caller', {'keep': 1})
        before = session.stats()
        with pytest.raises(ValueError):
            build(data(), tmp_path/'site', session, retained=True)
        assert session.stats() == before
        assert not (tmp_path/'site').exists()


def test_retained_model_preserves_source_on_success_and_failure(worker):
    dataset = data()
    with RustWorkerSession(worker) as session:
        session.import_dataset('caller', dataset)
        before = session.stats()
        native_model_result(dataset, 'QTEST', rust_command=session, retained_dataset_key='caller')
        assert session.stats() == before
        with pytest.raises(ValueError):
            native_model_result(dataset, 'QMISSING', rust_command=session, retained_dataset_key='caller')
        assert session.stats() == before
        session.dataset_model_start('caller', 'QTEST', save_as='still-usable')
    with pytest.raises(ValueError, match='caller-owned'):
        native_model_result(dataset, 'QTEST', rust_command=worker, retained_dataset_key='caller')


@pytest.mark.parametrize('options,match', [
    ({'jobs': 0}, 'positive integer'), ({'jobs': True}, 'positive integer'),
    ({'jobs': 1.5}, 'positive integer'),
    ({'model_backend': 'python'}, 'model_backend'), ({'resume': True}, '--resume'),
    ({'native_cache_mib': 0}, 'positive integer'), ({'native_cache_mib': 1.5}, 'positive integer'),
    ({'regional_backend': 'invalid'}, 'unknown regional'),
])
def test_options_fail_before_worker_or_output(options, match, tmp_path):
    kwargs = dict(regional_backend='native', model_backend='native', jobs=1, rust_command='/absent')
    kwargs.update(options)
    with pytest.raises(ValueError, match=match):
        regional.build_regional_site(data(), tmp_path/'site', default_web_dir(), **kwargs)
    assert not (tmp_path/'site').exists()



def test_region_released_before_global_postprocessing(worker, tmp_path, monkeypatch):
    original = regional.publish_connected_waterbodies
    observed = []
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': 1})
        before = session.stats()
        def publish(*args, **kwargs):
            assert session.stats() == before
            observed.append(True)
            return original(*args, **kwargs)
        monkeypatch.setattr(regional, 'publish_connected_waterbodies', publish)
        report = build(data(), tmp_path/'site', session, retained=True, boundary_dataset=boundary())
        assert report['summary']['rendered_rivers'] == 2
        assert observed == [True]
        assert session.stats() == before
