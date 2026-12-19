import copy
import csv
from datetime import date
import io
import json

import pytest

from flussdiagramme import wikidata_gkz as g
from flussdiagramme.catchments import prepare_catchment, publish_catchment


def fixture():
    source = {'name':'NLWKN', 'url':g.NLWKN, 'license':'dl-de/by-2-0', 'retrieved':date.today().isoformat()}
    official = {'objectid':429, 'gkz':'482', 'gwz':'482', 'gew_name':'Oker', 'gew_abschn':'von Beginn bis Aller', 'kennung':'g'}
    raw = {'source':source, 'features':[{'properties':official}]}
    river = {'name':'Oker', 'wikidata_id':'Q701512', 'metadata':{'osm_objects':[
        {'object_type':'relation', 'osm_id':1, 'roles':['main'], 'tags':{'ref:fgkz':'482', 'wikidata':'Q701512'}}]}}
    return raw, river


def candidate():
    raw, river = fixture()
    return {**g.build_candidates(raw, river, '482')[0], 'river_id':'Q701512'}


def entity(qid='Q701512', claims=None):
    return {qid:{'id':qid, 'claims':claims or {}}}


def claim(value='482', **extra):
    return {'rank':'normal', 'mainsnak':{'snaktype':'value', 'datavalue':{'value':value}}, **extra}


def test_confirmed_missing_exports_exact_string_and_official_reference():
    c=candidate()
    rows, qs = g.review_candidates([c], entity(), {})
    assert rows[0]['status']=='ready'
    assert qs == f'Q701512|P3866|"482"|S854|{json.dumps(c["source"]["record_url"])}|S813|+{date.today().isoformat()}T00:00:00Z/11\n'
    assert 'CREATE' not in qs


@pytest.mark.parametrize('change', ['cli_only', 'conflicting_osm', 'basin_only', 'wrong_name', 'no_date', 'duplicate', 'unknown_source', 'wrong_qid'])
def test_uncertain_evidence_never_exports(change):
    raw, river=fixture()
    p=raw['features'][0]['properties']
    if change=='cli_only':river['metadata']['osm_objects'][0]['tags'].pop('ref:fgkz')
    if change=='conflicting_osm':river['metadata']['osm_objects'][0]['tags']['ref:fgkz']='482;4822'
    if change=='basin_only':p['gwz']='4822'
    if change=='wrong_name':p['gew_name']='Andere Oker'
    if change=='no_date':raw['source'].pop('retrieved')
    if change=='duplicate':raw['features']*=2
    if change=='unknown_source':raw['source']['url']='https://example.org'
    if change=='wrong_qid':river['metadata']['osm_objects'][0]['tags']['wikidata']='Q123'
    cs=[{**c,'river_id':'Q701512'} for c in g.build_candidates(raw,river,'482')]
    rows,qs=g.review_candidates(cs,entity(),{})
    assert rows[0]['status']=='review'
    assert not qs


def test_exact_direct_tributaries_and_osm_only_candidates():
    raw, river=fixture()
    raw['features'].append({'properties':{'objectid':976,'gkz':'4822','gwz':'4822','gew_name':'Ecker','gew_abschn':'von Beginn bis Oker','kennung':'g'}})
    river['branches']=[{'kind':'tributary','label':'Ecker','way_id':20,'way_ids':[20],'wikidata_id':None},
                       {'kind':'side_stream','label':'Side','way_id':30,'wikidata_id':'Q30'}]
    river['metadata']['osm_objects'].append({'object_type':'way','osm_id':20,'tags':{'ref:fgkz':'4822'}})
    cs=[{**c,'river_id':'Q701512'} for c in g.build_candidates(raw,river,'482')]
    assert len(cs)==2
    assert cs[1]['confirmation']=='confirmed'
    rows,qs=g.review_candidates(cs,entity(),{})
    assert rows[1]['status']=='no_wikidata'
    assert rows[1]['osm_objects']=='way/20'
    assert qs.count('\n')==1


@pytest.mark.parametrize('branch', [False, True])
def test_missing_model_qid_uses_unique_exact_osm_tag(branch):
    raw, river = fixture()
    if branch:
        river['branches'] = [dict(kind='tributary', label='Oker', way_ids=[20], relation_id=1)]
        river['metadata']['osm_objects'][0]['roles'] = ['branch']
    else:
        river['wikidata_id'] = None
    c = g.build_candidates(raw, river, '482')[int(branch)]
    assert c['wikidata_id'] == 'Q701512'
    assert c['confirmation'] == 'confirmed'


@pytest.mark.parametrize('value', ['Q1;Q2', 'Q1;invalid', 'invalid'])
def test_ambiguous_or_invalid_osm_identity_is_not_selected(value):
    raw, river = fixture()
    river['wikidata_id'] = None
    river['metadata']['osm_objects'][0]['tags']['wikidata'] = value
    c = g.build_candidates(raw, river, '482')[0]
    assert c['wikidata_id'] is None and c['confirmation'] == 'review'


