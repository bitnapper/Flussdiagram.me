import copy
from datetime import date
import json
from pathlib import Path
import pytest
from shapely.geometry import box, mapping
from flussdiagramme import catchment_batch as batch, catchments, wikidata_gkz as g
from flussdiagramme.resources import default_web_dir

def dataset():
    source={**catchments.SOURCE,'retrieved':date.today().isoformat()}
    features=[]
    for code,name,polygon,ident in [('482','Oker',box(10,51,12,52),1),('4821','Bach',box(10,51,11,52),2),('4822','Other',box(11,51,12,52),3)]:
        features.append({'type':'Feature','properties':{'gkz':code,'gwz':code,'gew_name':name,'objectid':ident},'geometry':mapping(polygon)})
    return {'type':'FeatureCollection','source':source,'selection':{'where':'1=1','geometry':True},'features':features}

def model(qid='Q1',name='Oker',code='482'):
    tags={'ref:fgkz':code} if code is not None else {}
    if qid.startswith('Q'):tags['wikidata']=qid
    return {'wikidata_id':qid if qid.startswith('Q') else None,'river_id':qid if not qid.startswith('Q') else None,'name':name,
            'metadata':{'osm_objects':[{'object_type':'relation','osm_id':1,'roles':['main'],'tags':tags}]},'branches':[]}

def build(tmp_path,models):
    output=tmp_path/'dist';output.mkdir()
    entries=[]
    for qid,m in models.items():
        path=output/'rivers'/qid/'river.json';path.parent.mkdir(parents=True);path.write_text(json.dumps(m))
        entries.append({'wikidata_id':qid})
    (output/'manifest.json').write_text(json.dumps({'rivers':entries}))
    # Unlisted stale files must not be scanned.
    path=output/'rivers'/'Q999'/'river.json';path.parent.mkdir(parents=True);path.write_text(json.dumps(model('Q999')))
    return output

def raw_file(tmp_path):
    raw=tmp_path/'raw.geojson';raw.write_text(json.dumps(dataset()));return raw

def test_attribute_audit_covers_official_inventory_without_writing_map_data(tmp_path):
    output=build(tmp_path,{'Q1':model(),'Q2':model('Q2','Bach',None),'Q3':model('Q3','Out','999')})
    report=batch.run_batch(output,input_path=raw_file(tmp_path),audit_only=True)
    assert report['summary']=={'confirmed':1,'review':1,'not_covered':1}
    official={r['gkz']:r for r in report['official_rivers']}
    assert official['482']['build_ids']==['Q1']
    assert official['4821']['status']=='review'
    assert official['4822']['status']=='not_in_build'
    assert not (output/'catchments-index.json').exists()
    assert not (output/'catchments').exists()
    assert {c['river_id'] for c in g.load_audit_candidates(output/'catchments-report.json')}=={'Q1','Q2'}
    rows,qs=g.review_candidates(g.load_audit_candidates(output/'catchments-report.json'),{'Q1':{'id':'Q1','claims':{}}},{})
    assert rows[0]['status']=='ready'
    assert qs.count('\n')==1

@pytest.mark.parametrize('jobs',[1,2])
def test_serial_and_parallel_import_publish_all_without_index_races(tmp_path,jobs):
    output=build(tmp_path,{'Q1':model(),'R2':model('R2','Bach','4821')})
    report=batch.run_batch(output,input_path=raw_file(tmp_path),jobs=jobs)
    index=json.loads((output/'catchments-index.json').read_text())
    assert set(index['rivers'])=={'Q1','R2'}
    assert report['summary']=={'imported':2}
    assert report['coverage_summary']=={'complete':2}
    assert all(json.loads((output/path).read_text())['import_mode']=='batch_nlwkn' for path in index['rivers'].values())

