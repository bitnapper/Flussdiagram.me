"""Native GeoJSON stays byte-compatible without a second geometry RPC."""
from copy import deepcopy
from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import pytest

from riverfahrplan.geojson import write_river_geojson
from riverfahrplan.native_model import read_retained_native_publication
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.publication_file_rust import _read
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import data, boundary, build, artifacts


@contextmanager
def prepared(session, source, identity, root, osmium, *, workers=1):
    root.mkdir(parents=True, exist_ok=True)
    pbf = pbf_fixtures.make_pbf(source.to_overpass_json(), root/'input.pbf', osmium)
    region = RetainedRegionalIndex(OsmDataset(), session, [pbf], osmium,
        owns_dataset=True, native_preparation=True)
    try:
        publication = dict(output_path=str(root/'records.jsonl'), geojson_output_path=str(root/'native.geojson'),
            record_limit_bytes=session._response_limit)
        response = session.dataset_regional_model_batch(region.key, [dict(river_id=identity,
            save_as='model', publication=publication)], workers=workers, include_graph=True,
            prepare_qa=True, prepare_publication=True, prepare_geojson=True)
        assert response['schema_version'] == 120
        row = response['jobs'][0]; assert row['status'] == 'ok', row
        compact = _read(Path(publication['output_path']), row['publication'], 'model', session._response_limit)
        _, model = read_retained_native_publication(session, 'model', identity)
        yield region, model, compact, {'path':Path(publication['geojson_output_path']), 'ack':row['geojson']}
    finally:
        session.drop('model'); region.close()


@pytest.mark.parametrize('workers', [1, 2])
@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
def test_direct_native_file_matches_retained_adapter_and_python(name, filename, identity, old, workers,
        worker, osmium, tmp_path, monkeypatch):
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with prepared(session, reference.load_case(filename, old), identity, tmp_path, osmium, workers=workers) as (_, model, dataset, value):
            old_path = tmp_path/'old.geojson'
            write_river_geojson(model, dataset, old_path, backend='compare', rust_command=session, retained_model_key='model')
            def forbidden(*args, **kwargs): raise AssertionError('geometry sent back to Rust')
            monkeypatch.setattr(session, 'model_geojson_file', forbidden)
            monkeypatch.setattr(session, 'model_geojson_roots', forbidden)
            import riverfahrplan.geojson_geometry_subset as subset
            monkeypatch.setattr(subset, 'geometry_request', forbidden)
            write_river_geojson(model, dataset, tmp_path/'new.geojson', backend='compare', rust_command=session,
                retained_model_key='model', prepared_geojson=value)
            assert (tmp_path/'new.geojson').read_bytes() == old_path.read_bytes()
        assert session.stats() == before


@pytest.mark.parametrize('workers', [1, 2])
def test_complete_publication_and_warm_hits_need_no_geojson_rpc(workers, worker, osmium, tmp_path, monkeypatch):
    path = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    options = dict(structural_qa_backend='rust', native_region_pbf_paths=[path], osmium_command=osmium,
        boundary_dataset=boundary(), native_model_batch_size=2, native_model_workers=workers, standalone_svg=True)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with monkeypatch.context() as patch:
            patch.setattr(RetainedRegionalIndex, '_prepared_batch_geojson', False)
            old = build(None, tmp_path/'old', session, retained=True, **options)
        def forbidden(*args, **kwargs): raise AssertionError('legacy geometry RPC used')
        monkeypatch.setattr(session, 'model_geojson_roots', forbidden)
        monkeypatch.setattr(session, 'model_geojson_file', forbidden)
        monkeypatch.setattr(session, 'dataset_records', forbidden)
        new = build(None, tmp_path/'new', session, retained=True, **options)
        assert new['summary']['failed_rivers'] == old['summary']['failed_rivers'] == 0
        assert new['summary'] == old['summary'] and new['qa'] == old['qa']
        assert artifacts(tmp_path/'new') == artifacts(tmp_path/'old')
        states = lambda root: {p.parent.name:json.loads(p.read_text()) for p in root.rglob('.render-state.json')}
        assert states(tmp_path/'new') == states(tmp_path/'old')
        warm = build(None, tmp_path/'new', session, retained=True, incremental=True, **options)
        assert warm['summary']['reused_rivers'] == 2 and session.stats() == before