def test_other_objects_and_existing_model_identity_are_not_overwritten():
    raw, river = fixture()
    river['metadata']['osm_objects'].append(dict(object_type='relation', osm_id=2,
        roles=['branch'], tags={'wikidata': 'Q99'}))
    river['wikidata_id'] = None
    assert g.build_candidates(raw, river, '482')[0]['wikidata_id'] == 'Q701512'
    river['wikidata_id'] = 'Q88'
    c = g.build_candidates(raw, river, '482')[0]
    assert c['wikidata_id'] == 'Q88' and c['reason'] == 'conflicting_osm_wikidata_identity'


def test_old_rotenbeek_candidate_is_enriched_before_both_exports(tmp_path, monkeypatch):
    from flussdiagramme import wikidata_relations as relations
    raw, river = fixture()
    raw['features'][0]['properties'].update(gkz='4882612', gwz='4882612', gew_name='Rotenbeek')
    river.update(name='Rotenbeek', wikidata_id=None)
    record = river['metadata']['osm_objects'][0]
    record.update(osm_id=2404100)
    record['tags'].update(wikidata='Q28530458', **{'ref:fgkz': '4882612'})
    c = {**g.build_candidates(raw, river, '4882612')[0], 'river_id': 'Q445057',
         'wikidata_id': None, 'confirmation': 'review', 'reason': 'conflicting_osm_wikidata_identity'}
    c.pop('osm_wikidata_ids'); c.pop('osm_wikidata_tags')
    output = tmp_path / 'dist'
    saved = publish_catchment(output, 'Q445057', {'gkz_candidates': [c]})
    before = saved.read_bytes()
    path = output / 'rivers/Q445057/river.json'; path.parent.mkdir(parents=True)
    river['metadata']['osm_objects'].append(dict(object_type='relation', osm_id=99,
        roles=['main'], tags={'wikidata': 'Q445057', 'ref:fgkz': '488'}))
    path.write_text(json.dumps(river))
    calls = []
    def entities(ids):
        calls.append(set(ids))
        return entity('Q28530458')
    monkeypatch.setattr(g, 'fetch_entities', entities)
    monkeypatch.setattr(g, 'fetch_code_owners', lambda codes: {})
    monkeypatch.setattr(relations, 'fetch_owners', lambda ids: {})
    review = tmp_path / 'review.csv'; qs = tmp_path / 'statements.qs'
    monkeypatch.setattr('sys.argv', ['export', '--output', str(output), '--review', str(review),
                                   '--quickstatements', str(qs)])
    g.main()
    assert calls == [{'Q28530458'}]
    for report in (review, review.with_suffix('.relations.csv')):
        row = list(csv.DictReader(io.StringIO(report.read_text())))[0]
        assert row['wikidata_id'] == 'Q28530458' and row['status'] == 'ready'
    assert 'Q28530458|P3866|"4882612"' in qs.read_text()
    assert 'Q28530458|P402|"2404100"' in qs.read_text()
    assert saved.read_bytes() == before


@pytest.mark.parametrize('change', ['code', 'name', 'ambiguous', 'absent', 'other_object', 'existing_qid'])
def test_recovered_identity_keeps_uncertain_evidence_blocked(tmp_path, change):
    raw, river = fixture()
    c = {**candidate(), 'wikidata_id': None, 'confirmation': 'review',
         'reason': 'conflicting_osm_wikidata_identity'}
    if change == 'code': river['metadata']['osm_objects'][0]['tags']['ref:fgkz'] = '999'
    if change == 'name': c['official']['gew_name'] = 'Other'
    if change == 'ambiguous': river['metadata']['osm_objects'][0]['tags']['wikidata'] = 'Q1;Q2'
    if change == 'other_object': river['metadata']['osm_objects'][0]['osm_id'] = 2
    if change == 'existing_qid': c['wikidata_id'] = 'Q99'
    path = tmp_path / 'rivers/Q701512/river.json'; path.parent.mkdir(parents=True)
    if change != 'absent': path.write_text(json.dumps(river))
    g.enrich_osm_tags([c], tmp_path)
    rows, qs = g.review_candidates([c], entity(), {})
    assert rows[0]['status'] != 'ready' and not qs
    if change == 'existing_qid': assert c['wikidata_id'] == 'Q99'
    elif change in {'code', 'name'}: assert c['wikidata_id'] == 'Q701512'
    else: assert c['wikidata_id'] is None


@pytest.mark.parametrize('claims,status', [
    ([claim()], 'existing'),
    ([claim('4822')], 'conflict'),
    ([claim(),claim('4822')], 'conflict'),
    ([claim(rank='deprecated')], 'conflict'),
    ([{'mainsnak':{'snaktype':'novalue'}}], 'conflict'),
    ([{'mainsnak':{'snaktype':'somevalue'}}], 'conflict'),
])
def test_existing_statements_are_preserved(claims,status):
    rows,qs=g.review_candidates([candidate()],entity(claims={'P3866':claims}),{})
    assert rows[0]['status']==status
    assert not qs


