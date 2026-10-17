"""Catalogue parity and an owned native start without a full Python region."""
from copy import deepcopy
import io
import json
import pytest

from riverfahrplan import regional, pbf
from riverfahrplan.catalogue import build_catalogue, CATALOGUE_WATERWAYS
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.osm import OsmDataset
from riverfahrplan.resources import default_web_dir
from riverfahrplan.river_identity import way_only_components
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_catalogue_rust import CASES, load
from test_native_regional_driver import artifacts, boundary


@pytest.mark.parametrize('filename', sorted({case['fixture'] for case in CASES}))
def test_retained_catalogue_matches_reference_and_key_order(filename, worker):
    dataset = load(filename)
    expected = build_catalogue(dataset)
    identities = {wid:identity for identity, ways in way_only_components(dataset, CATALOGUE_WATERWAYS).items() for wid in ways}
    with RustWorkerSession(worker) as session:
        session.import_dataset('source', dataset)
        before = session.stats()
        actual, actual_ids = session.dataset_catalogue('source')
        assert actual == expected
        assert json.dumps(actual, ensure_ascii=False) == json.dumps(expected, ensure_ascii=False)
        assert actual_ids == identities
        assert session.stats() == before


@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
def test_native_preparation_never_loads_full_python_region(name, filename, identity, old, worker, osmium, tmp_path, monkeypatch):
    source = pbf_fixtures.make_pbf(reference.load_case(filename, old).to_overpass_json(), tmp_path/'input.pbf', osmium)
    dataset = pbf.load_pbf_dataset(source, osmium, pbf.REGIONAL_FILTER_EXPRESSIONS)
    expected = regional.build_regional_site(dataset, tmp_path/'python', default_web_dir(),
        wikidata_ids=[identity], jobs=1, boundary_dataset=boundary())
    def forbidden(*args, **kwargs):
        raise AssertionError('full Python regional preparation used')
    monkeypatch.setattr(pbf, 'load_pbf_dataset', forbidden)
    monkeypatch.setattr(regional, 'build_catalogue', forbidden)
    monkeypatch.setattr('riverfahrplan.river_identity.way_only_components', forbidden)
    seen = []
    original = RetainedRegionalIndex.subset_for
    def checked(self, *args, **kwargs):
        assert self.native_preparation and self.owns_dataset and self.python_region_released
        assert not self.dataset.nodes and not self.dataset.ways and not self.dataset.relations
        seen.append(True)
        return original(self, *args, **kwargs)
    monkeypatch.setattr(RetainedRegionalIndex, 'subset_for', checked)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        result = regional.build_regional_site(None, tmp_path/'native', default_web_dir(),
            wikidata_ids=[identity], jobs=1, model_backend='native', regional_backend='native',
            structural_qa_backend='rust', rust_command=session, native_region_pbf_paths=[source],
            osmium_command=osmium, boundary_dataset=boundary())
        assert result['summary'] == expected['summary']
        assert result['qa'] == expected['qa']
        assert session.stats() == before
    assert seen == [True]
    assert artifacts(tmp_path/'native') == artifacts(tmp_path/'python')


def test_tag_orders_overlap_replacement_and_duplicate_records(tmp_path, monkeypatch):
    first = b'''<osm><node id="1" lon="0" lat="0"><tag k="z" v="1"/></node>
      <node id="1" lon="0" lat="0"><tag k="a" v="2"/></node>
      <way id="2"><nd ref="1"/><tag k="z" v="1"/><tag k="a" v="2"/></way>
      <relation id="3"><tag k="z" v="1"/><tag k="a" v="2"/></relation></osm>'''
    second = b'''<osm><node id="1" lon="0" lat="0"/>
      <way id="2"><nd ref="1"/><tag k="a" v="1"/><tag k="z" v="2"/></way>
      <relation id="3"><tag k="name" v="X"/><tag k="a" v="2"/></relation></osm>'''
    streams = {'a':first, 'b':second}
    def read(path, command, expressions, consumer):
        consumer.merge_xml(io.BytesIO(streams[path]))
        return consumer
    monkeypatch.setattr(pbf, '_read_filtered_pbf', read)
    for paths in [['a'], ['a','b'], ['b','a']]:
        dataset = OsmDataset()
        for path in paths:
            part = OsmDataset()
            part.merge_xml(io.BytesIO(streams[path]))
            dataset.merge_dataset(part)
        expected = {name:{oid:tuple(obj.tags) for oid,obj in getattr(dataset,name).items()
                          if list(obj.tags) != sorted(obj.tags)} for name in ('nodes','ways','relations')}
        assert pbf.load_pbf_tag_orders(paths) == expected


