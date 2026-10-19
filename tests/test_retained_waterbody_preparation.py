"""Standing-water plans from an immutable source preserve the adapter contract."""
from copy import deepcopy
import json

import pytest

from riverfahrplan import connected_waterbodies as water
from riverfahrplan import connected_waterbodies_rust as native
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.worker_session import RustWorkerSession
from test_connected_waterbodies_rust import CASES, data
from test_graph_rust import worker
from test_waterbody_preparation_scope import add_unrelated_objects


@pytest.mark.parametrize('case', [case for case in CASES if case != 'nonfinite'])
def test_retained_plan_matches_both_references_without_record_transfer(case, worker, monkeypatch):
    dataset, ids = data(case)
    add_unrelated_objects(dataset)
    catalogue = build_catalogue(dataset, ids)
    expected = water.prepare_waterbodies_python(dataset, catalogue, ids)
    before = deepcopy(dataset)
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        session.put('caller', {'keep': True})
        stats = session.stats()
        legacy = native.prepare(dataset, catalogue, ids, backend='compare', rust_command=session,
                                reference=lambda: expected)
        operations = []
        operation = session.operation
        def capture(packet, **kw):
            operations.append(deepcopy(packet))
            return operation(packet, **kw)
        monkeypatch.setattr(session, 'operation', capture)
        def forbidden(*a, **kw):
            raise AssertionError('Python OSM input assembled')
        monkeypatch.setattr(native, '_preparation_dataset', forbidden)
        actual = native.prepare(dataset, catalogue, ids, backend='rust', rust_command=session,
                                reference=forbidden, native_dataset_key='region')
        assert len(operations) == 1
        assert operations[0]['op'] == 'dataset_waterbody_prepare'
        assert not {'nodes', 'ways', 'relations', 'files'} & operations[0]['request'].keys()
        assert json.dumps(actual, ensure_ascii=False) == json.dumps(legacy, ensure_ascii=False)
        assert session.stats() == stats
        assert session.get('caller') == {'keep': True}
    assert dataset == before


@pytest.mark.parametrize('identity', ['Q1', 'R777', 'W888'])
def test_native_plan_keeps_public_identity_and_tag_order(identity, worker):
    dataset, _ = data('base')
    catalogue = build_catalogue(dataset, {'Q1'})
    catalogue['features'][0]['properties']['river_id'] = identity
    expected = water.prepare_waterbodies_python(dataset, catalogue, {identity})
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        actual = native.prepare(dataset, catalogue, {identity}, backend='rust', rust_command=session,
                                reference=None, native_dataset_key='region')
    assert json.dumps(actual, ensure_ascii=False) == json.dumps(expected, ensure_ascii=False)
    tags = actual['records'][0]['model']['metadata']['osm_objects'][0]['tags']
    assert list(tags) == list(dataset.ways[20].tags)


@pytest.mark.parametrize('failure', ['outer_schema', 'inner_schema', 'missing', 'foreign', 'mode',
    'extra', 'nodes', 'bbox', 'bbox_type', 'way_id', 'geos', 'geodesy', 'sum_mode', 'catalogue'])
def test_semantic_failures_preserve_source_and_session(failure, worker):
    dataset, ids = data('base')
    catalogue = build_catalogue(dataset, ids)
    request = native._request('prepare')
    request.update(schema_version=109, catalogue=catalogue, successful_ids=sorted(ids),
                   geodesic_runtime=native.geodesic_runtime_contract(), sum_mode='plain')
    packet = {'op': 'dataset_waterbody_prepare', 'schema_version': 109, 'key': 'region',
              'request': request}
    if failure == 'outer_schema': packet['schema_version'] = 108
    elif failure == 'inner_schema': request['schema_version'] = 108
    elif failure == 'missing': packet['key'] = 'missing'
    elif failure == 'foreign': packet['key'] = 'caller'
    elif failure == 'mode': request['mode'] = 'ports'
    elif failure == 'extra': request['extra'] = None
    elif failure == 'nodes': request['nodes'] = []
    elif failure == 'bbox': catalogue['features'][0]['bbox'] = [2, 0, 1, 1]
    elif failure == 'bbox_type': catalogue['features'][0]['bbox'] = [True, 0, 1, 1]
    elif failure == 'way_id': catalogue['features'][0]['properties']['osm_way_ids'] = [True]
    elif failure == 'geos': request['geos_library'] = '/missing/geos.so'
    elif failure == 'geodesy': request['geodesic_runtime']['library'] = '/missing/proj.so'
    elif failure == 'sum_mode': request['sum_mode'] = 'unknown'
    elif failure == 'catalogue': request['catalogue'] = {}
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        session.put('caller', {'keep': True})
        before = session.stats()
        with pytest.raises(ValueError):
            session.operation(packet)
        assert session.stats() == before
        assert session.get('caller') == {'keep': True}
        actual = native.prepare(dataset, build_catalogue(dataset, ids), ids, backend='rust',
                                rust_command=session, reference=None, native_dataset_key='region')
        assert len(actual['records']) == 1


@pytest.mark.parametrize('failure', ['schema', 'key', 'extra', 'plan', 'tags', 'geometry', 'object_type', 'connection_id'])
def test_corrupt_plan_is_rejected_before_publication(failure, worker, monkeypatch):
    dataset, ids = data('base')
    catalogue = build_catalogue(dataset, ids)
    original = deepcopy(catalogue)
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        before = session.stats()
        prepare = session.dataset_waterbody_prepare
        def broken(*a, **kw):
            value = prepare(*a, **kw)
            if failure == 'schema': value['schema_version'] = True
            elif failure == 'key': value['key'] = 'foreign'
            elif failure == 'extra': value['extra'] = None
            elif failure == 'plan': value['plan'] = {}
            elif failure == 'tags': value['plan']['records'][0]['model']['metadata']['osm_objects'][0]['tags'] = {}
            elif failure == 'geometry': value['plan']['records'][0]['feature']['geometry']['type'] = 'Point'
            elif failure == 'object_type': value['plan']['records'][0]['model']['metadata']['osm_objects'][0]['object_type'] = []
            elif failure == 'connection_id': value['plan']['records'][0]['model']['connections'][0]['river_id'] = []
            return value
        monkeypatch.setattr(session, 'dataset_waterbody_prepare', broken)
        with pytest.raises(ValueError):
            native.prepare(dataset, catalogue, ids, backend='rust', rust_command=session,
                           reference=None, native_dataset_key='region')
        assert session.stats() == before
    assert catalogue == original


@pytest.mark.parametrize('backend', ['python', 'compare'])
def test_retained_key_requires_strict_native_selection(backend, worker):
    dataset, ids = data('base')
    with RustWorkerSession(worker) as session:
        with pytest.raises(ValueError, match='caller-owned session'):
            native.prepare(dataset, build_catalogue(dataset, ids), ids, backend=backend,
                           rust_command=session, reference=None, native_dataset_key='region')


def test_retained_key_requires_existing_session(worker):
    dataset, ids = data('base')
    with pytest.raises(ValueError, match='caller-owned session'):
        native.prepare(dataset, build_catalogue(dataset, ids), ids, backend='rust',
                       rust_command=worker, reference=None, native_dataset_key='region')
