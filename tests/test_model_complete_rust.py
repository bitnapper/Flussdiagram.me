"""Full neutral RiverModel parity from retained PBF through finalization."""
import json
import pytest
from riverfahrplan import hydrology
from riverfahrplan.graph import build_graph
from riverfahrplan.model import RiverModel
from riverfahrplan.osm import OsmDataset,OsmNode,OsmWay,OsmRelation
from riverfahrplan.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker,osmium,pbf_fixtures,ROOT,reference
from test_canal_orientation_rust import data as canal_data,CASES as CANAL_CASES
from test_direct_branches_rust import data as direct_data,CASES as DIRECT_CASES
from test_side_point_events_rust import side_data
from test_transfer_donor_rust import full_dataset
from test_graph_hydrology import _source_formation_data


def compare(source,identity,worker,osmium,monkeypatch,identities=None):
    data=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    expected=hydrology.build_river_model(data,build_graph(data,identity),identity,way_river_ids=identities).as_dict()
    def forbidden(*a,**k):raise AssertionError('Python model/source/finalization algorithm called')
    for target in ['riverfahrplan.hydrology.build_river_model','riverfahrplan.sources.find_source_formation_python',
        'riverfahrplan.sources.describe_source_python','riverfahrplan.hydrology.terminal_diversion_donor_python',
        'riverfahrplan.model_finalize.plan_python','riverfahrplan.model_finalize.prune_branches_python',
        'riverfahrplan.model_finalize.donor_python','riverfahrplan.hydrology._find_source_continuation_python']:
        monkeypatch.setattr(target,forbidden)
    monkeypatch.setattr(hydrology.GEOD,'inv',forbidden)
    with RustWorkerSession(worker) as s:
        s.import_pbf('data',[source],osmium_command=osmium)
        s.dataset_model_start('data',identity,save_as='model')
        for stage in ['features','connections','transfers','side_networks','branches']:
            getattr(s,'dataset_model_'+stage)('data','model',save_as='model')
        before=s.get('model',pointer='/branches')
        result=s.dataset_model_finalize('data','model',save_as='final',way_river_ids=identities)
        assert set(result)=={'retained'}
        actual=s.get('final',pointer='/model')
        assert actual==expected
        assert RiverModel.from_dict(actual).as_dict()==expected
        assert s.get('model',pointer='/branches')==before
        with pytest.raises(ValueError,match='pointer'):s.get('model',pointer='/model')
        assert s.dataset_model_finalize('data','final',save_as='final',way_river_ids=identities)==result
        assert s.get('final',pointer='/model')==expected
    return actual


