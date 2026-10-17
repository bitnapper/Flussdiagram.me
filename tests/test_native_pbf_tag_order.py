"""PBF key-order provenance survives imports, overlaps, subsets and limits."""
from copy import deepcopy
from types import SimpleNamespace
import pytest

from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference


def fixture():
    value = reference.load_case('simple_river.json').to_overpass_json()
    for obj in value['elements']:
        obj['tags'] = {'z-extra':'🦦 Straße', **obj.get('tags',{}), 'a-extra':'value'}
    return value


def imported(paths, osmium):
    dataset = OsmDataset()
    for path in paths:
        dataset.merge_dataset(load_pbf_dataset(path,osmium,REGIONAL_FILTER_EXPRESSIONS))
    return dataset


def exported(session, key, expected):
    region = object.__new__(RetainedRegionalIndex)
    region.session, region.key = session, key
    region.native_preparation, region.tag_orders = True, {}
    return region.export_records({'node_ids':list(expected.nodes),'way_ids':list(expected.ways),
                                  'relation_ids':list(expected.relations)})


def assert_order(actual, expected):
    assert actual.to_overpass_json() == expected.to_overpass_json()
    for name in ('nodes','ways','relations'):
        for oid, obj in getattr(expected,name).items():
            assert list(getattr(actual,name)[oid].tags.items()) == list(obj.tags.items())


@pytest.mark.parametrize('paths_order',[(0,), (0,1), (1,0)])
def test_pbf_records_keep_original_keys_and_later_extract_replaces(paths_order,worker,osmium,tmp_path):
    original = fixture()
    overlay = deepcopy(original)
    for obj in overlay['elements']:
        obj['tags'] = dict(sorted(obj['tags'].items()))
        if obj['type'] == 'node':obj['tags'] = {}
    paths = [pbf_fixtures.make_pbf(v,tmp_path/f'{i}.pbf',osmium) for i,v in enumerate([original,overlay])]
    paths = [paths[i] for i in paths_order]
    expected = imported(paths,osmium)
    with RustWorkerSession(worker) as session:
        session.import_pbf('source',paths,osmium_command=osmium,preserve_tag_order=True)
        before = session.stats()
        assert_order(exported(session,'source',expected),expected)
        legacy = session.dataset_records('source',node_ids=expected.nodes,way_ids=expected.ways,relation_ids=expected.relations)
        assert all('tag_keys' not in obj for obj in legacy['elements'])
        canonical = OsmDataset(); canonical.merge_json(legacy)
        assert canonical.to_overpass_json() == expected.to_overpass_json()
        assert session.stats() == before


def test_duplicate_nodes_and_ways_merge_within_pbf(worker,osmium,tmp_path):
    value = {'elements':[
        {'type':'node','id':1,'lon':10,'lat':51,'tags':{'z':'first'}},
        {'type':'node','id':1,'lon':10,'lat':51,'tags':{'a':'second'}},
        {'type':'node','id':2,'lon':10.01,'lat':51},
        {'type':'way','id':10,'nodes':[1,2],'tags':{'z':'first','waterway':'stream'}},
        {'type':'way','id':10,'nodes':[1,2],'tags':{'a':'second','waterway':'stream'}},
        {'type':'relation','id':20,'tags':{'type':'waterway','wikidata':'QTEST'},
         'members':[{'type':'way','ref':10,'role':''}]},
    ]}
    path = pbf_fixtures.make_pbf(value,tmp_path/'duplicates.pbf',osmium)
    expected = imported([path],osmium)
    assert expected.nodes[1].tags == {'z':'first','a':'second'}
    assert expected.ways[10].tags == {'z':'first','waterway':'stream','a':'second'}
    with RustWorkerSession(worker) as session:
        session.import_pbf('source',[path],osmium_command=osmium,preserve_tag_order=True)
        assert_order(exported(session,'source',expected),expected)


def test_retained_subset_carries_only_its_pbf_orders(worker,osmium,tmp_path):
    path = pbf_fixtures.make_pbf(fixture(),tmp_path/'input.pbf',osmium)
    expected = imported([path],osmium)
    with RustWorkerSession(worker) as session:
        session.import_pbf('source',[path],osmium_command=osmium,preserve_tag_order=True)
        session.dataset_regional_index('source')
        before = session.stats()
        selected = session.dataset_regional_select('source','QTEST')
        session.dataset_regional_subset('source','QTEST',save_as='river')
        subset = OsmDataset(**{name:{oid:getattr(expected,name)[oid] for oid in selected[field]}
            for name,field in [('nodes','node_ids'),('ways','way_ids'),('relations','relation_ids')]})
        assert_order(exported(session,'river',subset),subset)
        session.drop('river')
        assert session.stats() == before


def test_missing_provenance_is_an_explicit_read_only_error(worker,osmium,tmp_path):
    path = pbf_fixtures.make_pbf(fixture(),tmp_path/'input.pbf',osmium)
    with RustWorkerSession(worker) as session:
        session.import_pbf('source',[path],osmium_command=osmium)
        before = session.stats()
        with pytest.raises(ValueError,match='tag-key order unavailable'):
            session.dataset_records('source',node_ids=[1],preserve_tag_order=True)
        assert session.stats() == before
        assert session.dataset_records('source',node_ids=[1])['elements']


def test_order_storage_is_budgeted_and_rejected_replacement_preserves_source(worker,osmium,tmp_path):
    noncanonical = fixture()
    canonical = deepcopy(noncanonical)
    for obj in canonical['elements']:obj['tags'] = dict(sorted(obj['tags'].items()))
    paths = [pbf_fixtures.make_pbf(v,tmp_path/f'{i}.pbf',osmium) for i,v in enumerate([canonical,noncanonical])]
    with RustWorkerSession(worker) as session:
        session.import_pbf('source',[paths[0]],osmium_command=osmium,preserve_tag_order=True)
        canonical_bytes = session.stats()['retained_dataset_estimated_bytes']
        session.import_pbf('source',[paths[1]],osmium_command=osmium,preserve_tag_order=True)
        assert session.stats()['retained_dataset_estimated_bytes'] > canonical_bytes
    expected = imported([paths[0]],osmium)
    with RustWorkerSession(worker,cache_limit_bytes=canonical_bytes) as session:
        session.import_pbf('source',[paths[0]],osmium_command=osmium,preserve_tag_order=True)
        before = session.stats()
        with pytest.raises(ValueError,match='byte estimate limit'):
            session.import_pbf('source',[paths[1]],osmium_command=osmium,preserve_tag_order=True)
        assert session.stats() == before
        assert_order(exported(session,'source',expected),expected)
        session.drop('source')
        assert session.stats()['retained_dataset_estimated_bytes'] == 0


@pytest.mark.parametrize('keys',[None,False,['a'],['a','a'],['z',7],['wrong','z']])
def test_bad_record_key_order_is_not_silently_accepted(keys):
    region = object.__new__(RetainedRegionalIndex)
    region.native_preparation,region.tag_orders,region.key = True,{},'source'
    record = {'elements':[{'type':'node','id':1,'lon':10,'lat':51,'tags':{'a':'x','z':'y'},'tag_keys':keys}]}
    region.session = SimpleNamespace(dataset_records=lambda *args,**kwargs:deepcopy(record))
    with pytest.raises(ValueError,match='tag-key order'):
        region.export_records({'node_ids':[1],'way_ids':[],'relation_ids':[]})
