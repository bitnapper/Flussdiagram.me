import copy
import csv
from datetime import date
import io
import json

import pytest

from riverfahrplan import wikidata_gkz as g
from riverfahrplan.catchments import prepare_catchment, publish_catchment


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
    from riverfahrplan import catchments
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
