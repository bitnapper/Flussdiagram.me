"""Bounded record export and removal of the CLI-owned full Python region."""
from copy import deepcopy
import json
import pytest
from riverfahrplan import regional
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.connected_waterbodies import prepare_waterbodies_python
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.resources import default_web_dir
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_connected_waterbodies_rust import data as water_data, CASES
from test_native_regional_driver import boundary, artifacts


def export(session, selection):
    result = OsmDataset()
    result.merge_json(session.dataset_records('region', **selection))
    return result


@pytest.mark.parametrize('case', [c for c in CASES if c != 'nonfinite'])
def test_publication_selection_preserves_waterbody_plan(case, worker):
    dataset, success = water_data(case)
    catalogue = build_catalogue(dataset)
    expected = prepare_waterbodies_python(dataset, catalogue, success)
    rivers = [f for f in catalogue['features'] if f['properties']['wikidata_id'] in success and f.get('geometry')]
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        before = session.stats()
        selected = session.dataset_publication_select('region',
            river_way_ids={w for f in rivers for w in f['properties']['osm_way_ids']},
            river_bounds=[f['bbox'] for f in rivers], extra_node_ids=[1])
        reduced = export(session, selected)
        assert prepare_waterbodies_python(reduced, catalogue, success) == expected
        assert 1 in reduced.nodes
        assert session.stats() == before


def test_far_incomplete_multipolygon_still_suppresses_standalone_member(worker):
    dataset, success = water_data('base')
    dataset.relations[99] = OsmRelation(99, {'type':'multipolygon','natural':'water'},
        [{'type':'way','ref':20,'role':'outer'}, {'type':'way','ref':999,'role':'outer'}])
    catalogue = build_catalogue(dataset)
    f = catalogue['features'][0]
    with RustWorkerSession(worker) as session:
        session.import_dataset('region', dataset)
        selected = session.dataset_publication_select('region',river_way_ids=f['properties']['osm_way_ids'],river_bounds=[f['bbox']])
        reduced = export(session, selected)
        assert 99 in reduced.relations
        assert prepare_waterbodies_python(reduced, catalogue, success) == prepare_waterbodies_python(dataset, catalogue, success)


def test_record_order_tags_members_and_read_only_errors(worker):
    dataset, _ = water_data('relation')
    dataset.nodes[100] = OsmNode(100, 90, 80, {'name':'Kätzchen','ele':'5'})
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset)
        before=session.stats()
        selected={'node_ids':[100,2,1], 'way_ids':[20,10], 'relation_ids':[30]}
        actual=export(session,selected)
        for name,key in [('nodes','node_ids'),('ways','way_ids'),('relations','relation_ids')]:
            assert list(getattr(actual,name))==selected[key]
            assert getattr(actual,name)=={oid:getattr(dataset,name)[oid] for oid in selected[key]}
        for options in [{'node_ids':[999]}, {'way_ids':[20,20]}, {'relation_ids':[999]}]:
            with pytest.raises(ValueError):session.dataset_records('region',**options)
        with pytest.raises(ValueError):session.dataset_publication_select('region',river_bounds=[[2,0,1,1]])
        assert session.stats()==before