@pytest.mark.parametrize('name,filename,identity,old',reference.CASES)
def test_frozen_models(name,filename,identity,old,worker,osmium,tmp_path,monkeypatch):
    d=reference.load_case(filename,old)
    if name=='equal_paths':del d.ways[13]
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,identity,worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',CANAL_CASES)
def test_terminal_priorities(case,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(canal_data(case).to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'Q2',worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',[c for c in DIRECT_CASES if c not in {'lost_segment','foreign_membership','mouth_incomplete'}])
def test_direct_branch_finalization(case,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(direct_data(case).to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'Q1',worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',['base','reversed','same_name'])
def test_full_span_donor(case,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(full_dataset(case).to_overpass_json(),tmp_path/'input.pbf',osmium)
    actual=compare(source,'QMAIN',worker,osmium,monkeypatch)
    if case=='base':assert actual['source_donor']['osm_id']==900 and not actual['branches']


@pytest.mark.parametrize('case',['base','one','unnamed','target_name','folded','unicode','relation_identity','destination',
    'spring','hot_spring','named','waterbody','waterbody_spring','partial_identity','all_identity','empty_identity','null_identity'])
def test_source_formation_and_priorities(case,worker,osmium,tmp_path,monkeypatch):
    d=OsmDataset();d.merge_json(_source_formation_data())
    if case=='one':del d.ways[300]
    if case=='unnamed':d.ways[200].tags.pop('name');d.relations[901].tags.pop('name',None)
    if case=='target_name':d.ways[200].tags['name']='Oker';d.relations[901].tags['name']='Oker'
    if case=='folded':
        for wid,rid,name in [(200,901,'Straße'),(300,902,'STRASSE')]:
            d.ways[wid].tags['name']=name;d.relations[rid].tags['name']=name
    if case=='unicode':
        for wid,rid,name in [(200,901,'Ä'),(300,902,'A\u0308')]:
            d.ways[wid].tags['name']=name;d.relations[rid].tags['name']=name
    if case=='relation_identity':d.relations[901].tags['wikidata']='QOKER'
    if case=='destination':d.relations[901].tags['destination']='Oker'
    if case in {'spring','hot_spring','named','waterbody','waterbody_spring'}:
        del d.ways[300];del d.ways[200]
        d.nodes[2].tags={'natural':'hot_spring' if case=='hot_spring' else 'spring','name':'Quellname','spring:type':'artesian','wikidata':'QSPRING'}
        if case=='named':d.nodes[2].tags.pop('natural')
        if case in {'waterbody','waterbody_spring'}:
            for n,(x,y) in {500:(9.999,50.009),501:(10.001,50.009),502:(10.001,50.011),503:(9.999,50.011)}.items():d.nodes[n]=OsmNode(n,x,y)
            d.ways[500]=OsmWay(500,[500,501,502,503,500],{'natural':'water','water':'pond','name':'Quellteich'})
    identities=None
    if case in {'partial_identity','all_identity','empty_identity','null_identity'}:
        d.relations.pop(901);d.relations.pop(902)
        identities={200:{'empty_identity':'','null_identity':None}.get(case,'W200')}
        if case=='all_identity':identities[300]='W300'
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    actual=compare(source,'QOKER',worker,osmium,monkeypatch,identities)
    if case=='base':assert actual['source_kind']=='confluence' and len(actual['source_branches'])==2
    if case=='spring':assert actual['source']['kind']=='spring'
    if case=='waterbody':assert actual['source_kind']=='waterbody'


@pytest.mark.parametrize('mapping',[{}, {204:'W204',212:'W212'},{204:'',212:None}])
@pytest.mark.parametrize('fork',[False,True])
def test_side_features_and_identity_enrichment(mapping,fork,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(side_data(fork).to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QTEST',worker,osmium,monkeypatch,mapping)


@pytest.mark.parametrize('seed',range(20))
def test_generated_full_models(seed,worker,osmium,tmp_path,monkeypatch):
    from test_model_side_networks_rust import topology_data
    import random
    rng=random.Random(seed);d=topology_data('empty');nodes=[1,2,3,*range(10,16)]
    for n in nodes:d.nodes[n]=OsmNode(n,10+rng.random()*.01,51+rng.random()*.01)
    edges=[(a,b) for a in nodes for b in nodes if a!=b and rng.random()<.18]
    for wid,(a,b) in zip(rng.sample(range(1000,10000),len(edges)),edges):d.ways[wid]=OsmWay(wid,[a,b],{'waterway':'stream','name':'Side'})
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    compare(source,'QMAIN',worker,osmium,monkeypatch)


@pytest.mark.parametrize('case',['base','none','source_start','source_interior','source_repeated','pressure',
    'source_competitor','repeated_mouth','right_bank','collinear','missing_downstream','relation','relation_match',
    'relation_qid','relation_name','relation_numeric','empty_metadata','way_name_priority','way_kind_priority',
    'way_id_map','empty_id_map','no_wikidata','coastline','water_area','unknown_linear','unnamed','same_id','large_id'])
def test_directed_continuation_and_receiver(case,worker,osmium,tmp_path,monkeypatch):
    from test_endpoint_connections_rust import case_data
    d,_,_,_,mapping=case_data(case)
    if case=='large_id':
        # osmium's PBF index cannot address the kernel fixture's 2**60 ID.
        way=d.ways.pop(2**60);way.osm_id=9007199254740993;d.ways[way.osm_id]=way
    source=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'input.pbf',osmium)
    actual=compare(source,'QTEST',worker,osmium,monkeypatch,mapping)
    if case=='way_id_map':assert actual['source_donor']['river_id']=='WUP'


@pytest.mark.parametrize('failure',['replace','missing_dataset','missing_model','schema','collision','bad_state','missing_branches','identities','duplicate_identity','casefold','bad_point','bad_connections'])
def test_errors_preserve_existing_model(failure,worker,osmium,tmp_path):
    source=pbf_fixtures.make_pbf(side_data(True).to_overpass_json(),tmp_path/'input.pbf',osmium)
    with RustWorkerSession(worker) as s:
        s.import_pbf('data',[source],osmium_command=osmium)
        s.dataset_model_start('data','QTEST',save_as='prefix')
        for stage in ['features','connections','transfers','side_networks']:
            getattr(s,'dataset_model_'+stage)('data','prefix',save_as='prefix')
        s.dataset_model_branches('data','prefix',save_as='branches')
        s.dataset_model_finalize('data','branches',save_as='final')
        before=s.get('final',pointer='/model')
        if failure=='replace':s.import_pbf('data',[source],osmium_command=osmium)
        model='prefix' if failure=='missing_branches' else 'branches'
        if failure=='bad_state':s.put('bad',{'schema_version':1,'dataset_snapshot':s.get('branches',pointer='/dataset_snapshot')});model='bad'
        if failure in {'bad_point','bad_connections'}:
            state=s.get('branches')
            if failure=='bad_point':state['events'][0].pop('node_id')
            else:state['branches'][0]['connections']=None
            s.put('bad',state);model='bad'
        original=s.operation;captured=[]
        s.operation=lambda operation,**kwargs:captured.append(operation)
        s.dataset_model_finalize('data',model,save_as='final');s.operation=original
        operation=captured[0];config=operation['configuration']
        if failure=='missing_dataset':operation['key']='missing'
        if failure=='missing_model':operation['model_key']='missing'
        if failure=='collision':operation['save_as']='data'
        if failure=='schema':config['schema_version']=0
        if failure=='identities':config['way_river_ids']=[{'way_id':True,'river_id':'W1'}]
        if failure=='duplicate_identity':config['way_river_ids']=[{'way_id':204,'river_id':'W1'}]*2
        if failure=='casefold':config['casefold']={'ab':'x'}
        with pytest.raises(ValueError):s.operation(operation)
        assert s.get('final',pointer='/model')==before
