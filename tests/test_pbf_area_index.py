"""Native boundary imports preserve filtered Python source semantics and ownership."""
import sys
from copy import deepcopy
import pytest
from riverfahrplan.areas import AreaIndex
from riverfahrplan.areas_rust import NativeAreaIndex
from riverfahrplan.osm import OsmDataset, OsmNode
from riverfahrplan.pbf import load_pbf_dataset, BOUNDARY_FILTER_EXPRESSIONS
from riverfahrplan.passage_polygons import geos_runtime
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_areas_rust import data
from test_retained_area_index import threads

CASES = ['way', 'relation', 'hole', 'missing_inner', 'missing_outer', 'missing_node',
         'nested', 'node_member', 'unknown_role', 'empty_role', 'duplicate', 'fragments',
         'open', 'bowtie', 'same_id', 'admin', 'level2', 'level4', 'missing_level', 'empty_level', 'sort']

@pytest.mark.parametrize('case', CASES)
def test_pbf_snapshot_and_queries(case, worker, osmium, tmp_path, monkeypatch):
    source = pbf_fixtures.make_pbf(data(case).to_overpass_json(), tmp_path/'source.pbf', osmium)
    expected = AreaIndex(load_pbf_dataset(source, osmium, BOUNDARY_FILTER_EXPRESSIONS))
    with RustWorkerSession(worker) as session:
        before = session.stats(); packets = []; operation = session.operation
        def record(packet, **kw): packets.append(deepcopy(packet)); return operation(packet, **kw)
        monkeypatch.setattr(session, 'operation', record)
        with NativeAreaIndex.from_pbf([source], osmium_command=osmium, rust_command=session) as index:
            assert index.request is None and index.areas == expected.areas
            assert len(threads(session)) == 1
            source.unlink()  # Queries must use the held geometry, never reread input.
            for point in [(.5,.5), (0,.5), (1,1), (.7,1), (2,2), (3,3), (None,1)]:
                assert index.containing_point(*point) == expected.containing_point(*point)
            for coords in [[(-1,.5),(3,.5)], [(.8,1),(1.2,1)], [], [(0,0)], [(0,0),(0,0)]]:
                nodes = {i: OsmNode(i,*p) for i,p in enumerate(coords)}
                assert index.intersect(list(nodes),nodes) == expected.intersect(list(nodes),nodes)
        assert session.stats() == before and not threads(session)
        creates = [p for p in packets if p['op']=='area_index_pbf']
        assert len(creates)==1 and creates[0]['schema_version']==103
        assert set(creates[0]['request'])=={'paths','osmium_command','geos_library','geos_version'}
        assert not any(p['op']=='area_index' for p in packets)

@pytest.mark.parametrize('reverse', [False, True])
def test_overlapping_extracts(reverse, worker, osmium, tmp_path):
    a=data('hole'); b=data('sort')
    b.relations[20].tags['name']='updated'; b.nodes[2].lon=2.5
    paths=[pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/f'{i}.pbf',osmium) for i,d in enumerate([a,b])]
    if reverse: paths.reverse()
    merged=OsmDataset()
    for path in paths: merged.merge_dataset(load_pbf_dataset(path,osmium,BOUNDARY_FILTER_EXPRESSIONS))
    expected=AreaIndex(merged)
    with RustWorkerSession(worker) as session:
        with NativeAreaIndex.from_pbf(paths,osmium_command=osmium,rust_command=session) as index:
            assert index.areas==expected.areas
            assert index.containing_point(1,1)==expected.containing_point(1,1)

@pytest.mark.parametrize('failure',['missing','empty','command','schema','extra','version','collision','budget'])
def test_failures_are_transactional(failure, worker, osmium, tmp_path):
    path=pbf_fixtures.make_pbf(data('hole').to_overpass_json(),tmp_path/'source.pbf',osmium)
    library,version=geos_runtime()
    request={'paths':[str(path)],'osmium_command':osmium,'geos_library':library,'geos_version':version}
    packet={'op':'area_index_pbf','schema_version':103,'key':'areas','request':request}
    if failure=='missing':request['paths']=[str(tmp_path/'absent')]
    if failure=='empty':request['paths']=[]
    if failure=='command':request['osmium_command']=str(tmp_path/'absent')
    if failure=='schema':packet['schema_version']=102
    if failure=='extra':request['nodes']=[]
    if failure=='version':request['geos_version']='bad'
    if failure=='collision':packet['key']='caller'
    with RustWorkerSession(worker,cache_limit_bytes=1024**2 if failure=='budget' else 256*1024**2) as session:
        session.put('caller',{'keep':True});before=session.stats()
        with pytest.raises(ValueError):session.operation(packet)
        assert session.stats()==before and not threads(session) and session.get('caller')=={'keep':True}

