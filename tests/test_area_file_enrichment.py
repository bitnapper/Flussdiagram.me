"""Held GEOS queries and file publication share one bounded native operation."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from riverfahrplan.areas import AreaIndex
from riverfahrplan.area_file_rust import enrich_area_file
from riverfahrplan.worker_session import RustWorkerSession
from test_areas_rust import worker, data, CASES
from test_area_file_rust import model
from test_retained_area_index import threads


def encoded(source, index, nodes):
    expected = deepcopy(source)
    expected.setdefault('metadata', {})['traversed_areas'] = index.intersect(source['main_path'], nodes)
    for branch in expected.get('branches', []):
        branch['junction_areas'] = index.containing_point(branch.get('junction_lon'), branch.get('junction_lat'))
    return json.dumps(expected, ensure_ascii=False, separators=(',', ':')).encode()


@pytest.mark.parametrize('case', CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_native_file_matches_python_without_metadata_rpc(case, backend, worker, tmp_path, monkeypatch):
    dataset = data(case); source = model(); source['main_path'] = [1, 7, 3]
    source['branches'] += [{'junction_lon': x, 'junction_lat': y} for x, y in [(0,.5),(.5,.5),(3,3)]]
    path = tmp_path/'river.json'; path.write_text(json.dumps(source))
    expected = encoded(source, AreaIndex(dataset), dataset.nodes)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with AreaIndex(dataset, backend=backend, rust_command=session) as index:
            operations = []; operation = session.operation
            def record(packet, **kw): operations.append(deepcopy(packet)); return operation(packet, **kw)
            monkeypatch.setattr(session, 'operation', record)
            if backend == 'rust':
                text, binary = Path.read_text, Path.read_bytes
                def guarded_text(self, *args, **kw):
                    if self.name == 'river.json': raise AssertionError('complete Python file read')
                    return text(self, *args, **kw)
                def guarded_binary(self, *args, **kw):
                    if self.name == 'river.json': raise AssertionError('complete Python file read')
                    return binary(self, *args, **kw)
                monkeypatch.setattr(Path, 'read_text', guarded_text)
                monkeypatch.setattr(Path, 'read_bytes', guarded_binary)
            enrich_area_file(path, 'Q1', index, dataset.nodes, backend=backend, rust_command=session)
            assert [p['op'] for p in operations] == ['call', 'area_file_enrich']
            packet = operations[-1]
            assert packet['schema_version'] == packet['request']['schema_version'] == 105
            assert 'areas_json' not in packet['request'] and 'branch_coordinates' not in packet['request']
            assert len(threads(session)) == 1
        assert session.stats() == before and not threads(session)
    with path.open('rb') as stream: assert stream.read() == expected
    assert not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('count', [0, 1023, 1024, 2048])
@pytest.mark.parametrize('identity', ['Q1', 'R2', 'W3'])
def test_chunks_identities_and_missing_nodes(count, identity, worker, tmp_path):
    dataset = data('hole'); source = model(identity); source['main_path'] = [2**1000]
    source['branches'] = [{'junction_lon':.5, 'junction_lat':.5} for _ in range(count)]
    path = tmp_path/'river.json'; path.write_text(json.dumps(source))
    with RustWorkerSession(worker) as session:
        with AreaIndex(dataset, backend='rust', rust_command=session) as index:
            enrich_area_file(path, identity, index, {}, rust_command=session)
    assert path.read_bytes() == encoded(source, AreaIndex(dataset), {})


@pytest.mark.parametrize('mutation', ['name', 'extra', 'order', 'numeric_type'])
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_public_metadata_mutations_use_existing_adapter(mutation, backend, worker, tmp_path, monkeypatch):
    dataset = data('way'); source = model(); path = tmp_path/'river.json'; path.write_text(json.dumps(source))
    with RustWorkerSession(worker) as session:
        with AreaIndex(dataset, backend=backend, rust_command=session) as index:
            record = index.areas[0]
            if mutation == 'name': record['name'] = 'Neu 🦖'
            elif mutation == 'extra': record['custom'] = [1,2]
            elif mutation == 'numeric_type': record['osm_id'] = float(record['osm_id'])
            else: record['name'] = record.pop('name')
            expected = encoded(source, index, dataset.nodes)
            def forbidden(*a, **kw): raise AssertionError('mutated metadata sent to native file path')
            monkeypatch.setattr(session, 'area_file_enrich', forbidden)
            enrich_area_file(path, 'Q1', index, dataset.nodes, backend=backend, rust_command=session)
    assert path.read_bytes() == expected


@pytest.mark.parametrize('failure', ['schema','bool','extra','identity','path','bytes','zero','hash','content','missing','compare'])
def test_bad_ack_is_atomic(failure, worker, tmp_path, monkeypatch):
    dataset=data('hole'); path=tmp_path/'river.json'; path.write_text(json.dumps(model())); previous=path.read_bytes()
    with RustWorkerSession(worker) as session:
        with AreaIndex(dataset,backend='compare',rust_command=session) as index:
            enrich=session.area_file_enrich; before=session.stats()
            def corrupt(key, request):
                value=enrich(key,request); staged=Path(request['output_path'])
                if failure=='schema': value['schema_version']=100
                elif failure=='bool': value['schema_version']=True
                elif failure=='extra': value['extra']=None
                elif failure=='identity': value['river_id']='Q2'
                elif failure=='path': value['output_path']=str(path)
                elif failure=='bytes': value['bytes']+=1
                elif failure=='zero': value['bytes']=0
                elif failure=='hash': value['sha256']='0'*64
                elif failure=='missing': staged.unlink()
                else:
                    content=staged.read_bytes().replace(b'Stra',b'Xtra'); staged.write_bytes(content)
                    if failure=='compare': value['sha256']=hashlib.sha256(content).hexdigest()
                return value
            monkeypatch.setattr(session,'area_file_enrich',corrupt)
            with pytest.raises(ValueError): enrich_area_file(path,'Q1',index,dataset.nodes,backend='compare',rust_command=session)
            assert session.stats()==before and index.containing_point(.5,.5)
    assert path.read_bytes()==previous and not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('failure', ['outer','inner','foreign','identity','hash','limit','output_limit','same_path','extra',
                                     'main_bool','main_length','branches','branch','point_bool','point_string','point_huge','metadata'])
def test_native_errors_preserve_index_and_files(failure, worker, tmp_path):
    dataset=data('way'); source=model(); path=tmp_path/'river.json'; output=tmp_path/'staged.json'
    output.write_bytes(b'keep')
    if failure=='branches': source['branches']=None
    elif failure=='branch': source['branches']=[None]
    elif failure.startswith('point_'):
        source['branches'][0]['junction_lon']={'point_bool':True,'point_string':'1','point_huge':10**400}[failure]
    elif failure=='metadata': source['metadata']=None
    path.write_text(json.dumps(source)); previous=path.read_bytes()
    request={'schema_version':105,'river_id':'Q1','input_path':str(path),'output_path':str(output),
             'input_limit_bytes':len(previous)+10,'input_sha256':hashlib.sha256(previous).hexdigest(),
             'main_coordinates':[[0.,0.],[1.,1.]]}
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True})
        with AreaIndex(dataset,backend='rust',rust_command=session) as index:
            packet={'op':'area_file_enrich','schema_version':105,'key':index._key,'request':request}
            if failure=='outer': packet['schema_version']=104
            elif failure=='inner': request['schema_version']=104
            elif failure=='foreign': packet['key']='caller'
            elif failure=='identity': request['river_id']='Q2'
            elif failure=='hash': request['input_sha256']='0'*64
            elif failure=='limit': request['input_limit_bytes']=2
            elif failure=='same_path': request['output_path']=str(path)
            elif failure=='extra': request['areas_json']='{}'
            elif failure=='main_bool': request['main_coordinates']=[[True,0]]
            elif failure=='main_length': request['main_coordinates']=[[0]]
            before=session.stats()
            with pytest.raises(ValueError): session.operation(packet)
            assert session.stats()==before and len(threads(session))==1
            assert index.containing_point(.5,.5) and session.get('caller')=={'keep':True}
    assert path.read_bytes()==previous and output.read_bytes()==b'keep'


def test_source_change_after_view_is_rejected(worker, tmp_path, monkeypatch):
    dataset=data('way'); path=tmp_path/'river.json'; path.write_text(json.dumps(model()))
    changed=b'{"wikidata_id":"Q1","main_path":[]}'
    with RustWorkerSession(worker) as session:
        with AreaIndex(dataset,backend='rust',rust_command=session) as index:
            enrich=session.area_file_enrich
            def changing(key, request): path.write_bytes(changed); return enrich(key, request)
            monkeypatch.setattr(session,'area_file_enrich',changing)
            with pytest.raises(ValueError,match='changed after view'):
                enrich_area_file(path,'Q1',index,dataset.nodes,rust_command=session)
    assert path.read_bytes()==changed and not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('mismatch', [False, True])
def test_compare_index_keeps_geometry_checks_with_rust_file_backend(mismatch, worker, tmp_path, monkeypatch):
    dataset=data('way'); source=model(); path=tmp_path/'river.json'; path.write_text(json.dumps(source)); previous=path.read_bytes()
    expected=encoded(source, AreaIndex(dataset), dataset.nodes)
    with RustWorkerSession(worker) as session:
        with AreaIndex(dataset,backend='compare',rust_command=session) as index:
            def forbidden(*a, **kw): raise AssertionError('mixed compare settings bypassed geometry validation')
            monkeypatch.setattr(session,'area_file_enrich',forbidden)
            if mismatch:
                monkeypatch.setattr(index.reference,'intersect',lambda *a: ['wrong'])
                with pytest.raises(ValueError,match='area batch mismatch'):
                    enrich_area_file(path,'Q1',index,dataset.nodes,rust_command=session)
            else:
                enrich_area_file(path,'Q1',index,dataset.nodes,rust_command=session)
    assert path.read_bytes()==(previous if mismatch else expected)
    assert not list(tmp_path.glob('.riverfahrplan-*'))