def test_name_mismatch_and_duplicate_code_are_not_imported(tmp_path):
    output=build(tmp_path,{'Q1':model(),'Q2':model('Q2'),'Q3':model('Q3','Wrong','4821')})
    report=batch.run_batch(output,input_path=raw_file(tmp_path))
    assert report['summary']=={'review':3}
    assert {r['reason'] for r in report['rivers']}=={'multiple_build_rivers_for_one_code','official_name_mismatch'}
    mismatch=next(r for r in report['rivers'] if r['river_id']=='Q3')
    assert mismatch['official_name']=='Bach'
    assert 'Diagramm: Wrong' in mismatch['explanation']
    assert mismatch['source_url']
    assert not (output/'catchments-index.json').exists()

def test_invalid_or_missing_model_does_not_hide_other_results(tmp_path):
    output=build(tmp_path,{'Q1':model(),'Q2':model('Q2','Bach','4821')})
    (output/'rivers'/'Q2'/'river.json').write_text('broken')
    report=batch.run_batch(output,input_path=raw_file(tmp_path),audit_only=True)
    assert report['summary']=={'confirmed':1,'error':1}

def test_obsolete_automatic_import_unpublished_manual_import_preserved(tmp_path):
    output=build(tmp_path,{'Q1':model(),'Q2':model('Q2','Bach','4821')})
    raw=raw_file(tmp_path)
    batch.run_batch(output,input_path=raw)
    index=json.loads((output/'catchments-index.json').read_text())
    path=output/index['rivers']['Q2'];manual=json.loads(path.read_text());manual.pop('import_mode')
    catchments.publish_catchment(output,'Q2',manual)
    for qid in ('Q1','Q2'):
        p=output/'rivers'/qid/'river.json';m=json.loads(p.read_text());m['metadata']['osm_objects'][0]['tags'].pop('ref:fgkz');p.write_text(json.dumps(m))
    report=batch.run_batch(output,input_path=raw)
    index=json.loads((output/'catchments-index.json').read_text())
    assert set(index['rivers'])=={'Q2'}
    assert {r['previous_import'] for r in report['rivers']}=={'unpublished','manual_import_retained'}

def test_geometry_cache_reused_for_inventory_and_refresh_keeps_provenance(tmp_path,monkeypatch):
    cache=tmp_path/'cache.geojson';calls=[]
    def download(**kwargs):calls.append(kwargs['geometry']);return dataset()
    monkeypatch.setattr(batch,'download_nlwkn',download)
    assert batch.cached_data(cache,True,False,lambda x:None)['source']==dataset()['source']
    assert batch.cached_data(cache,False,False,lambda x:None)['selection']['geometry'] is False
    assert batch.cached_data(cache,True,False,lambda x:None)
    assert calls==[True]
    batch.cached_data(cache,True,True,lambda x:None)
    assert calls==[True,True]

def test_download_failure_does_not_replace_existing_cache(tmp_path,monkeypatch):
    cache=tmp_path/'cache.geojson';cache.write_text(json.dumps(dataset()));before=cache.read_bytes()
    def fail(**kwargs):raise ValueError('failed')
    monkeypatch.setattr(batch,'download_nlwkn',fail)
    with pytest.raises(ValueError):batch.cached_data(cache,True,True,lambda x:None)
    assert cache.read_bytes()==before

def test_all_attributes_download_uses_global_query_and_pagination():
    class Session:
        def __init__(self):self.calls=[]
        def get(self,url,**kwargs):self.calls.append(kwargs['params']);return self
        def raise_for_status(self):pass
        def json(self):
            return {'features':[{'attributes':{'objectid':len(self.calls),'gkz':'482','gwz':'482'}}] if len(self.calls)==1 else [],'exceededTransferLimit':len(self.calls)==1}
    s=Session();data=catchments.download_nlwkn(session=s,geometry=False)
    assert len(s.calls)==2
    assert [p['resultOffset'] for p in s.calls]==[0,1]
    assert all(p['where']=='1=1' and p['returnGeometry']=='false' for p in s.calls)
    assert data['selection']=={'where':'1=1','geometry':False}
    assert data['features'][0]['properties']['gwz']=='482'