@pytest.mark.parametrize('e',[{}, {'id':'Q701512','missing':''}, {'id':'Q123','claims':{}}, {'id':'Q701512','redirect':'Q123','claims':{}}])
def test_unknown_or_redirected_item_is_not_treated_as_missing_property(e):
    rows,qs=g.review_candidates([candidate()],{'Q701512':e},{})
    assert rows[0]['status']=='unavailable'
    assert not qs


def test_cross_import_conflicts_and_duplicate_statements():
    c=candidate(); duplicate={**c,'river_id':'Q123'}
    rows,qs=g.review_candidates([c,duplicate],entity(),{})
    assert [r['status'] for r in rows]==['ready','duplicate']
    assert qs.count('\n')==1
    other={**duplicate,'wikidata_id':'Q123'}
    rows,qs=g.review_candidates([c,other],{**entity(),**entity('Q123')},{})
    assert all(r['status']=='conflict' for r in rows)
    assert not qs
    rows,qs=g.review_candidates([c],entity(),{'482':{'Q123'}})
    assert rows[0]['reason']=='code_already_assigned_to_other_wikidata_item'
    assert rows[0]['code_owners']=='Q123'
    assert not qs


def test_confirmation_flag_alone_cannot_authorize_export():
    c=candidate();c.pop('official')
    rows,qs=g.review_candidates([c],entity(),{})
    assert rows[0]['status']=='review'
    assert not qs


def test_csv_escapes_formula_and_preserves_identifier():
    c=candidate();c['name']='=HYPERLINK("evil")'
    rows,_=g.review_candidates([c],entity(),{})
    parsed=list(csv.DictReader(io.StringIO(g.review_csv(rows))))[0]
    assert parsed['name'].startswith("'=")
    assert parsed['gkz']=='482'


def test_index_only_current_import_and_legacy_report(tmp_path):
    publish_catchment(tmp_path,'Q701512',{'gkz':'482'})
    assert g.load_candidates(tmp_path)[0]['reason']=='legacy_import_requires_reimport'
    current=publish_catchment(tmp_path,'Q701512',{'gkz_candidates':[candidate()]})
    assert len(g.load_candidates(tmp_path))==1
    assert g.load_candidates(tmp_path)[0]['confirmation']=='confirmed'
    index={'schema_version':1,'rivers':{'Q701512':'../../bad.json'}}
    (tmp_path/'catchments-index.json').write_text(json.dumps(index))
    with pytest.raises(ValueError,match='path'):g.load_candidates(tmp_path)


class Session:
    def __init__(self, body):self.body=body;self.calls=[]
    def get(self,url,**kwargs):self.calls.append((url,kwargs));return self
    def raise_for_status(self):pass
    def json(self):return self.body


def test_api_batches_and_fails_on_incomplete_or_error_response(monkeypatch):
    monkeypatch.setattr(g.time, "sleep", lambda seconds: None)
    entities={f'Q{i}':{'id':f'Q{i}','claims':{}} for i in range(1,102)}
    s=Session({'entities':entities})
    assert len(g.fetch_entities(entities,s))==101
    assert len(s.calls)==3
    assert all(len(call[1]['params']['ids'].split('|'))<=50 for call in s.calls)
    assert all(call[1]['params']['redirects']=='no' for call in s.calls)
    for response in ({'error':{'code':'maxlag'}},{'entities':{}}):
        with pytest.raises(ValueError):g.fetch_entities(['Q1'],Session(response))
    with pytest.raises(ValueError):g.fetch_entities(['bad'],s)


def test_ownership_query_and_validation():
    s=Session({'results':{'bindings':[{'item':{'value':'http://www.wikidata.org/entity/Q1'},'code':{'value':'482'}}]}})
    assert g.fetch_code_owners(['482'],s)=={'482':{'Q1'}}
    with pytest.raises(ValueError):g.fetch_code_owners(['482" bad'],s)
    with pytest.raises(ValueError):g.fetch_code_owners(['482'],Session({}))


def test_cli_no_writes_on_read_failure(tmp_path,monkeypatch,capsys):
    out=tmp_path/'dist';publish_catchment(out,'Q701512',{'gkz_candidates':[candidate()]})
    review=tmp_path/'review.csv'; qs=tmp_path/'qs.txt'
    review.write_text('previous');qs.write_text('previous')
    monkeypatch.setattr('sys.argv',['export','--output',str(out),'--review',str(review),'--quickstatements',str(qs)])
    def fail(ids):raise ValueError('read failed')
    monkeypatch.setattr(g,'fetch_entities',fail)
    with pytest.raises(SystemExit) as exc:g.main()
    assert exc.value.code==1
    assert review.read_text()==qs.read_text()=='previous'
    assert 'read failed' in capsys.readouterr().err


