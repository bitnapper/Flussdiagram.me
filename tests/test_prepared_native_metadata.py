"""Native publication metadata preserves tags and diagnostic byte order."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from riverfahrplan.native_model import read_retained_native_publication
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.publication_file_rust import _read
from riverfahrplan.prepared_metadata import read
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.metadata import collect_osm_metadata
from riverfahrplan.qa import collect_osm_qa_findings
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import data, boundary, build, artifacts


@contextmanager
def prepared(session, source, identity, root, osmium, *, workers=1):
    root.mkdir(parents=True, exist_ok=True)
    pbf = pbf_fixtures.make_pbf(source.to_overpass_json(), root/'input.pbf', osmium)
    region = RetainedRegionalIndex(OsmDataset(), session, [pbf], osmium, owns_dataset=True, native_preparation=True)
    try:
        full = region.export_records(region.select_for(identity))
        publication = dict(output_path=str(root/'records.jsonl'), metadata_output_path=str(root/'metadata.json'),
                           record_limit_bytes=session._response_limit)
        response = session.dataset_regional_model_batch(region.key, [dict(river_id=identity, save_as='model', publication=publication)],
            workers=workers, include_graph=True, prepare_qa=True, prepare_publication=True, prepare_metadata=True)
        assert response['schema_version'] == 123
        row = response['jobs'][0]; assert row['status'] == 'ok', row
        compact = _read(Path(publication['output_path']), row['publication'], 'model', session._response_limit)
        graph, model = read_retained_native_publication(session, 'model', identity)
        yield region, full, compact, graph, model, row, {'path':Path(publication['metadata_output_path']), 'ack':row['metadata']}
    finally:
        session.drop('model'); region.close()


@pytest.mark.parametrize('workers', [1, 2])
@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
def test_native_metadata_matches_independent_reference_bytes(name, filename, identity, old, workers, worker, osmium, tmp_path, monkeypatch):
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with prepared(session, reference.load_case(filename, old), identity, tmp_path, osmium, workers=workers) as (_, full, compact, graph, model, row, value):
            expected = {**model.metadata,
                'osm_objects':collect_osm_metadata(full, model, graph.main_way_ids, backend='compare', rust_command=session, retained_model_key='model'),
                'qa_findings':[f.as_dict() for f in collect_osm_qa_findings(full, graph, model, backend='compare', rust_command=session,
                    retained_model_key='model', prepared_qa=row['qa'])]}
            def forbidden(*args, **kwargs): raise AssertionError('prepared metadata used the legacy plan RPC')
            monkeypatch.setattr(session, 'model_metadata_plan', forbidden)
            actual, findings = read(value, compact, identity, 'model', session, row['qa'])
            assert actual == expected and [f.as_dict() for f in findings] == expected['qa_findings']
            assert value['path'].read_bytes() == json.dumps(expected, ensure_ascii=False, separators=(',', ':')).encode()
        assert session.stats() == before


@pytest.mark.parametrize('workers', [1, 2])
def test_complete_publication_cache_hits_and_cleanup_without_python_metadata_join(workers, worker, osmium, tmp_path, monkeypatch):
    source = data()
    for way in source.ways.values(): way.tags = {'z:last':'ü', **way.tags, 'a:first':'ß'}
    path = pbf_fixtures.make_pbf(source.to_overpass_json(), tmp_path/'input.pbf', osmium)
    opts = dict(structural_qa_backend='rust', native_region_pbf_paths=[path], osmium_command=osmium,
                boundary_dataset=boundary(), native_model_batch_size=2, native_model_workers=workers, standalone_svg=True)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with monkeypatch.context() as patch:
            patch.setattr(RetainedRegionalIndex, '_prepared_batch_metadata', False)
            old = build(None, tmp_path/'old', session, retained=True, **opts)
        def forbidden(*args, **kwargs): raise AssertionError('legacy Python metadata or QA-model adapter used')
        from riverfahrplan import pipeline
        monkeypatch.setattr(session, 'model_metadata_plan', forbidden)
        monkeypatch.setattr(pipeline, 'collect_osm_metadata', forbidden)
        monkeypatch.setattr(pipeline, 'collect_osm_qa_findings', forbidden)
        new = build(None, tmp_path/'new', session, retained=True, **opts)
        assert new['summary']['failed_rivers'] == old['summary']['failed_rivers'] == 0
        assert new['summary'] == old['summary'] and new['qa'] == old['qa']
        assert artifacts(tmp_path/'new') == artifacts(tmp_path/'old')
        states = lambda root: {p.parent.name:json.loads(p.read_text()) for p in root.rglob('.render-state.json')}
        assert states(tmp_path/'new') == states(tmp_path/'old')
        warm = build(None, tmp_path/'new', session, retained=True, incremental=True, **opts)
        assert warm['summary']['reused_rivers'] == 2 and session.stats() == before


@pytest.mark.parametrize('fault', ['key','hash','bytes','identity','schema','path','missing','tags','tag_order','roles','diagnostic','qa','json'])
def test_bad_metadata_handoff_rejects_without_fallback(fault, worker, osmium, tmp_path, monkeypatch):
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep':True}); before = session.stats()
        with prepared(session, reference.load_case('simple_river.json'), 'QTEST', tmp_path, osmium) as (_, _, compact, _, _, row, original):
            value = deepcopy(original); ack = value['ack']
            if fault == 'key': ack['key'] = 'other'
            elif fault == 'hash': ack['sha256'] = '0'*64
            elif fault == 'bytes': ack['bytes'] += 1
            elif fault == 'identity': ack['river_id'] = 'QOTHER'
            elif fault == 'schema': ack['schema_version'] = True
            elif fault == 'path': ack['output_path'] = str(tmp_path/'other')
            elif fault == 'missing': value['path'].unlink()
            else:
                metadata = json.loads(value['path'].read_text())
                if fault == 'tags': metadata['osm_objects'][0]['tags']['wrong'] = 'x'
                elif fault == 'tag_order':
                    obj = next(o for o in metadata['osm_objects'] if len(o['tags']) > 1)
                    obj['tags'] = dict(reversed(list(obj['tags'].items())))
                elif fault == 'roles': metadata['osm_objects'][0]['roles'] = ['wrong']
                elif fault == 'diagnostic': metadata['terminal_connection_diagnostics'] = [1]
                elif fault == 'qa': metadata['qa_findings'] = [{'wrong':True}]
                content = json.dumps(metadata, ensure_ascii=False, separators=(',', ':')).encode()
                if fault == 'json': content += b'\n'
                value['path'].write_bytes(content); ack.update(bytes=len(content), sha256=hashlib.sha256(content).hexdigest())
            def forbidden(*args, **kwargs): raise AssertionError('bad metadata fell back to RPC')
            monkeypatch.setattr(session, 'model_metadata_plan', forbidden)
            with pytest.raises(ValueError): read(value, compact, 'QTEST', 'model', session, row['qa'])
        assert session.stats() == before and session.get('caller') == {'keep':True}


@pytest.mark.parametrize('workers', [1, 2])
@pytest.mark.parametrize('fault', ['existing', 'limit', 'file', 'option', 'publication', 'qa', 'graph'])
def test_native_metadata_contract_and_failures_clean_owned_files(workers, fault, worker, osmium, tmp_path):
    with RustWorkerSession(worker) as session:
        with prepared(session, reference.load_case('simple_river.json'), 'QTEST', tmp_path/'initial', osmium) as (region, _, _, _, _, _, original):
            before = session.stats(); metadata = tmp_path/'new.metadata.json'; records = tmp_path/'new.jsonl'
            if fault == 'existing': metadata.write_bytes(b'previous')
            publication = dict(output_path=str(records), metadata_output_path=str(metadata), record_limit_bytes=session._response_limit)
            if fault == 'limit': publication['record_limit_bytes'] = original['ack']['bytes']-1
            if fault == 'file': publication.pop('metadata_output_path')
            args = dict(include_graph=fault!='graph', workers=workers, prepare_qa=fault!='qa',
                        prepare_publication=fault!='publication', prepare_metadata=fault!='option')
            jobs = [dict(river_id='QTEST', save_as='other', publication=publication)]
            if fault in {'existing', 'limit'}:
                row = session.dataset_regional_model_batch(region.key, jobs, **args)['jobs'][0]
                assert row['status'] == 'error' and not records.exists()
                if fault == 'limit': assert row['error']['phase'] == 'metadata'
            else:
                with pytest.raises(ValueError): session.dataset_regional_model_batch(region.key, jobs, **args)
            assert session.stats() == before
            assert metadata.read_bytes() == b'previous' if fault == 'existing' else not metadata.exists()


def test_prepared_pipeline_compare_preserves_all_public_bytes(worker, osmium, tmp_path):
    from riverfahrplan.pipeline import process
    with RustWorkerSession(worker) as session:
        with prepared(session, reference.load_case('muehlengraben_terminal_and_lake.json'), 'Q89992007', tmp_path/'input', osmium) as (_, full, _, _, _, row, value):
            options = dict(model_backend='native', rust_command=session, native_model_key='model', prepared_qa=row['qa'],
                           metadata_backend='compare', qa_backend='compare', model_json_backend='compare', geojson_backend='compare')
            old = tmp_path/'old'; old.mkdir(); new = tmp_path/'new'; new.mkdir()
            process('Q89992007', full, old/'river.json', old/'river.svg', geojson_path=old/'river.geojson', **options)
            process('Q89992007', full, new/'river.json', new/'river.svg', geojson_path=new/'river.geojson', prepared_metadata=value, **options)
            assert {p.name:p.read_bytes() for p in old.iterdir()} == {p.name:p.read_bytes() for p in new.iterdir()}


def test_bad_first_metadata_does_not_strand_later_models_and_can_retry(worker, osmium, tmp_path, monkeypatch):
    path = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path/'input.pbf', osmium)
    options = dict(structural_qa_backend='rust', native_region_pbf_paths=[path], osmium_command=osmium,
                   boundary_dataset=boundary(), native_model_batch_size=2, native_model_workers=2)
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep':True}); before = session.stats(); original = session.dataset_regional_model_batch
        paths = []
        def bad(*args, **kwargs):
            response = original(*args, **kwargs)
            for row in response['jobs']:
                if row['status']=='ok': paths.append(Path(row['metadata']['output_path']))
            response['jobs'][0]['metadata']['sha256'] = '0'*64
            return response
        with monkeypatch.context() as patch:
            patch.setattr(session, 'dataset_regional_model_batch', bad)
            result = build(None, tmp_path/'site', session, retained=True, **options)
        assert result['summary']['failed_rivers'] == 1
        assert session.stats() == before and session.get('caller') == {'keep':True}
        assert paths and not any(p.exists() for p in paths)
        retry = build(None, tmp_path/'site', session, retained=True, **options)
        assert retry['summary']['failed_rivers'] == 0 and session.stats() == before