def test_audit_cli_and_argument_validation(tmp_path,monkeypatch):
    output=build(tmp_path,{'Q1':model()});raw=raw_file(tmp_path)
    monkeypatch.setattr('sys.argv',['catchments','--output',str(output),'--all','--input',str(raw),'--audit-only'])
    assert catchments.main()==0
    assert (output/'catchments-official.csv').exists()
    monkeypatch.setattr('sys.argv',['catchments','--output',str(output),'--all','--input',str(raw),'--gkz','482'])
    with pytest.raises(SystemExit):catchments.main()
    with pytest.raises(ValueError):batch.run_batch(output,input_path=raw,jobs=0)
    with pytest.raises(ValueError):batch.run_batch(output,cache=output/'cache.geojson',audit_only=True)

@pytest.mark.parametrize('mode,visible', [('--quiet', False), ('--verbose', True)])
def test_batch_cli_progress_modes(tmp_path, monkeypatch, capsys, mode, visible):
    def run(*args, progress, **kwargs):
        progress('GKZ-Prüfung: 1000/3000 Gewässer …')
        progress('GKZ-Prüfung: 2000/3000 Gewässer …')
        return {'summary': {'error': 1}}
    monkeypatch.setattr(batch, 'run_batch', run)
    monkeypatch.setattr('sys.argv', ['catchments', '--output', str(tmp_path), '--all', mode])
    assert catchments.main() == 1
    text = capsys.readouterr().out
    assert ('1000/3000' in text) == visible
    assert ('2000/3000' in text) == visible

def test_unchanged_import_reused_and_changed_metadata_or_source_recomputed(tmp_path):
    output=build(tmp_path,{'Q1':model()});raw=raw_file(tmp_path)
    assert batch.run_batch(output,input_path=raw)['summary']=={'imported':1}
    assert batch.run_batch(output,input_path=raw)['summary']=={'reused':1}
    path=output/'rivers'/'Q1'/'river.json';m=json.loads(path.read_text());m['metadata']['osm_objects'][0]['osm_id']=123;path.write_text(json.dumps(m))
    assert batch.run_batch(output,input_path=raw)['summary']=={'imported':1}
    data=json.loads(raw.read_text());data['source']['name']+=' updated';raw.write_text(json.dumps(data))
    assert batch.run_batch(output,input_path=raw)['summary']=={'imported':1}

def test_modified_output_and_implementation_invalidate_reuse(tmp_path,monkeypatch):
    output=build(tmp_path,{'Q1':model()});raw=raw_file(tmp_path)
    batch.run_batch(output,input_path=raw)
    index=json.loads((output/'catchments-index.json').read_text());path=output/index['rivers']['Q1'];path.write_text('broken')
    assert batch.run_batch(output,input_path=raw)['summary']=={'imported':1}
    monkeypatch.setattr(batch,'_implementation_hash',lambda:'new implementation')
    assert batch.run_batch(output,input_path=raw)['summary']=={'imported':1}

def test_invalid_official_codes_are_reported_without_aborting_valid_work(tmp_path):
    output=build(tmp_path,{'Q1':model()});raw=raw_file(tmp_path)
    data=json.loads(raw.read_text());data['features'].append({'properties':{'gkz':None,'gwz':None,'objectid':99,'gew_name':'Unknown'}});raw.write_text(json.dumps(data))
    report=batch.run_batch(output,input_path=raw,audit_only=True)
    assert report['summary']=={'confirmed':1}
    assert report['source_issues'][0]['objectid']==99

def test_audit_does_not_depend_on_or_change_published_index_state(tmp_path):
    output=build(tmp_path,{'Q1':model()});raw=raw_file(tmp_path)
    (output/'catchments-state.json').write_text('broken')
    (output/'catchments-index.json').write_text('broken')
    report=batch.run_batch(output,input_path=raw,audit_only=True)
    assert report['summary']=={'confirmed':1}
    assert (output/'catchments-state.json').read_text()=='broken'
    assert (output/'catchments-index.json').read_text()=='broken'