def test_cli_success_and_distinct_paths(tmp_path,monkeypatch,capsys):
    out=tmp_path/'dist';publish_catchment(out,'Q701512',{'gkz_candidates':[candidate()]})
    review=tmp_path/'review.csv'; qs=tmp_path/'qs.txt'
    argv=['export','--output',str(out),'--review',str(review),'--quickstatements',str(qs)]
    monkeypatch.setattr('sys.argv',argv)
    monkeypatch.setattr(g,'fetch_entities',lambda ids:entity())
    monkeypatch.setattr(g,'fetch_code_owners',lambda codes:{})
    g.main()
    assert qs.read_text().startswith('Q701512|P3866|"482"')
    assert 'ready=1' in capsys.readouterr().out
    monkeypatch.setattr('sys.argv',argv[:-1]+[str(review)])
    with pytest.raises(SystemExit):g.main()


def test_import_persists_evidence_for_later_export_and_osm_only_rivers(tmp_path,monkeypatch):
    from shapely.geometry import box, mapping
    from flussdiagramme import catchments
    raw, model = fixture()
    raw.update(type='FeatureCollection')
    raw['features'][0].update(type='Feature', geometry=mapping(box(10,51,11,52)))
    source=tmp_path/'raw.json';source.write_text(json.dumps(raw))
    output=tmp_path/'dist'
    for identity in ('Q701512','R1'):
        river=copy.deepcopy(model)
        if identity=='R1':
            river['river_id']='R1';river['wikidata_id']=None
            river['metadata']['osm_objects'][0]['tags'].pop('wikidata')
        path=output/'rivers'/identity/'river.json';path.parent.mkdir(parents=True)
        path.write_text(json.dumps(river))
        monkeypatch.setattr('sys.argv',['import','--output',str(output),'--river-id',identity,'--gkz','482','--input',str(source)])
        catchments.main()
    candidates=g.load_candidates(output)
    assert len(candidates)==2
    assert all(g._confirmed(c) for c in candidates)
    rows,qs=g.review_candidates(candidates,entity(),{})
    assert {r['status'] for r in rows}=={'ready','no_wikidata'}
    assert qs.count('\n')==1


@pytest.mark.parametrize('date_value',['20261004','tomorrow','2999-01-01'])
def test_invalid_or_future_source_date_blocks_export(date_value):
    c=candidate();c['source']['retrieved']=date_value
    rows,qs=g.review_candidates([c],entity(),{})
    assert rows[0]['status']=='review'
    assert not qs


class SequenceSession:
    def __init__(self, responses):self.responses=iter(responses);self.calls=[]
    def get(self,url,**kwargs):
        self.calls.append((url,kwargs))
        return next(self.responses)


class Response:
    def __init__(self, body, status=200, headers=None):
        self.body=body;self.status_code=status;self.headers=headers or {}
    def json(self):return self.body
    def raise_for_status(self):
        if self.status_code >= 400:
            raise g.requests.HTTPError(str(self.status_code))


def test_interactive_read_omits_maxlag_and_batch_can_opt_in():
    s=Session({'entities':entity('Q1')})
    g.fetch_entities(['Q1'],s)
    assert 'maxlag' not in s.calls[0][1]['params']
    g.fetch_entities(['Q1'],s,maxlag=5)
    assert s.calls[1][1]['params']['maxlag']==5
    with pytest.raises(ValueError):g.fetch_entities(['Q1'],s,maxlag=-1)


def test_user_reported_queryservice_lag_is_retried_without_partial_results(monkeypatch,capsys):
    sleeps=[];monkeypatch.setattr(g.time,'sleep',sleeps.append)
    reported={'error':{'code':'maxlag','host':'wdqs1016','lag':9.05,'queryserviceLag':543}}
    s=SequenceSession([Response(reported,headers={'Retry-After':'7'}),Response({'entities':entity('Q1')})])
    assert g.fetch_entities(['Q1'],s)==entity('Q1')
    assert sleeps==[7]
    assert len(s.calls)==2
    assert 'neuer Versuch' in capsys.readouterr().err


@pytest.mark.parametrize('status',[429,503])
def test_throttled_ownership_query_observes_retry_after(monkeypatch,status):
    sleeps=[];monkeypatch.setattr(g.time,'sleep',sleeps.append)
    s=SequenceSession([Response({},status,{'Retry-After':'8'}),Response({'results':{'bindings':[]}})])
    assert g.fetch_code_owners(['482'],s)=={}
    assert sleeps==[8]


def test_permanent_lag_stops_after_three_attempts(monkeypatch):
    sleeps=[];monkeypatch.setattr(g.time,'sleep',sleeps.append)
    s=SequenceSession([Response({'error':{'code':'maxlag'}}) for _ in range(3)])
    with pytest.raises(ValueError,match='drei Versuchen'):g.fetch_entities(['Q1'],s)
    assert len(s.calls)==3
    assert sleeps==[5,10]


