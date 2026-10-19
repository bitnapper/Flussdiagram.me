"""A tag-only source view validates native plans without Python coordinates."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from riverfahrplan import publication_file_rust as adapter
from riverfahrplan import connected_waterbodies_rust as water
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset, OsmRelation
from riverfahrplan.worker_session import RustWorkerSession
from test_connected_waterbodies_rust import CASES, data
from test_graph_rust import worker, osmium, pbf_fixtures
from test_native_waterbody_lifetime import build, public_files
from test_native_regional_driver import boundary
from test_retained_area_index import threads


def read(session, *, provenance_only=True, **kw):
    return adapter.read_publication_file(session, 'region', files=[], river_way_ids=[10],
        river_bounds=[[-180,-90,180,90]], preserve_tag_order=False,
        provenance_only=provenance_only, **kw)


@pytest.mark.parametrize('case', [c for c in CASES if c != 'nonfinite'])
def test_tag_projection_validates_identical_plan(case, worker):
    dataset, ids = data(case)
    catalogue = build_catalogue(dataset, ids)
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        before = session.stats()
        complete = read(session, provenance_only=False)
        projected = read(session)
        assert not projected.nodes
        assert all(not w.node_ids for w in projected.ways.values())
        assert all(not r.members for r in projected.relations.values())
        for name in ('ways', 'relations'):
            assert all(obj.tags == getattr(complete, name)[oid].tags
                       for oid, obj in getattr(projected, name).items())
        results = [water.prepare(view, catalogue, ids, backend='rust', rust_command=session,
                    reference=None, native_dataset_key='region') for view in (complete, projected)]
        assert json.dumps(results[0], ensure_ascii=False) == json.dumps(results[1], ensure_ascii=False)
        assert session.stats() == before


@pytest.mark.parametrize('count', [0, 1, 4096, 4097])
def test_projection_chunk_boundaries(count, worker, tmp_path):
    dataset = OsmDataset(relations={i: OsmRelation(i, {'natural':'water','type':'multipolygon'}, [])
                                   for i in reversed(range(count))})
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        actual = read(session)
        assert not actual.nodes and not actual.ways
        assert list(actual.relations) == list(dataset.relations)


@pytest.mark.parametrize('case', ['base','relation'])
def test_pbf_projection_retains_exact_tag_insertion_order(case, worker, osmium, tmp_path):
    dataset, ids = data(case)
    for name in ('ways','relations'):
        for obj in getattr(dataset, name).values():
            obj.tags = {'z':'first', **obj.tags, 'a':'Straße 🦖'}
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'source.pbf', osmium)
    catalogue = build_catalogue(dataset, ids)
    with RustWorkerSession(worker) as session:
        session.import_pbf('region', [source], osmium_command=osmium, preserve_tag_order=True)
        projection = adapter.read_publication_file(session, 'region', files=[], river_way_ids=[10],
            river_bounds=[[-180,-90,180,90]], preserve_tag_order=True, provenance_only=True)
        result = water.prepare(projection, catalogue, ids, backend='rust', rust_command=session,
            reference=None, native_dataset_key='region')
        for obj in result['records'][0]['model']['metadata']['osm_objects']:
            source_obj = getattr(dataset, {'way':'ways','relation':'relations'}[obj['object_type']])[obj['osm_id']]
            assert list(obj['tags'].items()) == list(source_obj.tags.items())


@pytest.mark.parametrize('failure', ['schema','bool','key','hash','coordinates','topology','tags',
                                   'tag_keys','extra','frame_schema','duplicate','missing','limit'])
def test_corrupt_projection_rejected_and_removed(failure, worker, tmp_path, monkeypatch):
    dataset, _ = data('grouped')
    paths = []
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        before = session.stats()
        method = session.dataset_publication_file
        if failure == 'limit':
            reader = adapter._read
            monkeypatch.setattr(adapter, '_read', lambda path, ack, key, limit, **kw:
                reader(path, ack, key, 2, **kw))
        def broken(*a, **kw):
            ack = method(*a, **kw)
            path = Path(ack['output_path']); paths.append(path)
            if failure == 'schema': ack['schema_version'] = 108
            elif failure == 'bool': ack['schema_version'] = True
            elif failure == 'key': ack['key'] = 'foreign'
            elif failure == 'hash': ack['sha256'] = '0'*64
            elif failure == 'coordinates': ack['counts']['node_ids'] = 1
            elif failure == 'missing': path.unlink()
            elif failure == 'limit': pass
            else:
                blocks = [json.loads(line) for line in path.read_bytes().splitlines()]
                frame = blocks[0]; obj = frame['records']['elements'][0]
                if failure == 'topology': obj['nodes'] = [1]
                elif failure == 'tags': obj['tags']['bad'] = 1
                elif failure == 'tag_keys': obj['tag_keys'] = ['wrong']
                elif failure == 'extra': obj['lon'] = 1
                elif failure == 'frame_schema': frame['schema_version'] = 108
                elif failure == 'duplicate': frame['records']['elements'][1]['id'] = obj['id']
                raw = b''.join(json.dumps(b).encode()+b'\n' for b in blocks)
                path.write_bytes(raw); ack['bytes'] = len(raw)
                ack['sha256'] = hashlib.sha256(raw).hexdigest()
            return ack
        monkeypatch.setattr(session, 'dataset_publication_file', broken)
        with pytest.raises(ValueError): read(session)
        assert session.stats() == before
    assert paths and not any(p.parent.exists() for p in paths)


@pytest.mark.parametrize('failure', ['model','outer','inner','existing','limit','order'])
def test_native_projection_errors_preserve_source(failure, worker, tmp_path):
    dataset, _ = data('base')
    out = tmp_path/'output.jsonl'
    request = {'schema_version':110,'files':[],'river_way_ids':[10],
        'river_bounds':[[-180,-90,180,90]],'input_limit_bytes':65536,
        'record_limit_bytes':65536,'output_path':str(out),'preserve_tag_order':False}
    packet = {'op':'dataset_publication_file','key':'region','schema_version':110,'request':request}
    if failure == 'model': request['files'] = [{'river_id':'Q1','input_path':'/missing/model.json'}]
    elif failure == 'outer': packet['schema_version'] = 108
    elif failure == 'inner': request['schema_version'] = 108
    elif failure == 'existing': out.write_bytes(b'keep')
    elif failure == 'limit': request['record_limit_bytes'] = 2
    elif failure == 'order': request['preserve_tag_order'] = True
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset); session.put('caller', {'keep':True})
        before = session.stats()
        with pytest.raises(ValueError): session.operation(packet)
        assert session.stats() == before and session.get('caller') == {'keep':True}
        assert read(session).ways
    assert out.read_bytes() == b'keep' if failure == 'existing' else not out.exists()


@pytest.mark.parametrize('areas', ['none','native','python','compare','rust'])
@pytest.mark.parametrize('batch', [0, 2])
def test_owned_build_projection_eligibility_and_byte_parity(areas, batch, worker, osmium, tmp_path, monkeypatch):
    dataset, _ = data('relation')
    dataset.relations[30].tags = {'z':'Straße 🦖', **dataset.relations[30].tags, 'a':'last'}
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'source.pbf', osmium)
    options = {'native_model_batch_size':batch, 'native_model_workers':2 if batch else 1}
    if areas == 'native':
        area_source = pbf_fixtures.make_pbf(boundary().to_overpass_json(), tmp_path/'areas.pbf', osmium)
        options.update(native_area_pbf_paths=[area_source], areas_backend='rust')
    elif areas != 'none': options.update(boundary_dataset=boundary(), areas_backend=areas)
    outputs = []
    publication = RetainedRegionalIndex.publication_dataset
    for projected in (False, True):
        with RustWorkerSession(worker) as session, monkeypatch.context() as patch:
            session.put('caller', {'keep':True}); before = session.stats(); packets = []
            method = session.operation
            def capture(packet, **kw):
                if packet['op'] == 'dataset_publication_file': packets.append(deepcopy(packet))
                return method(packet, **kw)
            patch.setattr(session, 'operation', capture)
            if not projected:
                def full(*a, **kw):
                    kw.pop('provenance_only', None)
                    return publication(*a, **kw)
                patch.setattr(RetainedRegionalIndex, 'publication_dataset', full)
            root = tmp_path/str(projected)
            report = build(source, root, session, osmium, **options)
            assert report['summary']['failed_rivers'] == 0
            expected = 110 if projected and areas in {'none','native'} else 108
            assert len(packets) == 1 and packets[0]['schema_version'] == expected
            if expected == 110: assert packets[0]['request']['files'] == []
            assert session.stats() == before and not threads(session)
        outputs.append(public_files(root))
    assert outputs[0] == outputs[1]
    model = json.loads((tmp_path/'True/waterbodies/R30/waterbody.json').read_text())
    assert list(model['metadata']['osm_objects'][0]['tags']) == list(dataset.relations[30].tags)


@pytest.mark.parametrize('areas', [False, True])
@pytest.mark.parametrize('failure', ['request','ack','topology'])
def test_owned_projection_failure_releases_source_and_area_index(areas, failure, worker, osmium, tmp_path, monkeypatch):
    dataset, _ = data('base')
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'source.pbf', osmium)
    options = {}
    if areas:
        area_source = pbf_fixtures.make_pbf(boundary().to_overpass_json(), tmp_path/'areas.pbf', osmium)
        options.update(native_area_pbf_paths=[area_source], areas_backend='rust')
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep':True}); before = session.stats()
        method = session.dataset_publication_file; paths = []
        def broken(*a, **kw):
            assert kw['provenance_only']
            if failure == 'request': raise ValueError('projection-request-failure')
            ack = method(*a, **kw); path = Path(ack['output_path']); paths.append(path)
            if failure == 'ack': ack['key'] = 'foreign'
            else:
                frame = json.loads(path.read_bytes().splitlines()[0])
                frame['records']['elements'][0]['nodes'] = [1]
                raw = json.dumps(frame).encode()+b'\n'
                path.write_bytes(raw); ack['bytes'] = len(raw)
                ack['sha256'] = hashlib.sha256(raw).hexdigest()
            return ack
        monkeypatch.setattr(session, 'dataset_publication_file', broken)
        root = tmp_path/'site'
        with pytest.raises(ValueError): build(source, root, session, osmium, **options)
        assert session.stats() == before and not threads(session)
        assert session.get('caller') == {'keep':True}
    assert not (root/'waterbodies').exists()
    assert not any(p.parent.exists() for p in paths)
