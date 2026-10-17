"""Real spawned native jobs: artifacts, reuse, failures and parent ownership."""
import json

import pytest

from riverfahrplan import pbf, regional
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.resources import default_web_dir
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_native_regional_driver import artifacts, boundary, data


@pytest.mark.parametrize('direct_pbf', [False, True])
@pytest.mark.parametrize('jobs', [2, 'auto'])
def test_spawned_build_matches_serial(direct_pbf, jobs, worker, osmium, tmp_path, monkeypatch):
    dataset = data()
    options = dict(wikidata_ids=['QOTHER', 'QTEST'], model_backend='native',
                   regional_backend='native', structural_qa_backend='rust',
                   boundary_dataset=boundary(), standalone_svg=True,
                   available_memory_mib=4096)
    if direct_pbf:
        source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'input.pbf', osmium)
        options.update(native_region_pbf_paths=[source], osmium_command=osmium)
        dataset = None
    expected = regional.build_regional_site(dataset, tmp_path/'serial', default_web_dir(),
                                          jobs=1, rust_command=worker, **options)
    # These guards run in the coordinator only; children must reconstruct their
    # own sessions from plain argv, rather than inherit or pickle these objects.
    def forbidden(*args, **kwargs):
        raise AssertionError('parallel coordinator built a model or loaded a Python region')
    monkeypatch.setattr(RetainedRegionalIndex, 'retain_river', forbidden)
    monkeypatch.setattr(pbf, 'load_pbf_dataset', forbidden)
    with RustWorkerSession([worker], cache_limit_bytes=64*1024**2) as session:
        session.put('caller', {'keep': 1})
        before = session.stats()
        imports = []
        original = session.import_pbf if direct_pbf else session.import_dataset
        def import_once(*args, **kwargs):
            imports.append(args[0])
            return original(*args, **kwargs)
        monkeypatch.setattr(session, 'import_pbf' if direct_pbf else 'import_dataset', import_once)
        actual = regional.build_regional_site(dataset, tmp_path/'parallel', default_web_dir(),
                                             jobs=jobs, rust_command=session, **options)
        assert len(imports) == 1
        assert session.stats() == before
        assert session.get('caller') == {'keep': 1}
    assert actual['summary'] == expected['summary']
    assert actual['rivers'] == expected['rivers']
    assert actual['qa'] == expected['qa']
    assert actual['backends'] == expected['backends']
    assert artifacts(tmp_path/'parallel') == artifacts(tmp_path/'serial')
    metrics = json.loads((tmp_path/'parallel/build-metrics.json').read_text())
    assert metrics['jobs'] == 2
    assert all(r['phase_seconds']['model_stages_seconds']['native_import_seconds'] >= 0
               for r in metrics['rivers'])


def test_cache_reused_across_job_counts_without_starting_pool(worker, tmp_path, monkeypatch):
    options = dict(wikidata_ids=['QTEST', 'QOTHER'], model_backend='native',
                   regional_backend='native', rust_command=worker, incremental=True)
    target = tmp_path/'site'
    initial = regional.build_regional_site(data(), target, default_web_dir(), jobs=2, **options)
    assert initial['summary']['reused_rivers'] == 0
    expected = artifacts(target)
    # A pool context may be entered, but no task/session should be started for
    # cached rivers. In particular the parent's retained subsets stay unused.
    def forbidden(*args, **kwargs):
        raise AssertionError('cached river submitted or retained')
    monkeypatch.setattr(regional.ProcessPoolExecutor, 'submit', forbidden)
    monkeypatch.setattr(RetainedRegionalIndex, 'retain_river', forbidden)
    for jobs in [1, 2, 'auto']:
        result = regional.build_regional_site(data(), target, default_web_dir(), jobs=jobs, **options)
        assert result['summary']['reused_rivers'] == 2
        assert artifacts(target) == expected


def test_parallel_river_failure_and_publication_failure_preserve_caller(worker, tmp_path, monkeypatch):
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': 1})
        before = session.stats()
        options = dict(wikidata_ids=['QTEST', 'QMISSING', 'QOTHER'], jobs=2,
                       model_backend='native', regional_backend='native', rust_command=session)
        report = regional.build_regional_site(data(), tmp_path/'site', default_web_dir(), **options)
        assert report['summary']['failed_rivers'] == 1
        assert report['summary']['rendered_rivers'] == 2
        assert [r['wikidata_id'] for r in report['rivers']] == ['QMISSING', 'QOTHER', 'QTEST']
        assert report['rivers'][0]['error_type'] == 'ValueError'
        assert session.stats() == before
        def broken(*args, **kwargs):
            assert session.stats() == before
            raise RuntimeError('publication failed')
        monkeypatch.setattr(regional, 'write_manifest', broken)
        with pytest.raises(RuntimeError, match='publication failed'):
            regional.build_regional_site(data(), tmp_path/'broken', default_web_dir(), **options)
        assert session.stats() == before
        assert session.get('caller') == {'keep': 1}


@pytest.mark.parametrize('fails', [False, True])
def test_job_owns_and_closes_its_worker(fails, worker, monkeypatch):
    sessions = []
    def render(*args, **kwargs):
        session = kwargs['rust_command']
        assert kwargs['model_backend'] == 'native'
        sessions.append(session)
        session.put('temporary', {'job': 1})
        if fails:
            raise RuntimeError('job failed')
        return 'done'
    monkeypatch.setattr(regional, '_render_river_case', render)
    options = dict(worker_argv=[worker], cache_limit_bytes=1024)
    if fails:
        with pytest.raises(RuntimeError, match='job failed'):
            regional._render_native_regional_case(**options)
    else:
        assert regional._render_native_regional_case(**options) == 'done'
    assert len(sessions) == 1
    assert sessions[0].process.poll() == 0
    with pytest.raises(ValueError, match='closed'):
        sessions[0].stats()