def test_wikidata_cli_consumes_audit_without_imported_polygons(tmp_path,monkeypatch):
    output=build(tmp_path,{'Q1':model()});raw=raw_file(tmp_path)
    batch.run_batch(output,input_path=raw,audit_only=True)
    review=tmp_path/'review.csv';qs=tmp_path/'qs.txt'
    monkeypatch.setattr('sys.argv',['export','--output',str(output),'--audit',str(output/'catchments-report.json'),'--review',str(review),'--quickstatements',str(qs)])
    monkeypatch.setattr(g,'fetch_entities',lambda ids:{'Q1':{'id':'Q1','claims':{}}})
    monkeypatch.setattr(g,'fetch_code_owners',lambda codes:{})
    monkeypatch.setattr('flussdiagramme.wikidata_relations.fetch_owners',lambda ids:{})
    def unexpected_network(*args, **kwargs):
        pytest.fail('unexpected real network call in offline audit export test')
    monkeypatch.setattr('requests.sessions.Session.request', unexpected_network)
    g.main()
    assert qs.read_text().startswith('Q1|P3866|"482"')
    assert not (output/'catchments-index.json').exists()
    assert review.with_suffix('.conflicts.md').exists()

def test_malformed_audit_id_is_rejected(tmp_path):
    p=tmp_path/'audit.json';p.write_text(json.dumps({'schema_version':1,'gkz_candidates':[{'river_id':'../bad'}]}))
    with pytest.raises(ValueError):g.load_audit_candidates(p)


def test_catchment_de_replaces_automatic_nlwkn_and_reuses_result(tmp_path, monkeypatch):
    output = build(tmp_path, {'Q1': model(), 'Q2': model('Q2', 'Bach', '4821')})
    batch.run_batch(output, input_path=raw_file(tmp_path))
    archive = tmp_path / 'catchment-de.zip'
    archive.write_bytes(b'cached source')
    polygons = dataset()['features'][1:]
    # BfG can supply multiple disjoint polygons with the same GEB_KZ.
    for feature in polygons:
        feature['properties']['gkz'] = '48219'
    inventory = [{'properties': {'gkz': '482', 'gwz': '482', 'gew_name': 'Oker'}}]
    monkeypatch.setattr(batch.catchment_de, 'read_inventory', lambda path: inventory)
    queries = []

    def read_polygons(path, selected):
        if selected:
            queries.append(selected)
            yield from polygons

    monkeypatch.setattr(batch.catchment_de, 'read_polygons', read_polygons)
    report = batch.run_batch(output, cache=archive)
    assert report['summary'] == {'imported': 1, 'not_covered': 1}
    assert report['gkz_candidates'] == []
    index = json.loads((output / 'catchments-index.json').read_text())
    assert set(index['rivers']) == {'Q1'}
    result = json.loads((output / index['rivers']['Q1']).read_text())
    assert result['import_mode'] == 'batch_catchment_de'
    assert result['source']['url'] == batch.catchment_de.FEED
    assert result['total_area_km2'] > catchments.area_km2(box(10, 51, 11, 52))
    assert batch.run_batch(output, cache=archive)['summary'] == {'reused': 1, 'not_covered': 1}
    assert queries == [{'482'}]



def test_catchment_de_normalizes_de_prefix_before_matching(tmp_path, monkeypatch):
    output = build(tmp_path, {
        'Q1': model(code='DE:482;482'),
        'Q2': model('Q2', 'Bach', '4821'),
        'Q3': model('Q3', 'Bach', 'DE:4821'),
        'Q4': model('Q4', 'Wrong name', 'DE:4822'),
        'Q5': model('Q5', 'Other', 'DE:4822;4823'),
        'Q6': model('Q6', 'Other', 'DE:04822'),
    })
    archive = tmp_path / 'catchment-de.zip'
    archive.write_bytes(b'cached source')
    monkeypatch.setattr(batch.catchment_de, 'read_inventory', lambda path: dataset()['features'])
    report = batch.run_batch(output, cache=archive, audit_only=True)
    by_id = {row['river_id']: row for row in report['rivers']}
    assert by_id['Q1']['status'] == 'confirmed'
    assert by_id['Q1']['gkz'] == '482'
    assert by_id['Q1']['original_osm_codes'] == ['482', 'DE:482']
    assert by_id['Q2']['reason'] == by_id['Q3']['reason'] == 'multiple_build_rivers_for_one_code'
    assert by_id['Q4']['reason'] == 'official_name_mismatch'
    assert by_id['Q5']['reason'] == 'missing_or_conflicting_osm_code'
    assert by_id['Q6']['reason'] == 'invalid_osm_code'
    assert report['gkz_candidates'] == []