def test_long_retry_after_does_not_retry_early(monkeypatch):
    sleeps=[];monkeypatch.setattr(g.time,'sleep',sleeps.append)
    s=SequenceSession([Response({},429,{'Retry-After':'120'})])
    with pytest.raises(ValueError,match='längere Pause'):g.fetch_code_owners(['482'],s)
    assert len(s.calls)==1
    assert sleeps==[]


def test_proxy_timeout_is_not_repeated(monkeypatch):
    sleeps=[];monkeypatch.setattr(g.time,'sleep',sleeps.append)
    s=SequenceSession([Response({},503)])
    with pytest.raises(g.requests.HTTPError):g.fetch_code_owners(['482'],s)
    assert len(s.calls)==1
    assert sleeps==[]


@pytest.mark.parametrize('name,code,object_id,kennung', [
    ('Abzucht','48214',2230,'g'),
    ('Weddebach','48236',2248,'g'),
    ('Brückenbach','48272',2275,'g'),
    ('Ohebach','48232',2244,'be'),
    ('Thiedebach','48274',2277,'be'),
    ('Bickgraben','48292',2302,'be'),
])
def test_live_nlwkn_records_with_no_section_text_are_valid_evidence(name,code,object_id,kennung):
    # Attributes observed in the official service; Wikidata absence is synthetic.
    raw,river=fixture()
    raw['features'][0]['properties'].update(objectid=object_id,gkz=code,gwz=code,gew_name=name,gew_abschn=None,kennung=kennung)
    river['name']=name
    river['metadata']['osm_objects'][0]['tags']['ref:fgkz']=code
    cs=[{**c,'river_id':'Q701512'} for c in g.build_candidates(raw,river,code)]
    rows,qs=g.review_candidates(cs,entity(),{})
    assert rows[0]['status']=='ready'
    assert f'|P3866|"{code}"|' in qs
    assert f'objectIds={object_id}' in rows[0]['source_url']


def test_name_mismatch_preserves_actual_official_name_and_reference():
    raw,river=fixture()
    raw['features'][0]['properties']['gew_name']='Kanal-Ilse'
    river['name']='Ilse'
    cs=[{**c,'river_id':'Q701512'} for c in g.build_candidates(raw,river,'482')]
    rows,qs=g.review_candidates(cs,entity(),{})
    assert rows[0]['reason']=='official_name_mismatch'
    assert rows[0]['official_name']=='Kanal-Ilse'
    assert 'objectIds=429' in rows[0]['source_url']
    assert not qs


@pytest.mark.parametrize('change,reason',[('missing','official_code_missing'),('duplicate','ambiguous_official_code'),('gwz','official_watercourse_code_mismatch')])
def test_official_code_failures_are_distinguishable(change,reason):
    raw,river=fixture()
    if change=='missing':raw['features']=[]
    if change=='duplicate':raw['features']*=2
    if change=='gwz':raw['features'][0]['properties']['gwz']='4822'
    cs=[{**c,'river_id':'Q701512'} for c in g.build_candidates(raw,river,'482')]
    rows,qs=g.review_candidates(cs,entity(),{})
    assert rows[0]['reason']==reason
    assert not qs


def gose_conflict():
    raw,river=fixture()
    p=raw['features'][0]['properties'];p.update(objectid=2230,gkz='48214',gwz='48214',gew_name='Abzucht')
    river.update(name='Abzucht',wikidata_id='Q336685')
    river['metadata']['osm_objects'][0]['tags'].update(wikidata='Q336685',**{'ref:fgkz':'48214'})
    cs=[{**c,'river_id':'Q701512'} for c in g.build_candidates(raw,river,'48214')]
    entities={
        'Q336685':{'id':'Q336685','labels':{'de':{'value':'Abzucht'}},'claims':{'P3866':[{**claim('48214'),'id':'Q336685$statement'}]}},
        'Q464715':{'id':'Q464715','labels':{'de':{'value':'Gose'}},'claims':{'P3866':[{**claim('48214'),'id':'Q464715$statement'}]}},
    }
    official={'source':raw['source'],'features':[{'properties':{'objectid':4252,'gkz':'482144','gwz':'482144','gew_name':'Gose'}}]}
    return cs,entities,{'48214':{'Q336685','Q464715'}},official


def test_gose_conflict_explains_correct_target_wrong_other_item_and_possible_replacement():
    cs,entities,owners,official=gose_conflict()
    rows,qs=g.review_candidates(cs,entities,owners)
    g.explain_rows(rows,cs,entities,official)
    assert not qs
    assert rows[0]['existing_values']=='48214'
    assert 'Gose (Q464715): unbestätigter Namenstreffer 482144' in rows[0]['action']
    details=json.loads(rows[0]['code_owner_details'])
    gose=next(d for d in details if d['wikidata_id']=='Q464715')
    assert gose['statement_ids']==['Q464715$statement']
    assert gose['suggestions'][0]['verified'] is False
    report=g.conflict_report(rows)
    assert 'Gose (Q464715)' in report
    assert 'https://www.wikidata.org/wiki/Q464715#P3866' in report
    assert 'objectIds=4252' in report
    assert 'unbestätigter Namenstreffer 482144' in report
    assert 'Nur Namenstreffer' in report
    assert 'keine Änderung daran vorgeschlagen' in report


