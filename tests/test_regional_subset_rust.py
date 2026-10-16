"""Ordered native regional selection, retained subsets and index lifecycle."""
from copy import deepcopy
import pytest
from riverfahrplan.regional import RegionalDatasetIndex
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.osm import OsmNode,OsmWay,OsmRelation
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.native_model import _restore
from test_graph_rust import worker,osmium,pbf_fixtures,reference
from test_subset_preparation import network
from test_bridge_regional import _dataset as bridge_data


def selection(data):
    return {'schema_version':1,'node_ids':list(data.nodes),'way_ids':list(data.ways),'relation_ids':list(data.relations)}


def compare(data,identities,worker,*,models=False):
    before=deepcopy(data.to_overpass_json());index=RegionalDatasetIndex(data)
    with RustWorkerSession(worker) as s:
        s.import_dataset('region',data)
        prepared=s.dataset_regional_index('region');stats=s.stats()
        assert s.dataset_regional_index('region')==prepared
        assert s.stats()==stats
        for identity in identities:
            expected=index.subset_for(identity)
            actual=s.dataset_regional_select('region',identity)
            assert actual==selection(expected),identity
            assert s.dataset_regional_select('region',identity)==actual
            retained=s.dataset_regional_subset('region',identity,save_as='river')
            assert retained['dataset_counts']=={'nodes':len(expected.nodes),'ways':len(expected.ways),'relations':len(expected.relations)}
            if models:
                ref=build_river_model(expected,build_graph(expected,identity),identity).as_dict()
                s.dataset_model_start('river',identity,save_as='model')
                for stage in ('features','connections','transfers','side_networks','branches','finalize'):
                    getattr(s,'dataset_model_'+stage)('river','model',save_as='model')
                assert _restore(s.get('model',pointer='/model')).as_dict()==ref
                s.drop('model')
            s.drop('river')
        assert s.stats()==stats
    assert data.to_overpass_json()==before


@pytest.mark.parametrize('name,filename,identity,old',reference.CASES)
def test_reference_selection_and_retained_models(name,filename,identity,old,worker):
    compare(reference.load_case(filename,old),[identity],worker,models=True)


@pytest.mark.parametrize('seed',range(30))
def test_generated_neighborhood_order(seed,worker):
    d=network(seed)
    # Include a remote area, crossing bridge, nested multipolygon, tagged
    # relation node and transfer extension beyond the normal hop limit.
    d.nodes[1000]=OsmNode(1000,9,50);d.nodes[1001]=OsmNode(1001,11,52)
    d.ways[1000]=OsmWay(1000,[1000,1001,99,1000],{'natural':'water'})
    d.ways[1001]=OsmWay(1001,[1000,1001],{'bridge':'yes','highway':'path'})
    d.ways[1002]=OsmWay(1002,[1000,1001],{'barrier':'dam'})
    d.relations[2000]=OsmRelation(2000,{'type':'multipolygon','water':'pond'},[{'type':'way','ref':1000,'role':'outer'},{'type':'relation','ref':2001,'role':''},{'type':'node','ref':1001,'role':''}])
    d.relations[2001]=OsmRelation(2001,{},[{'type':'relation','ref':2000,'role':''},{'type':'way','ref':99999,'role':''}])
    d.relations[3000]=OsmRelation(3000,{'type':'waterway','destination':'QREMOTE'},[{'type':'way','ref':2,'role':'side_stream'},{'type':'way','ref':1001,'role':''}])
    compare(d,['Q1','R3000','QABSENT'],worker)


def test_bridge_and_roles_and_way_only_identities(worker):
    d=bridge_data();compare(d,['QTEST'],worker,models=True)
    d=network(4)
    d.ways[1000]=OsmWay(1000,[1001,1002],{'name':'Same 🦕','waterway':'stream'})
    d.ways[1001]=OsmWay(1001,[1002,1003],{'name':'SAME 🦕','waterway':'stream'})
    d.ways[1002]=OsmWay(1002,[2000,2001],{'name':'Same 🦕','waterway':'stream'})
    d.relations[1000]=OsmRelation(1000,{'type':'waterway','wikidata':'Q1'},[{'type':'way','ref':1,'role':'side_stream'},{'type':'way','ref':2,'role':'main_stream'},{'type':'way','ref':3,'role':'tributary'}])
    compare(d,['Q1','W1000','W1002'],worker)


def test_colliding_large_id_orders(worker):
    d=network(17)
    nodes={n:n*65536+(1<<55)+7 for n in d.nodes};ways={w:w*2048+(1<<54)+9 for w in d.ways}
    d.nodes={nodes[n]:OsmNode(nodes[n],v.lon,v.lat,dict(v.tags)) for n,v in d.nodes.items()}
    d.ways={ways[w]:OsmWay(ways[w],[nodes[n] for n in v.node_ids],dict(v.tags)) for w,v in d.ways.items()}
    compare(d,['Q1'],worker)