@pytest.mark.parametrize('name,filename,identity,old',reference.CASES)
def test_dataset_free_build_matches_python(name,filename,identity,old,worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(reference.load_case(filename,old).to_overpass_json(),tmp_path/'input.pbf',osmium)
    dataset=load_pbf_dataset(source,osmium,REGIONAL_FILTER_EXPRESSIONS)
    expected=regional.build_regional_site(dataset,tmp_path/'python',default_web_dir(),wikidata_ids=[identity],jobs=1,boundary_dataset=boundary())
    seen=[]
    original=RetainedRegionalIndex.subset_for
    def subset(self,*args,**kwargs):
        assert self.owns_dataset and self.python_region_released
        assert not self.dataset.nodes and not self.dataset.ways and not self.dataset.relations
        seen.append(True)
        return original(self,*args,**kwargs)
    monkeypatch.setattr(RetainedRegionalIndex,'subset_for',subset)
    with RustWorkerSession(worker) as session:
        before=session.stats()
        result=regional.build_regional_site(None,tmp_path/'compact',default_web_dir(),wikidata_ids=[identity],jobs=1,
            model_backend='native',regional_backend='native',rust_command=session,
            native_region_pbf_paths=[source],osmium_command=osmium,boundary_dataset=boundary())
        assert result['summary']==expected['summary']
        assert session.stats()==before
    assert seen==[True]
    assert artifacts(tmp_path/'compact')==artifacts(tmp_path/'python')
    assert dataset.nodes and dataset.ways


def test_far_geometry_pruned_and_explicit_nodes_preserved(worker):
    dataset, _=water_data('nearby')
    with RustWorkerSession(worker) as session:
        session.import_dataset('region',dataset)
        selected=session.dataset_publication_select('region',river_way_ids=[10],river_bounds=[[10,50.9,10.03,51.01]],extra_node_ids=[4])
        assert 20 not in selected['way_ids']
        assert 4 in selected['node_ids']
        assert 10 in selected['way_ids']


def test_compact_multi_pbf_cache_and_caller_data(worker,osmium,tmp_path):
    original=reference.load_case('simple_river.json')
    before=deepcopy(original.to_overpass_json())
    overlay=deepcopy(before)
    for obj in overlay['elements']:
        if obj['type']=='node':obj['lat']+=.001
        if obj.get('tags',{}).get('wikidata')=='QTEST':obj['tags']['name']='Neuer Name'
    paths=[pbf_fixtures.make_pbf(value,tmp_path/f'{i}.pbf',osmium) for i,value in enumerate([before,overlay])]
    merged=OsmDataset()
    for path in paths:merged.merge_dataset(load_pbf_dataset(path,osmium,REGIONAL_FILTER_EXPRESSIONS))
    regional.build_regional_site(merged,tmp_path/'python',default_web_dir(),wikidata_ids=['QTEST'],jobs=1)
    with RustWorkerSession(worker) as session:
        stats=session.stats()
        for reused in [0,1]:
            result=regional.build_regional_site(None,tmp_path/'compact',default_web_dir(),wikidata_ids=['QTEST'],jobs=1,
                model_backend='native',regional_backend='native',rust_command=session,
                native_region_pbf_paths=paths,osmium_command=osmium,incremental=True)
            assert result['summary']['reused_rivers']==reused
            assert session.stats()==stats
    assert artifacts(tmp_path/'compact')==artifacts(tmp_path/'python')
    assert original.to_overpass_json()==before


def test_dataset_free_cli(worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(reference.load_case('simple_river.json').to_overpass_json(),tmp_path/'input.pbf',osmium)
    monkeypatch.setattr('sys.argv',['regional','--build-engine','python','--pbf-input',str(source),'--osmium-command',str(osmium),
        '--output',str(tmp_path/'cli'),'--wikidata-id','QTEST','--jobs','1','--model-backend','native',
        '--regional-backend','native','--rust-command',str(worker),'--fail-on-render-error'])
    assert regional.main()==0
    result=json.loads((tmp_path/'cli/build-report.json').read_text())
    assert result['summary']['rendered_rivers']==1 and not result['summary']['failed_rivers']
    metrics=json.loads((tmp_path/'cli/build-metrics.json').read_text())
    assert 'publication_records_counts' in metrics


def test_failed_compact_render_frees_region_and_does_not_publish_waterbodies(worker,osmium,tmp_path,monkeypatch):
    source=pbf_fixtures.make_pbf(reference.load_case('simple_river.json').to_overpass_json(),tmp_path/'input.pbf',osmium)
    def fail(*args,**kwargs):raise RuntimeError('injected render failure')
    monkeypatch.setattr(regional,'process',fail)
    with RustWorkerSession(worker) as session:
        before=session.stats()
        report=regional.build_regional_site(None,tmp_path/'compact',default_web_dir(),wikidata_ids=['QTEST'],jobs=1,
            model_backend='native',regional_backend='native',rust_command=session,
            native_region_pbf_paths=[source],osmium_command=osmium)
        assert report['summary']['failed_rivers']==1
        assert session.stats()==before
        assert not (tmp_path/'compact/waterbodies').exists()