@pytest.mark.parametrize('failure',['schema','metadata','identity','duplicate','category'])
def test_invalid_manifest_drops_created_index(failure,worker,osmium,tmp_path,monkeypatch):
    path=pbf_fixtures.make_pbf(data('hole').to_overpass_json(),tmp_path/'source.pbf',osmium)
    with RustWorkerSession(worker) as session:
        before=session.stats();create=session.area_index_pbf
        def invalid(*a,**kw):
            value=create(*a,**kw)
            if failure=='schema':value['schema_version']=101
            elif failure=='metadata':value['result']['areas'][0]['name']=42
            elif failure=='identity':value['result']['areas'][0]['object_type']='node'
            elif failure=='duplicate':value['result']['areas']*=2
            elif failure=='category':value['result']['areas'][0]['category']='administrative'
            return value
        monkeypatch.setattr(session,'area_index_pbf',invalid)
        with pytest.raises(ValueError):NativeAreaIndex.from_pbf([path],osmium_command=osmium,rust_command=session)
        assert session.stats()==before and not threads(session)


def test_cli_native_skips_python_boundary_import(worker,osmium,tmp_path,monkeypatch):
    from riverfahrplan import regional
    captured={}
    def forbidden(*a,**kw):raise AssertionError('Python PBF import')
    def build(*a,**kw):
        captured.update(kw)
        return {'summary':{k:0 for k in ('newly_rendered_rivers','reused_rivers','failed_rivers','requested_rivers','catalogue_rivers')},'rivers':[]}
    monkeypatch.setattr(regional,'load_pbf_dataset',forbidden)
    monkeypatch.setattr(regional,'build_regional_site',build)
    monkeypatch.setattr(sys,'argv',['riverfahrplan-regional-build','--build-engine','python','--pbf-input',str(tmp_path/'source.pbf'),
                      '--output',str(tmp_path/'out'),'--model-backend','native','--regional-backend','native',
                      '--rust-command',worker])
    assert regional.main() == 0
    assert captured['boundary_dataset'] is None
    assert captured['native_area_pbf_paths']==[tmp_path/'source.pbf']


def test_complete_native_build_uses_pbf_boundaries(worker,osmium,tmp_path,monkeypatch):
    from test_native_regional_driver import data as rivers, boundary, build, artifacts
    from riverfahrplan.pbf import REGIONAL_FILTER_EXPRESSIONS
    from riverfahrplan import pbf, areas_rust
    source_data=rivers(); boundaries=boundary()
    objects=boundaries.to_overpass_json()
    for obj in objects['elements']:
        obj['id']+=900000
        if 'nodes' in obj:obj['nodes']=[n+900000 for n in obj['nodes']]
        for member in obj.get('members',[]):member['ref']=int(member['ref'])+900000
    source_data.merge_json(objects)
    source=pbf_fixtures.make_pbf(source_data.to_overpass_json(),tmp_path/'source.pbf',osmium)
    region=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    boundaries=load_pbf_dataset(source,osmium,BOUNDARY_FILTER_EXPRESSIONS)
    expected=build(region,tmp_path/'expected',worker,retained=True,boundary_dataset=boundaries,
                   structural_qa_backend='rust')
    assert expected['summary']['failed_rivers']==0
    def forbidden(*a,**kw):raise AssertionError('Python boundary geometry/source import')
    monkeypatch.setattr(pbf,'load_pbf_dataset',forbidden)
    monkeypatch.setattr(areas_rust.NativeAreaIndex,'__init__',forbidden)
    with RustWorkerSession(worker) as session:
        before=session.stats()
        actual=build(None,tmp_path/'actual',session,retained=True,
                     native_region_pbf_paths=[source],native_area_pbf_paths=[source],
                     osmium_command=osmium,structural_qa_backend='rust')
        assert actual['summary']['failed_rivers']==0
        assert session.stats()==before and not threads(session)
    assert artifacts(tmp_path/'actual')==artifacts(tmp_path/'expected')

@pytest.mark.parametrize('backend',['python','compare'])
def test_cli_explicit_reference_keeps_python_boundary_source(backend,worker,tmp_path,monkeypatch):
    from riverfahrplan import regional
    imports=[];options={}
    def load(path,command,expressions):imports.append(tuple(expressions));return OsmDataset()
    def build(*a,**kw):
        options.update(kw)
        return {'summary':{k:0 for k in ('newly_rendered_rivers','reused_rivers','failed_rivers','requested_rivers','catalogue_rivers')}}
    monkeypatch.setattr(regional,'load_pbf_dataset',load)
    monkeypatch.setattr(regional,'build_regional_site',build)
    monkeypatch.setattr(sys,'argv',['regional','--build-engine','python','--pbf-input',str(tmp_path/'input.pbf'),'--output',str(tmp_path/'out'),
        '--model-backend','native','--regional-backend','native','--rust-command',worker,'--areas-backend',backend])
    assert regional.main()==0
    assert imports==[BOUNDARY_FILTER_EXPRESSIONS]
    assert isinstance(options['boundary_dataset'],OsmDataset) and options['native_area_pbf_paths'] is None
