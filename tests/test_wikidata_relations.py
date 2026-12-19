import json
import pytest
from flussdiagramme import wikidata_relations as r


def target(**changes):
    return dict(river_id='Q1', name='River', wikidata_id='Q1', relation_ids=['123'], relation_reason='', **changes)


def entity(claims=None):
    return {'Q1':{'id':'Q1', 'claims':claims or {}}}


def claim(value, rank='normal', snaktype='value'):
    return {'rank':rank, 'mainsnak':{'snaktype':snaktype, 'datavalue':{'value':value}}}


def test_missing_relation_exports_string_with_osm_reference_and_date():
    rows, qs = r.review([target()], entity(), {}, '2026-10-04')
    assert rows[0]['status'] == 'ready'
    assert qs == 'Q1|P402|"123"|S854|"https://www.openstreetmap.org/relation/123"|S813|+2026-10-04T00:00:00Z/11\n'


@pytest.mark.parametrize('claims,status', [([claim('123')],'existing'), ([claim('456')],'conflict'),
    ([claim('123','deprecated')],'conflict'), ([claim(None,snaktype='novalue')],'conflict'),
    ([claim('123'),claim('456')],'conflict')])
def test_existing_and_uncertain_statements_never_export(claims,status):
    rows,qs=r.review([target()],entity({'P402':claims}),{})
    assert rows[0]['status']==status and not qs


def test_other_item_or_duplicate_assignments_block_export():
    assert not r.review([target()],entity(),{'123':{'Q2'}})[1]
    other=target();other['wikidata_id']='Q2'
    rows,qs=r.review([target(),other],{**entity(),'Q2':{'id':'Q2','claims':{}}},{})
    assert not qs and all(z['status']=='conflict' for z in rows)
    rows,qs=r.review([target(),target()],entity(),{})
    assert len(qs.splitlines())==1 and rows[1]['status']=='duplicate'


def test_osm_identity_proof_and_relation_selection(tmp_path):
    p=tmp_path/'rivers/Q1/river.json';p.parent.mkdir(parents=True)
    c={'river_id':'Q1','name':'River','wikidata_id':'Q1','osm_objects':['relation/123','way/456']}
    assert r.targets([c],tmp_path)[0]['relation_reason']=='osm_evidence_unavailable'
    model={'metadata':{'osm_objects':[{'object_type':'relation','osm_id':123,'tags':{'wikidata':'Q1'}}]}}
    p.write_text(json.dumps(model))
    assert not r.targets([c],tmp_path)[0]['relation_reason']
    model['metadata']['osm_objects'][0]['tags']['wikidata']='Q2'
    p.write_text(json.dumps(model))
    t=r.targets([c],tmp_path)
    assert t[0]['relation_reason']=='unconfirmed_osm_wikidata_link' and not r.review(t,entity(),{})[1]
    c['osm_objects']=['way/456']
    assert r.targets([c],tmp_path)[0]['relation_reason']=='no_osm_relation'
    c['osm_objects']=['relation/123','relation/789']
    assert r.targets([c],tmp_path)[0]['relation_reason']=='ambiguous_osm_relation'


def test_gkz_conflict_does_not_block_independent_p402():
    t=target();t.update(confirmation='review',reason='official_name_mismatch')
    assert r.review([t],entity(),{})[0][0]['status']=='ready'


def test_invalid_entity_and_missing_identity_do_not_export():
    for e in [{},{'Q1':{'id':'Q1','missing':''}}, {'Q1':{'id':'Q1','redirect':True}}]:
        assert not r.review([target()],e,{})[1]
    t=target();t['wikidata_id']=''
    assert not r.review([t],entity(),{})[1]


def test_ownership_query_uses_p402_and_validates_response(monkeypatch):
    from flussdiagramme import wikidata_gkz as g
    calls=[]
    def read(session,url,params):
        calls.append(params['query'])
        return {'results':{'bindings':[{'code':{'value':'123'},'item':{'value':'http://www.wikidata.org/entity/Q2'}}]}}
    monkeypatch.setattr(g,'_read_json',read)
    assert r.fetch_owners(['123'])=={'123':{'Q2'}}
    assert '/prop/P402>' in calls[0] and 'P3866' not in calls[0]
    monkeypatch.setattr(g,'_read_json',lambda *args:{'results':{'bindings':[{'code':{'value':'999'}}]}})
    with pytest.raises(ValueError):r.fetch_owners(['123'])