def test_confirmed_alternative_uses_exact_osm_evidence_and_stays_out_of_quickstatements():
    cs,entities,owners,official=gose_conflict()
    raw,river=fixture()
    raw['features'][0]['properties'].update(objectid=4252,gkz='482144',gwz='482144',gew_name='Gose')
    river.update(name='Gose',wikidata_id='Q464715')
    river['metadata']['osm_objects'][0]['tags'].update(wikidata='Q464715',**{'ref:fgkz':'482144'})
    cs += [{**c,'river_id':'Q464715'} for c in g.build_candidates(raw,river,'482144')]
    rows,qs=g.review_candidates(cs,entities,owners)
    g.explain_rows(rows,cs,entities)
    gose=next(d for d in json.loads(rows[0]['code_owner_details']) if d['wikidata_id']=='Q464715')
    assert gose['suggestions'][0]['verified'] is True
    assert not qs


def test_conflict_without_evidence_never_invents_replacement():
    cs,entities,owners,_=gose_conflict()
    rows,_=g.review_candidates(cs,entities,owners)
    g.explain_rows(rows,cs,entities)
    assert 'kein eindeutiger Ersatzwert belegt' in rows[0]['action']
    assert all(not d['suggestions'] for d in json.loads(rows[0]['code_owner_details']))


def test_stale_query_service_owner_does_not_suggest_changing_item():
    cs,entities,owners,official=gose_conflict()
    entities['Q464715']['claims']['P3866']=[claim('482144')]
    rows,_=g.review_candidates(cs,entities,owners)
    g.explain_rows(rows,cs,entities,official)
    assert 'aktuelle Item-Abfrage bestätigt diese Aussage nicht' in rows[0]['action']
    assert 'P3866 48214 →' not in rows[0]['action']


def test_multiple_official_name_matches_remain_ambiguous():
    cs,entities,owners,official=gose_conflict()
    official['features'].append({'properties':{'objectid':999,'gkz':'123','gwz':'123','gew_name':'Gose'}})
    rows,_=g.review_candidates(cs,entities,owners)
    g.explain_rows(rows,cs,entities,official)
    assert 'kein eindeutiger Ersatzwert belegt' in rows[0]['action']
    assert 'P3866 48214 →' not in rows[0]['action']


def test_official_lookup_sql_quotes_and_service_errors():
    s=Session({'features':[{'attributes':{'objectid':1,'gkz':'123','gwz':'123','gew_name':"O'Brien"}}]})
    data=g.fetch_official_names(["O'Brien"],s)
    assert s.calls[0][1]['params']['where']=="gew_name IN ('O''Brien')"
    assert data['features'][0]['properties']['gwz']=='123'
    with pytest.raises(ValueError):g.fetch_official_names(['Gose'],Session({'error':{'message':'failed'}}))


def test_cli_conflict_report_fetches_other_items_and_uses_cached_official_input(tmp_path,monkeypatch,capsys):
    cs,entities,owners,official=gose_conflict()
    out=tmp_path/'dist';publish_catchment(out,'Q701512',{'gkz_candidates':cs})
    raw=tmp_path/'raw.json';raw.write_text(json.dumps(official))
    review=tmp_path/'review.csv';qs=tmp_path/'qs.txt'
    monkeypatch.setattr('sys.argv',['export','--output',str(out),'--review',str(review),'--quickstatements',str(qs),'--official-input',str(raw)])
    calls=[]
    def fetch(ids):
        calls.append(set(ids));return {qid:entities[qid] for qid in ids}
    monkeypatch.setattr(g,'fetch_entities',fetch)
    monkeypatch.setattr(g,'fetch_code_owners',lambda codes:owners)
    g.main()
    assert calls==[{'Q336685'},{'Q464715'}]
    assert qs.read_text()==''
    assert 'unbestätigter Namenstreffer 482144' in review.with_suffix('.conflicts.md').read_text()
    assert 'Gose (Q464715)' in capsys.readouterr().out
    parsed=list(csv.DictReader(io.StringIO(review.read_text())))[0]
    assert 'unbestätigter Namenstreffer 482144' in parsed['action']