def test_index_lifecycle_and_failed_requests_are_atomic(worker):
    d=network(3)
    with RustWorkerSession(worker) as s:
        s.import_dataset('region',d)
        before=s.stats()
        with pytest.raises(ValueError,match='not prepared'):s.dataset_regional_select('region','Q1')
        assert s.stats()==before
        s.dataset_regional_index('region');prepared=s.stats();selection_before=s.dataset_regional_select('region','Q1')
        for dest in ('region',''):
            with pytest.raises(ValueError):s.dataset_regional_subset('region','Q1',save_as=dest)
            assert s.stats()==prepared
        s.put('occupied',{'keep':True});before=s.stats()
        with pytest.raises(ValueError):s.dataset_regional_subset('region','Q1',save_as='occupied')
        assert s.stats()==before and s.get('occupied')=={'keep':True}
        s.drop('occupied');s.import_dataset('region',d)
        assert s.stats()['retained_regional_indices']==0
        with pytest.raises(ValueError,match='not prepared'):s.dataset_regional_select('region','Q1')
        s.dataset_regional_index('region');assert s.dataset_regional_select('region','Q1')==selection_before
        s.drop('region');assert s.stats()['retained_regional_index_estimated_bytes']==0
        assert s.stats()['retained_regional_indices']==0


def test_index_and_subset_limits_keep_source_and_target(worker):
    d=network(1)
    with RustWorkerSession(worker) as s:
        size=s.import_dataset('region',d)['estimated_bytes'];index=s.dataset_regional_index('region')['estimated_bytes']
    with RustWorkerSession(worker,cache_limit_bytes=size+index-1) as s:
        s.import_dataset('region',d);before=s.stats()
        with pytest.raises(ValueError,match='limit'):s.dataset_regional_index('region')
        assert s.stats()==before
    with RustWorkerSession(worker,cache_limit_bytes=size+index+1) as s:
        s.import_dataset('region',d);s.dataset_regional_index('region');before=s.stats()
        with pytest.raises(ValueError,match='limit'):s.dataset_regional_subset('region','Q1',save_as='river')
        assert s.stats()==before
        assert s.dataset_regional_select('region','Q1')==selection(RegionalDatasetIndex(d).subset_for('Q1'))

@pytest.mark.parametrize('seed',range(20))
def test_spatial_tree_orders_nested_members_and_missing_coordinates(seed,worker):
    import random
    rng=random.Random(seed);d=network(seed)
    for i in range(65):
        wid=(1<<40)+i*4096+17
        x=10+rng.uniform(-.0001,.0001);y=51+rng.uniform(-.0001,.0001)
        radius=rng.choice([0.,.00001,.0001,.001]);ns=[wid*4+j for j in range(4)]
        for n,(lon,lat) in zip(ns,[(x-radius,y-radius),(x+radius,y-radius),(x+radius,y+radius),(x-radius,y+radius)]):d.nodes[n]=OsmNode(n,lon,lat)
        tags={'natural':'water'} if i%3==0 else {'bridge':'yes','highway':'path'}
        d.ways[wid]=OsmWay(wid,ns+ns[:1] if i%3==0 else ns[:2],tags)
        if i%7==0:d.relations[wid+1000]=OsmRelation(wid+1000,{'type':'multipolygon','water':'pond'},[{'type':'way','ref':wid,'role':'outer'},{'type':'node','ref':ns[-1],'role':''}])
        if i%11==0:d.relations[wid+2000]=OsmRelation(wid+2000,{'waterway':'dam'},[{'type':'way','ref':wid,'role':''}])
        if i%13==0:d.nodes.pop(ns[0])
    compare(d,['Q1'],worker)


def test_pbf_import_uses_same_selection_and_source_order(worker,osmium,tmp_path):
    from riverfahrplan.pbf import load_pbf_dataset,REGIONAL_FILTER_EXPRESSIONS
    d=reference.load_case('multiway_side_stream.json')
    path=pbf_fixtures.make_pbf(d.to_overpass_json(),tmp_path/'region.pbf',osmium)
    expected=RegionalDatasetIndex(load_pbf_dataset(path,osmium,REGIONAL_FILTER_EXPRESSIONS)).subset_for('QTEST')
    with RustWorkerSession(worker) as s:
        s.import_pbf('region',[path],osmium_command=osmium);s.dataset_regional_index('region')
        assert s.dataset_regional_select('region','QTEST')==selection(expected)