def test_multi_pbf_replacement_and_incremental_reuse(worker, osmium, tmp_path):
    first = reference.load_case('simple_river.json').to_overpass_json()
    second = deepcopy(first)
    for obj in second['elements']:
        if obj['type'] == 'node':
            obj['lat'] += .001
        if obj.get('tags', {}).get('wikidata') == 'QTEST':
            obj['tags'] = {'name':'Neuer Name', **obj['tags'], 'a':'Unicode 🦦'}
    paths = [pbf_fixtures.make_pbf(v,tmp_path/f'{i}.pbf',osmium) for i,v in enumerate([first,second])]
    dataset = OsmDataset()
    for path in paths:
        dataset.merge_dataset(pbf.load_pbf_dataset(path,osmium,pbf.REGIONAL_FILTER_EXPRESSIONS))
    regional.build_regional_site(dataset,tmp_path/'python',default_web_dir(),wikidata_ids=['QTEST'],jobs=1)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        for reused in [0,1]:
            result = regional.build_regional_site(None,tmp_path/'native',default_web_dir(),wikidata_ids=['QTEST'],jobs=1,
                model_backend='native',regional_backend='native',structural_qa_backend='rust',rust_command=session,
                native_region_pbf_paths=paths,osmium_command=osmium,incremental=True)
            assert result['summary']['reused_rivers'] == reused
            assert session.stats() == before
    assert artifacts(tmp_path/'native') == artifacts(tmp_path/'python')


def test_catalogue_errors_and_failed_tag_scan_preserve_caller_state(worker, osmium, tmp_path, monkeypatch):
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep':True})
        before = session.stats()
        with pytest.raises(ValueError):
            session.dataset_catalogue('unknown')
        assert session.stats() == before
        source = pbf_fixtures.make_pbf(reference.load_case('simple_river.json').to_overpass_json(),tmp_path/'input.pbf',osmium)
        def fail(*args, **kwargs):
            raise OSError('injected tag scan error')
        monkeypatch.setattr(pbf,'load_pbf_tag_orders',fail)
        with pytest.raises(OSError,match='injected'):
            regional.build_regional_site(None,tmp_path/'failed',default_web_dir(),jobs=1,
                model_backend='native',regional_backend='native',structural_qa_backend='rust',rust_command=session,
                native_region_pbf_paths=[source],osmium_command=osmium)
        assert session.stats() == before
        assert session.get('caller') == {'keep':True}


def test_native_preparation_cli(worker, osmium, tmp_path, monkeypatch):
    source = pbf_fixtures.make_pbf(reference.load_case('simple_river.json').to_overpass_json(),tmp_path/'input.pbf',osmium)
    monkeypatch.setattr('sys.argv',['regional','--pbf-input',str(source),'--osmium-command',str(osmium),
        '--output',str(tmp_path/'cli'),'--wikidata-id','QTEST','--jobs','1','--model-backend','native',
        '--regional-backend','native','--structural-qa-backend','rust','--rust-command',str(worker),
        '--fail-on-render-error'])
    assert regional.main() == 0
    report = json.loads((tmp_path/'cli/build-report.json').read_text())
    assert report['summary']['rendered_rivers'] == 1 and not report['summary']['failed_rivers']
    metrics = json.loads((tmp_path/'cli/build-metrics.json').read_text())
    assert 'native_catalogue_seconds' in metrics


@pytest.mark.parametrize('corruption',['schema','features','geometry','ids','extra','bbox'])
def test_retained_catalogue_reply_validation(corruption):
    from riverfahrplan.native_catalogue import decode
    source = build_catalogue(load())
    generator = source['generator']
    response = {'schema_version':1,'catalogue':source,'way_river_ids':[]}
    if corruption == 'schema':response['schema_version']=True
    if corruption == 'features':source['features']=None
    if corruption == 'geometry':source['features'][0]['geometry']['coordinates'][0][0]=float('nan')
    if corruption == 'ids':response['way_river_ids']=[{'way_id':1,'river_id':'unknown'}]
    if corruption == 'extra':response['extra']=1
    if corruption == 'bbox':source['bbox']=[2,0,1,1]
    with pytest.raises(ValueError,match='retained catalogue'):
        decode(response,generator)