@pytest.mark.parametrize('fault', ['key','hash','bytes','identity','schema','path','missing','coordinate','compare'])
def test_bad_prepared_file_preserves_target_and_never_falls_back(fault, worker, osmium, tmp_path, monkeypatch):
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep':True}); before = session.stats()
        with prepared(session, reference.load_case('simple_river.json'), 'QTEST', tmp_path, osmium) as (_, model, dataset, original):
            value = deepcopy(original); ack = value['ack']; file = ack['file']
            if fault == 'key': ack['key'] = 'other'
            if fault == 'hash': ack['sha256'] = '0'*64
            if fault == 'bytes': file['bytes'] += 1
            if fault == 'identity': file['river_id'] = 'QOTHER'
            if fault == 'schema': file['schema_version'] = True
            if fault == 'path': file['output_path'] = str(tmp_path/'wrong')
            if fault == 'missing': value['path'].unlink()
            if fault in {'coordinate','compare'}:
                content = json.loads(value['path'].read_text())
                if fault == 'coordinate': content['features'][0]['geometry']['coordinates'][0][0] = 12345
                else: content['features'][1]['properties']['label'] = 'wrong label'
                encoded = json.dumps(content, ensure_ascii=False, separators=(',',':')).encode()
                value['path'].write_bytes(encoded); file['bytes'] = len(encoded); ack['sha256'] = hashlib.sha256(encoded).hexdigest()
            def forbidden(*args, **kwargs): raise AssertionError('invalid prepared file fell back')
            monkeypatch.setattr(session, 'model_geojson_file', forbidden)
            target = tmp_path/'published.geojson'; target.write_bytes(b'previous')
            with pytest.raises(ValueError):
                write_river_geojson(model, dataset, target, backend='compare', rust_command=session,
                    retained_model_key='model', prepared_geojson=value)
            assert target.read_bytes() == b'previous' and not list(tmp_path.glob('.riverfahrplan-*'))
        assert session.stats() == before and session.get('caller') == {'keep':True}


@pytest.mark.parametrize('workers', [1, 2])
@pytest.mark.parametrize('existing', [False, True])
def test_native_file_failure_discards_its_records_and_preserves_owner(workers, existing, worker, osmium, tmp_path):
    with RustWorkerSession(worker) as session:
        with prepared(session, reference.load_case('simple_river.json'), 'QTEST', tmp_path/'initial', osmium) as (region, _, _, initial):
            record_bytes = max(len(line)+1 for line in (tmp_path/'initial/records.jsonl').read_bytes().splitlines())
            cap = initial['ack']['file']['bytes']-1
            assert cap >= record_bytes
            target = tmp_path/'new.geojson'
            if existing: target.write_bytes(b'owner')
            records = tmp_path/'new.jsonl'; before = session.stats()
            response = session.dataset_regional_model_batch(region.key, [dict(river_id='QTEST', save_as='bad',
                publication=dict(output_path=str(records), geojson_output_path=str(target),
                    record_limit_bytes=session._response_limit if existing else cap))],
                workers=workers, include_graph=True, prepare_qa=True, prepare_publication=True, prepare_geojson=True)
            assert response['jobs'][0]['status'] == 'error'
            assert response['jobs'][0]['error']['phase'] == 'geojson'
            assert session.stats() == before and not records.exists()
            if existing: assert target.read_bytes() == b'owner'
            else: assert not target.exists()


@pytest.mark.parametrize('workers', [1, 2])
@pytest.mark.parametrize('fault', ['graph','qa','publication','file','option'])
def test_bad_contract_preserves_source_and_creates_no_file(fault, workers, worker, osmium, tmp_path):
    with RustWorkerSession(worker) as session:
        with prepared(session, reference.load_case('simple_river.json'), 'QTEST', tmp_path/'initial', osmium) as (region, _, _, _):
            records = tmp_path/'records'; geojson = tmp_path/'geometry'; before = session.stats()
            file = dict(output_path=str(records), geojson_output_path=str(geojson), record_limit_bytes=session._response_limit)
            if fault == 'file': file.pop('geojson_output_path')
            with pytest.raises(ValueError):
                session.dataset_regional_model_batch(region.key, [dict(river_id='QTEST', save_as='bad', publication=file)],
                    workers=workers, include_graph=fault!='graph', prepare_qa=fault!='qa',
                    prepare_publication=fault!='publication', prepare_geojson=fault!='option')
            assert not records.exists() and not geojson.exists() and session.stats() == before


def test_bad_first_file_does_not_strand_later_models_and_can_retry(worker, osmium, tmp_path, monkeypatch):
    path = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    options = dict(structural_qa_backend='rust', native_region_pbf_paths=[path], osmium_command=osmium,
        boundary_dataset=boundary(), native_model_batch_size=2, native_model_workers=2)
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep':True}); before = session.stats(); original = session.dataset_regional_model_batch; paths = []
        def corrupt(*args, **kwargs):
            value = original(*args, **kwargs)
            paths.extend(Path(row['geojson']['file']['output_path']) for row in value['jobs'])
            value['jobs'][0]['geojson']['sha256'] = '0'*64
            return value
        with monkeypatch.context() as patch:
            patch.setattr(session, 'dataset_regional_model_batch', corrupt)
            result = build(None, tmp_path/'bad', session, retained=True, **options)
        assert result['summary']['failed_rivers'] == 1
        assert session.stats() == before and all(not path.exists() for path in paths)
        result = build(None, tmp_path/'retry', session, retained=True, **options)
        assert result['summary']['failed_rivers'] == 0 and session.stats() == before