def test_spatial_review_projects_longitude_first_and_preserves_elevation():
    from shapely.geometry import LineString
    from flussdiagramme.catchment_spatial_review import _project

    # EPSG:3035 has its origin at 10° E, 52° N with these false offsets.
    line = LineString([(10, 52, 120), (11, 52, 90)])
    projected = _project(line)
    assert projected.coords[0] == pytest.approx((4321000, 3210000, 120), abs=0.001)
    assert projected.coords[1][0] > projected.coords[0][0]
    assert projected.coords[1][2] == 90
    assert line.coords[0] == (10, 52, 120)


def test_spatial_review_reports_candidates_without_publishing(tmp_path, monkeypatch):
    cases = {'Q1': ('4821', 10), 'Q2': ('4822', 11), 'Q3': ('4823', 10), 'Q4': ('4823', 10), 'Q5': ('4824', 11)}
    output = build(tmp_path, {qid: {**model(qid, 'Bach', code), 'mouth_node_id': 123}
                             for qid, (code, _) in cases.items()})
    for qid, (_, west) in cases.items():
        feature = {'type': 'Feature',
                   'properties': {'feature_type': 'main_stem', 'coordinate_order': 'source_to_mouth',
                                  'mouth_node_id': 123},
                   'geometry': {'type': 'LineString', 'coordinates': [[west + .005, 51.005], [west + .01, 51.005]]}}
        (output / 'rivers' / qid / f'{qid}.geojson').write_text(json.dumps({'features': [feature]}))
    archive = tmp_path / 'catchment-de.zip'
    archive.write_bytes(b'cached source')
    monkeypatch.setattr(batch.catchment_de, 'read_inventory', lambda path: [
        {'properties': {'gkz': code, 'gwz': code, 'gew_name': 'NNN'}} for code in ('4821', '4822', '4823')
    ] + [
        {'properties': {'gkz': '4824', 'gwz': '4824', 'gew_name': 'Bach'}}
    ])

    def polygons(path, selected):
        assert selected == {'4821', '4822'}
        for code in sorted(selected):
            yield {'properties': {'gkz': code}, 'geometry': mapping(box(10, 51, 10.01, 51.01))}

    monkeypatch.setattr(batch.catchment_de, 'read_polygons', polygons)
    report = batch.run_batch(output, cache=archive, spatial_review=True, audit_only=True)
    assert report['summary'] == {'review': 4, 'confirmed': 1}
    rows = {row['river_id']: row for row in report['rivers']}
    assert rows['Q2']['reason'] == 'official_name_mismatch'
    assert rows['Q2']['gkz'] == '4822'
    assert rows['Q2']['spatial_review']['mouth_distance_m'] > 1000
    assert rows['Q5']['gkz'] == '4824'
    assert 'spatial_review' not in rows['Q5']
    assert report['gkz_candidates'] == []
    assert report['spatial_review_summary'] == {'candidate': 1, 'far_from_basin': 1, 'shared_code': 2}
    assert not (output / 'catchments-index.json').exists()
    assert not (output / 'catchments').exists()

    from flussdiagramme.admin_reports import AdminProject
    project = AdminProject(output)
    records = {row['identity']: row for row in project.filtered({'status': 'problems'})}
    assert records['Q1']['source'] == 'Einzugsgebiete · Räumlicher Prüfvorschlag (amtlicher Name fehlt)'
    assert 'Mündung zum Gebiet:' in records['Q1']['reason']
    assert records['Q2']['source'] == 'Einzugsgebiete · Mündung weit vom amtlichen Gebiet entfernt'