def test_optional_official_failure_reports_it_without_fabricating_correction(tmp_path,monkeypatch):
    cs,entities,owners,_=gose_conflict()
    out=tmp_path/'dist';publish_catchment(out,'Q701512',{'gkz_candidates':cs})
    review=tmp_path/'review.csv';qs=tmp_path/'qs.txt'
    monkeypatch.setattr('sys.argv',['export','--output',str(out),'--review',str(review),'--quickstatements',str(qs)])
    monkeypatch.setattr(g,'fetch_entities',lambda ids:{qid:entities[qid] for qid in ids})
    monkeypatch.setattr(g,'fetch_code_owners',lambda codes:owners)
    def fail(names):raise ValueError('service unavailable')
    monkeypatch.setattr(g,'fetch_official_names',fail)
    g.main()
    assert 'service unavailable' in review.with_suffix('.conflicts.md').read_text()
    assert qs.read_text()==''


def test_report_path_cannot_collide_with_export_or_overwrite_official_source(tmp_path,monkeypatch):
    out=tmp_path/'dist';out.mkdir()
    raw=tmp_path/'raw.json';raw.write_text('preserve')
    monkeypatch.setattr('sys.argv',['export','--output',str(out),'--review',str(tmp_path/'review.csv'),'--quickstatements',str(tmp_path/'qs.txt'),'--conflicts',str(raw),'--official-input',str(raw)])
    with pytest.raises(SystemExit):g.main()
    assert raw.read_text()=='preserve'


def test_deprecated_wrong_value_and_existing_replacement_are_not_proposed_again():
    cs,entities,owners,official=gose_conflict()
    entities['Q464715']['claims']['P3866'][0]['rank']='deprecated'
    entities['Q464715']['claims']['P3866'].append(claim('482144'))
    rows,_=g.review_candidates(cs,entities,owners)
    g.explain_rows(rows,cs,entities,official)
    assert 'steht nur in veralteten Aussagen' in rows[0]['action']
    assert '482144 bereits vorhanden' in rows[0]['action']
    assert 'keine erneute Korrektur' in rows[0]['action']
    assert 'P3866 48214 →' not in rows[0]['action']
    report=g.conflict_report(rows)
    assert '482144 (normal)' in report
    assert '48214 (deprecated)' in report


def test_existing_replacement_does_not_generate_duplicate_addition_instruction():
    cs,entities,owners,official=gose_conflict()
    entities['Q464715']['claims']['P3866'].append(claim('482144'))
    rows,_=g.review_candidates(cs,entities,owners)
    g.explain_rows(rows,cs,entities,official)
    assert 'Ersatzwert 482144 bereits vorhanden' in rows[0]['action']
    assert 'zusätzliche aktive Aussage P3866=48214 prüfen' in rows[0]['action']
    assert 'P3866 48214 →' not in rows[0]['action']


def test_diagnostics_group_shared_code_and_preserve_export_decisions():
    cs,entities,owners,official=gose_conflict()
    cs.append({**cs[0],'wikidata_id':'Q464715','name':'Gose'})
    before,statements=g.review_candidates(cs,entities,owners)
    statuses=[(r['status'],r['reason']) for r in before]
    g.explain_rows(before,cs,entities,official)
    assert [(r['status'],r['reason']) for r in before]==statuses
    assert not statements
    assert g.review_candidates(cs,entities,owners)[1]==statements
    report=g.conflict_report(before)
    assert report.count('## P2 · GKZ 48214')==1
    assert '2 Prüfzeilen in 1 GKZ-Gruppen' in report
    assert 'https://www.openstreetmap.org/relation/' in report
    assert 'conflict_categories' in g.review_csv(before)


@pytest.mark.parametrize('hint', ['duplicate', 'section', 'structure', 'mismatch', 'deprecated', 'redirect'])
def test_diagnostics_are_evidence_limited_and_never_enable_import(hint):
    cs,entities,owners,_=gose_conflict()
    redirects={}
    if hint=='duplicate':entities['Q464715']['labels']['de']['value']='Abzucht'
    elif hint=='section':entities['Q464715']['claims']['P403']=[{'rank':'normal','mainsnak':{'datavalue':{'value':{'id':'Q336685'}}}}]
    elif hint=='structure':entities['Q336685']['labels']['de']['value']='Glane-Durchlass'
    elif hint=='mismatch':entities['Q336685']['claims']['P3866']=[claim('123')]
    elif hint=='deprecated':entities['Q464715']['claims']['P3866'][0]['rank']='deprecated'
    else:
        entities['Q464715']={'id':'Q464715','missing':''}
        redirects={'Q464715':'Q123'}
    expected={'duplicate':'duplicate_hint','section':'section_hint','structure':'object_identity_hint','mismatch':'value_mismatch','deprecated':'stale_data','redirect':'redirected_item'}[hint]
    rows,qs=g.review_candidates(cs,entities,owners)
    g.explain_rows(rows,cs,entities,redirects=redirects)
    assert expected in rows[0]['conflict_categories']
    assert not qs and rows[0]['status']=='conflict'
    assert all(f['evidence'] and f['action'] for f in json.loads(rows[0]['diagnostic_details']))


