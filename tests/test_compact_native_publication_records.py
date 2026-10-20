"""Model dependencies replace full per-river export without weakening publication checks."""
from copy import deepcopy
from pathlib import Path
import json
import pytest

from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.publication_file_rust import _read
from riverfahrplan.pipeline import process
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import data, boundary, build, artifacts


@pytest.mark.parametrize('workers', [1, 2])
@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
def test_complete_artifacts_match_full_subset(name, filename, identity, old, workers, worker, osmium, tmp_path):
    source = reference.load_case(filename, old)
    path = pbf_fixtures.make_pbf(source.to_overpass_json(), tmp_path/'input.pbf', osmium)
    with RustWorkerSession(worker) as session:
        region = RetainedRegionalIndex(OsmDataset(), session, [path], osmium,
            owns_dataset=True, native_preparation=True)
        try:
            selection = session.dataset_regional_select(region.key, identity)
            full = region.export_records(selection)
            file = tmp_path/'publication.jsonl'
            before = session.stats()
            response = session.dataset_regional_model_batch(region.key, [dict(river_id=identity,
                save_as='model', publication=dict(output_path=str(file), record_limit_bytes=session._response_limit))],
                include_graph=True, prepare_qa=True, prepare_publication=True, workers=workers)
            assert response['schema_version'] == 119
            row = response['jobs'][0]; assert row['status'] == 'ok', row
            compact = _read(file, row['publication'], 'model', session._response_limit)
            assert list(compact.relations) == list(full.relations)
            for kind in ('nodes', 'ways', 'relations'):
                assert set(getattr(compact, kind)) <= set(getattr(full, kind))
            assert set(session.get('model')) == {'model', 'graph'}
            for label, dataset in [('full', full), ('compact', compact)]:
                target = tmp_path/label; target.mkdir()
                process(identity, dataset, target/'river.json', target/'river.svg',
                    geojson_path=target/'river.geojson', model_backend='native', rust_command=session,
                    native_model_key='model', prepared_qa=deepcopy(row['qa']))
            assert {p.name:p.read_bytes() for p in (tmp_path/'full').iterdir()} == {
                p.name:p.read_bytes() for p in (tmp_path/'compact').iterdir()}
            session.drop('model'); assert session.stats() == before
        finally:
            region.close()
        assert session.stats()['retained_values'] == 0


@pytest.mark.parametrize('workers', [1, 2])
def test_real_pbf_build_has_no_full_record_rpc_and_reuses_all(workers, worker, osmium, tmp_path, monkeypatch):
    path = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    options = dict(structural_qa_backend='rust', native_region_pbf_paths=[path], osmium_command=osmium,
        boundary_dataset=boundary(), native_model_batch_size=2, native_model_workers=workers, standalone_svg=True)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with monkeypatch.context() as patch:
            patch.setattr(RetainedRegionalIndex, '_compact_publication_records', False)
            old = build(None, tmp_path/'old', session, retained=True, **options)
        def forbidden(*args, **kwargs):
            raise AssertionError('full per-river dataset export is forbidden')
        monkeypatch.setattr(session, 'dataset_records', forbidden)
        new = build(None, tmp_path/'new', session, retained=True, **options)
        assert old['summary']['failed_rivers'] == new['summary']['failed_rivers'] == 0
        assert new['summary'] == old['summary'] and new['qa'] == old['qa']
        assert artifacts(tmp_path/'new') == artifacts(tmp_path/'old')
        states = lambda root: {p.parent.name:json.loads(p.read_text()) for p in root.rglob('.render-state.json')}
        assert states(tmp_path/'new') == states(tmp_path/'old')
        warm = build(None, tmp_path/'new', session, retained=True, incremental=True, **options)
        assert warm['summary']['reused_rivers'] == 2 and session.stats() == before


@pytest.mark.parametrize('workers', [1, 2])
@pytest.mark.parametrize('existing', [False, True])
def test_file_failure_releases_job_and_preserves_caller(workers, existing, worker, osmium, tmp_path):
    path = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    with RustWorkerSession(worker) as session:
        region = RetainedRegionalIndex(OsmDataset(), session, [path], osmium,
            owns_dataset=True, native_preparation=True)
        try:
            session.put('caller', {'keep': True}); before = session.stats()
            file = tmp_path/'publication.jsonl'
            if existing: file.write_bytes(b'caller-owned')
            result = session.dataset_regional_model_batch(region.key, [dict(river_id='QTEST', save_as='bad',
                publication=dict(output_path=str(file), record_limit_bytes=session._response_limit if existing else 1))],
                include_graph=True, prepare_qa=True, prepare_publication=True, workers=workers)
            assert result['jobs'][0]['status'] == 'error'
            assert result['jobs'][0]['error']['phase'] == 'publication_records'
            assert session.stats() == before and session.get('caller') == {'keep': True}
            if existing: assert file.read_bytes() == b'caller-owned'
            else: assert not file.exists()
        finally: region.close()


def test_corrupt_ack_releases_every_model_and_removes_temporary_files(worker, osmium, tmp_path, monkeypatch):
    path = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    options = dict(structural_qa_backend='rust', native_region_pbf_paths=[path], osmium_command=osmium,
        boundary_dataset=boundary(), native_model_batch_size=2, native_model_workers=2)
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': True}); before = session.stats()
        original = session.dataset_regional_model_batch; paths = []
        def corrupt(*args, **kwargs):
            value = original(*args, **kwargs)
            paths.extend(Path(row['publication']['output_path']) for row in value['jobs'])
            value['jobs'][0]['publication']['sha256'] = '0'*64
            return value
        with monkeypatch.context() as patch:
            patch.setattr(session, 'dataset_regional_model_batch', corrupt)
            result = build(None, tmp_path/'bad', session, retained=True, **options)
        assert result['summary']['failed_rivers'] == 2
        assert session.stats() == before and all(not path.exists() for path in paths)
        result = build(None, tmp_path/'retry', session, retained=True, **options)
        assert result['summary']['failed_rivers'] == 0 and session.stats() == before


@pytest.mark.parametrize('workers', [1, 2])
@pytest.mark.parametrize('invalid', ['graph', 'qa', 'file', 'option'])
def test_invalid_contract_does_not_create_files_or_change_owner(invalid, workers, worker, osmium, tmp_path):
    path = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    with RustWorkerSession(worker) as session:
        region = RetainedRegionalIndex(OsmDataset(), session, [path], osmium,
            owns_dataset=True, native_preparation=True)
        try:
            file = tmp_path/'publication.jsonl'; before = session.stats()
            job = dict(river_id='QTEST', save_as='model', publication=dict(
                output_path=str(file), record_limit_bytes=session._response_limit))
            if invalid == 'file': job.pop('publication')
            with pytest.raises(ValueError):
                session.dataset_regional_model_batch(region.key, [job], workers=workers,
                    include_graph=invalid != 'graph', prepare_qa=invalid != 'qa',
                    prepare_publication=invalid != 'option')
            assert not file.exists() and session.stats() == before
        finally: region.close()
