"""Real spawned native jobs: artifacts, reuse, failures and parent ownership."""
import json

import pytest

from riverfahrplan import pbf, regional
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.resources import default_web_dir
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_native_regional_driver import artifacts, boundary, data


@pytest.mark.parametrize('reuse', [False, True])
@pytest.mark.parametrize('direct_pbf', [False, True])
@pytest.mark.parametrize('jobs', [2, 'auto'])
def test_spawned_build_matches_serial(reuse, direct_pbf, jobs, worker, osmium, tmp_path, monkeypatch):
    dataset = data()
    options = dict(wikidata_ids=['QOTHER', 'QTEST'], model_backend='native',
                   regional_backend='native', structural_qa_backend='rust',
                   boundary_dataset=boundary(), standalone_svg=True,
                   available_memory_mib=4096, native_worker_reuse=reuse)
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
    assert metrics['native_worker_reuse'] == reuse
    if reuse:
        assert all(row['native_worker']['reusable_after_job']
                   and not any(row['native_worker']['retained_after_job'].values())
                   for row in metrics['rivers'])
    else:
        assert all('native_worker' not in row for row in metrics['rivers'])
    assert all('_native_worker' not in row for row in actual['rivers'])
    assert all('native_import_seconds' not in r['phase_seconds']['model_stages_seconds']
               and r['phase_seconds']['native_subset_import_seconds'] >= 0
               and r['preparation_phase_seconds']['native_subset_transfer_bytes'] > 0
               for r in metrics['rivers'])


def test_cache_reused_across_job_counts_without_starting_pool(worker, tmp_path, monkeypatch):
    options = dict(wikidata_ids=['QTEST', 'QOTHER'], model_backend='native',
                   regional_backend='native', rust_command=worker, incremental=True, native_worker_reuse=True)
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
    monkeypatch.setattr(RetainedRegionalIndex, 'subset_file', forbidden)
    for jobs in [1, 2, 'auto']:
        result = regional.build_regional_site(data(), target, default_web_dir(), jobs=jobs, **options)
        assert result['summary']['reused_rivers'] == 2
        assert artifacts(target) == expected


def test_parallel_river_failure_and_publication_failure_preserve_caller(worker, tmp_path, monkeypatch):
    from contextlib import contextmanager
    original_temporary = regional.TemporaryDirectory
    transfers = []
    @contextmanager
    def temporary(**kwargs):
        with original_temporary(dir=tmp_path, **kwargs) as directory:
            transfers.append(directory)
            yield directory
    monkeypatch.setattr(regional, 'TemporaryDirectory', temporary)
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': 1})
        before = session.stats()
        options = dict(wikidata_ids=['QTEST', 'QMISSING', 'QOTHER'], jobs=2,
                       model_backend='native', regional_backend='native', rust_command=session, native_worker_reuse=True)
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
    assert len(transfers) == 2
    from pathlib import Path
    assert all(not Path(directory).exists() for directory in transfers)


def test_submission_failure_removes_transfer_files_and_preserves_source(worker, tmp_path, monkeypatch):
    from contextlib import contextmanager
    from pathlib import Path
    original_temporary = regional.TemporaryDirectory
    transfers = []
    @contextmanager
    def temporary(**kwargs):
        with original_temporary(dir=tmp_path, **kwargs) as directory:
            transfers.append(directory)
            yield directory
    def broken_submit(*args, **kwargs):
        raise RuntimeError('submission failed')
    monkeypatch.setattr(regional, 'TemporaryDirectory', temporary)
    monkeypatch.setattr(regional.ProcessPoolExecutor, 'submit', broken_submit)
    with RustWorkerSession(worker) as session:
        before=session.stats()
        report=regional.build_regional_site(data(),tmp_path/'site',default_web_dir(),
            wikidata_ids=['QTEST','QOTHER'],jobs=2,model_backend='native',regional_backend='native',rust_command=session)
        assert report['summary']['failed_rivers']==2
        assert all(r['message']=='submission failed' for r in report['rivers'])
        assert session.stats()==before
    assert len(transfers)==1 and not Path(transfers[0]).exists()


@pytest.mark.parametrize('fails', [False, True])
def test_job_owns_and_closes_its_worker(fails, worker, monkeypatch, tmp_path):
    from riverfahrplan.osm import OsmDataset
    subset = tmp_path/'subset.json'
    with RustWorkerSession(worker) as session:
        session.import_dataset('source', OsmDataset())
        session.dataset_subset_file('source', subset)
    sessions = []
    def render(*args, **kwargs):
        session = kwargs['rust_command']
        assert kwargs['model_backend'] == 'native'
        sessions.append(session)
        session.put('temporary', {'job': 1})
        if fails:
            raise RuntimeError('job failed')
        return 'done', [], 0., None, {}
    monkeypatch.setattr(regional, '_render_river_case', render)
    options = dict(worker_argv=[worker], cache_limit_bytes=1024, subset_file=subset)
    if fails:
        with pytest.raises(RuntimeError, match='job failed'):
            regional._render_native_regional_case(**options)
    else:
        assert regional._render_native_regional_case(**options)[0] == 'done'
    assert len(sessions) == 1
    assert sessions[0].process.poll() == 0
    with pytest.raises(ValueError, match='closed'):
        sessions[0].stats()