def test_redirect_lookup_does_not_rewrite_entities_or_export_identity():
    entities={'Q1':{'id':'Q1','missing':''},'Q2':{'id':'Q2','claims':{}}}
    s=Session({'entities':{'Q1':{'id':'Q3','redirects':{'from':'Q1','to':'Q3'}}}})
    assert g.fetch_redirects(entities,s,maxlag=5)=={'Q1':'Q3'}
    assert 'missing' in entities['Q1']
    assert s.calls[0][1]['params']['ids']=='Q1'
    assert s.calls[0][1]['params']['redirects']=='yes'
    assert s.calls[0][1]['params']['maxlag']==5
    with pytest.raises(ValueError):g.fetch_redirects(entities,Session({'entities':{}}))


def test_ready_export_remains_identical_after_diagnostics():
    raw,river=fixture()
    cs=[{**c,'river_id':'Q701512'} for c in g.build_candidates(raw,river,'482')]
    rows,qs=g.review_candidates(cs,entity(),{})
    g.explain_rows(rows,cs,entity())
    assert rows[0]['status']=='ready' and qs
    assert rows[0]['conflict_categories']==''
    assert g.review_candidates(cs,entity(),{})[1]==qs


def test_report_displays_stored_official_attributes_without_deriving_codes():
    cs,entities,owners,_=gose_conflict()
    cs[0]['osm_codes']=['48214','482144']
    cs[0]['official'].update(gkz='4821401',gwz='48214',gew_abschn='Oberlauf | <Abschnitt>',objectid=2230)
    entities['Q336685']['claims']['P3866'].append({**claim('111'),'rank':'deprecated'})
    rows,qs=g.review_candidates(cs,entities,owners)
    g.explain_rows(rows,cs,entities)
    report=g.conflict_report(rows)
    assert '| OSM-Kennzahl ref:fgkz | 48214;482144 |' in report
    assert '| Amtliche Gebietskennzahl gkz | 4821401 |' in report
    assert '| Amtliche Gewässerkennzahl gwz | 48214 |' in report
    assert '| Amtlicher Abschnitt gew_abschn | Oberlauf \\| &lt;Abschnitt&gt; |' in report
    assert '| Amtliche Datensatz-ID objectid | 2230 |' in report
    assert '| Aktive Wikidata-Kennzahlen P3866 | 48214 |' in report
    assert rows[0]['existing_values']=='48214;111'
    parsed=list(csv.DictReader(io.StringIO(g.review_csv(rows))))[0]
    assert parsed['official_gkz']=='4821401' and parsed['official_gwz']=='48214'
    assert parsed['active_values']=='48214'
    assert not qs


@pytest.mark.parametrize('entity_value', [{}, {'id':'Q336685','missing':''}, {'id':'Q336685','claims':{}}])
def test_report_distinguishes_unknown_entity_from_no_active_claim(entity_value):
    cs,entities,owners,_=gose_conflict()
    entities['Q336685']=entity_value
    cs[0]['official']={}
    rows,qs=g.review_candidates(cs,entities,owners)
    g.explain_rows(rows,cs,entities)
    report=g.conflict_report(rows)
    expected='keine aktive Aussage' if 'claims' in entity_value else 'nicht vollständig verfügbar'
    assert f'| Aktive Wikidata-Kennzahlen P3866 | {expected} |' in report
    assert '| Amtliche Gewässerkennzahl gwz | nicht gespeichert |' in report
    assert '| Amtliche Gebietskennzahl gkz | nicht gespeichert |' in report
    assert not qs


def test_evidence_columns_do_not_change_confirmed_export():
    raw,river=fixture()
    cs=[{**c,'river_id':'Q701512'} for c in g.build_candidates(raw,river,'482')]
    rows,before=g.review_candidates(cs,entity(),{})
    assert rows[0]['status']=='ready'
    g.explain_rows(rows,cs,entity())
    assert rows[0]['osm_codes']==rows[0]['official_gkz']==rows[0]['official_gwz']=='482'
    assert g.review_candidates(cs,entity(),{})[1]==before


def test_cli_defaults_use_configured_catchments(tmp_path, monkeypatch):
    site = tmp_path / "dist" / "site"
    publish_catchment(site, "Q701512", {"gkz_candidates": [candidate()]})
    (site / "manifest.json").write_text('{"rivers":[]}')
    (tmp_path / 'config').mkdir(exist_ok=True)
    (tmp_path / "config/build.local.conf").write_text("BUILD_OUTPUT=dist\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FLUSSDIAGRAMME_CONFIG", raising=False)
    monkeypatch.setattr("sys.argv", ["flussdiagramme-wikidata-gkz-export"])
    monkeypatch.setattr(g, "fetch_entities", lambda ids: entity())
    monkeypatch.setattr(g, "fetch_code_owners", lambda codes: {})

    g.main()
    assert (tmp_path / "gkz.qs").read_text().startswith('Q701512|P3866|"482"')
    assert (tmp_path / "gkz-review.csv").is_file()
