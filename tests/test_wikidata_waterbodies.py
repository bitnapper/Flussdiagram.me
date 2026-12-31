import json
from copy import deepcopy

import pytest

from flussdiagramme.model import RiverModel, MouthReceiver
from flussdiagramme.wikidata_waterbodies import load_import_model
from flussdiagramme.wikidata_tributaries import build_export, main as export_main, recursive_models, export_models
from flussdiagramme.wikidata_import import build_import_proposal, proposal_to_quickstatements, main as import_main


def test_lake_flow_sources_only_add_the_missing_source(tmp_path):
    _, model, entities = fixture(tmp_path)
    def snak(value):
        return {'snaktype': 'value', 'datavalue': {'value': value}}

    def claim(qid, *sources):
        return {'rank': 'normal', 'mainsnak': snak({'id': qid}),
                'references': [{'snaks': source} for source in sources]}

    diagram = {'P854': [snak('https://www.flussdiagram.me/rivers/Q400.html')]}
    osm = {'P854': [snak('https://www.openstreetmap.org/relation/900')]}
    entities['Q100']['claims'] = {
        'P200': [claim('Q300', {'P248': [snak({'id': 'Q936'})]}), claim('Q400', diagram, osm)],
        'P201': [claim('Q400', diagram)],
    }
    lines, _ = build_export(model, entities, diagram_retrieved='2026-10-10', osm_retrieved='2026-10-09')
    assert [line for line in lines if line.startswith(('Q100|P200|', 'Q100|P201|'))] == [
        'Q100|P200|Q300|S854|"https://flussdiagram.me/#wikidata=Q300"|S813|+2026-10-10T00:00:00Z/11',
        'Q100|P201|Q400|S248|Q936|S402|"900"|S813|+2026-10-09T00:00:00Z/11',
    ]


def fixture(tmp_path):
    lake={'entity_kind':'waterbody','river_id':'Q100','wikidata_id':'Q100','name':'See',
          'metadata':{'osm_objects':[{'object_type':'relation','osm_id':900,'roles':['main'],'tags':{'natural':'water'}}]},
          'connections':[{'river_id':id,'name':name} for id,name in [('Q300','Bach'),('Q400','Durchfluss'),('W500','Neuer Bach')]],
          'diagram':{'ports':[{'river_id':id,'name':name,'direction':direction,'evidence':'directed_boundary_crossing',
                               'lon':10.,'lat':51.} for id,name,direction in [('Q300','Bach','inflow'),('Q400','Durchfluss','inflow'),
                                                                            ('Q400','Durchfluss','outflow'),('W500','Neuer Bach','inflow')]]}}
    path=tmp_path/'waterbodies/Q100/waterbody.json';path.parent.mkdir(parents=True);path.write_text(json.dumps(lake))
    for id,way,relation in [('Q300',30,930),('Q400',40,None),('W500',500,None)]:
        objects=[{'object_type':'way','osm_id':way,'roles':['main'],'tags':{'waterway':'stream','name':'Neuer Bach' if id=='W500' else id}}]
        if relation:objects.append({'object_type':'relation','osm_id':relation,'roles':['main'],'tags':{'waterway':'stream'}})
        child=RiverModel(wikidata_id=id,name=id,source_node_id=9,mouth_node_id=5,main_path=[9,5],main_length_km=1,
                         mouth_receiver=MouthReceiver('relation',900,'See','lake') if id!='Q400' else MouthReceiver('way',88,'Fluss','river'),
                         metadata={'osm_objects':objects})
        dest=tmp_path/'rivers'/id;dest.mkdir(parents=True);(dest/'river.json').write_text(json.dumps(child.as_dict()))
        (dest/(id+'.geojson')).write_text(json.dumps({'features':[{'properties':{'feature_type':'main_stem','coordinate_order':'source_to_mouth'},
            'geometry':{'type':'LineString','coordinates':[[10,52],[10.1,51.1]]}}]}))
    model=load_import_model(path)
    entities={id:{'id':id,'claims':{}} for id in ['Q100','Q300','Q400']}
    return path,model,entities


def test_lake_exports_inflows_and_relations_without_repointing_through_river(tmp_path):
    path,model,entities=fixture(tmp_path)
    before=deepcopy(entities)
    lines,rows=build_export(model,entities,osm_retrieved='2026-10-09')
    assert any(l.startswith('Q100|P200|Q300') for l in lines)
    assert any(l.startswith('Q100|P200|Q400') for l in lines)
    assert any(l.startswith('Q100|P201|Q400|S854|"https://flussdiagram.me/#wikidata=Q400"') for l in lines)
    assert not any(l.startswith('Q100|P201|Q300') for l in lines)
    assert any(l.startswith('Q300|P403|Q100|P625|@51.1/10.1') for l in lines)
    assert not any(l.startswith('Q400|P403') for l in lines)
    assert any(l.startswith('Q100|P402|"900"') for l in lines)
    assert any(l.startswith('Q300|P402|"930"') for l in lines)
    assert all('P2148' not in l and 'P3871' not in l and 'P974' not in l for l in lines)
    assert all('P625' not in l for l in lines if '|P200|' in l)
    assert any('durchfließenden' in r['reason'] for r in rows)
    assert entities==before


def test_existing_and_conflicting_relations_are_not_overwritten(tmp_path):
    _,model,entities=fixture(tmp_path)
    claim=lambda value,rank='normal':{'rank':rank,'mainsnak':{'snaktype':'value','datavalue':{'value':value}}}
    entities['Q100']['claims']['P402']=[claim('900')]
    entities['Q300']['claims']['P402']=[claim('999')]
    entities['Q300']['claims']['P403']=[claim({'id':'Q999'})]
    lines,rows=build_export(model,entities)
    assert not any('|P402|' in l for l in lines)
    assert not any(l.startswith('Q300|P403') for l in lines)
    assert any(r['property']=='P402' and r['status']=='review' for r in rows if r.get('property'))
    assert any(r['property']=='P402' and r['status']=='existing' for r in rows if r.get('property'))


def test_standing_water_way_id_requires_one_way_and_no_relation(tmp_path):
    _, model, entities = fixture(tmp_path)
    objects = model.metadata['osm_objects']
    objects.append({'object_type': 'way', 'osm_id': 901, 'roles': ['main'], 'tags': {'natural': 'water'}})
    lines, _ = build_export(model, entities)
    assert any(line.startswith('Q100|P402|"900"|') for line in lines)
    assert not any(line.startswith('Q100|P10689|') for line in lines)

    objects.remove(objects[0])
    lines, _ = build_export(model, entities, osm_retrieved='2026-10-09')
    expected = ('Q100|P10689|"901"|S248|Q936|S854|"https://www.openstreetmap.org/way/901"'
                '|S813|+2026-10-09T00:00:00Z/11')
    assert expected in lines
    proposal = build_import_proposal(model, '2026-10-09', entities=entities)
    assert expected in proposal['existing_item_quickstatements']

    entities['Q100']['claims']['P10689'] = [{'rank': 'normal', 'mainsnak': {
        'snaktype': 'value', 'datavalue': {'value': '901'}}}]
    lines, rows = build_export(model, entities)
    assert not any(line.startswith('Q100|P10689|') for line in lines)
    assert any(row.get('property') == 'P10689' and row['status'] == 'existing' for row in rows)

    entities['Q100']['claims'].clear()
    objects.append({'object_type': 'way', 'osm_id': 902, 'roles': ['main'], 'tags': {'natural': 'water'}})
    lines, rows = build_export(model, entities)
    assert not any(line.startswith('Q100|P10689|') for line in lines)
    assert any(row.get('property') == 'P10689' and row['status'] == 'review' for row in rows)


def test_new_lake_inflow_import_has_no_fake_kilometres_or_side(tmp_path):
    _,model,entities=fixture(tmp_path)
    proposal=build_import_proposal(model,'2026-10-09',entities=entities)
    assert len(proposal['tributaries'])==1
    item=proposal['tributaries'][0]
    assert item['name']=='Neuer Bach' and item['distance_from_mouth_km'] is None
    assert any(o.get('property')=='P200' for o in item['operations'])
    assert not any(o.get('property')=='P974' or any(q['property'] in {'P2148','P3871'} for q in o.get('qualifiers', [])) for o in item['operations'])
    assert 'CREATE' not in proposal_to_quickstatements(proposal)
    output=proposal_to_quickstatements(proposal,allow_unverified=True)
    assert 'CREATE\n' in output and 'Q100|P200|LAST' in output
    assert 'Q100|P402|"900"' in output


def test_lake_cli_and_recursive_models_use_existing_artifacts(tmp_path,monkeypatch):
    path,model,entities=fixture(tmp_path)
    monkeypatch.setattr('flussdiagramme.wikidata_tributaries.fetch_entities',lambda *args,**kwargs:entities)
    monkeypatch.setattr('flussdiagramme.wikidata_relations.fetch_owners',lambda *args,**kwargs:{})
    out,review=tmp_path/'out.qs',tmp_path/'review.md'
    assert export_main(['--river-json',str(path),'--quickstatements',str(out),'--review',str(review)])==0
    assert 'P200' in out.read_text()
    models,rows=recursive_models(model,path,tmp_path)
    assert {m.wikidata_id for m in models}=={'Q100','Q300','Q400','W500'}
    assert export_models(models,entities)[0]
    monkeypatch.setattr('flussdiagramme.wikidata_import.fetch_entities',lambda *args,**kwargs:entities)
    monkeypatch.setattr('sys.argv',['flussdiagramme-wikidata-import',str(path),'--output',str(tmp_path/'proposal.json')])
    assert import_main()==0
    proposal = json.loads((tmp_path/'proposal.json').read_text())
    assert any(line.startswith('Q100|P201|Q400|') for line in proposal['existing_item_quickstatements'])


def test_old_or_ambiguous_lake_inputs_are_reviewed(tmp_path):
    path,_,_=fixture(tmp_path)
    data=json.loads(path.read_text());data['diagram']['ports'].append(deepcopy(data['diagram']['ports'][0]));path.write_text(json.dumps(data))
    model=load_import_model(path)
    assert not any(b.river_id=='Q300' for b in model.branches)
    assert model.import_review_rows
    data.pop('diagram');path.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='--waterbody-diagrams'):
        load_import_model(path)


def test_lake_loader_protects_direct_child_inputs(tmp_path):
    path,_,_=fixture(tmp_path)
    with pytest.raises(ValueError,match='kollidierender'):
        load_import_model(path,protected_paths=[tmp_path/'rivers/Q300/river.json'])


def test_conflicting_source_identity_suppresses_relation_guess(tmp_path):
    from flussdiagramme.wikidata_waterbodies import relation_candidates
    _, model, _ = fixture(tmp_path)
    for obj in model.metadata['osm_objects']:
        if obj['object_type'] == 'relation' and obj['osm_id'] == 930:
            obj['tags']['wikidata'] = 'Q999'
    assert 'Q300' not in relation_candidates(model)


def test_deprecated_or_unknown_relation_requires_review(tmp_path):
    _, model, entities = fixture(tmp_path)
    for claim in [{'rank':'deprecated','mainsnak':{'snaktype':'value','datavalue':{'value':'900'}}},
                  {'rank':'normal','mainsnak':{'snaktype':'novalue'}}]:
        entities['Q100']['claims']['P402'] = [claim]
        lines, rows = build_export(model, entities)
        assert not any(line.startswith('Q100|P402') for line in lines)
        assert any(row['qid']=='Q100' and row.get('property')=='P402' and row['status']=='review' for row in rows)


def test_compressed_models_preserve_waterbody_connections(tmp_path):
    from flussdiagramme.detail_io import write_gzip_json
    path, expected, _ = fixture(tmp_path)
    entries = []
    for river in (tmp_path / 'rivers').glob('*/river.json'):
        identity = river.parent.name
        geometry = river.with_name(identity + '.geojson')
        compressed = river.with_suffix('.json.gz')
        write_gzip_json(compressed, dict(json.loads(river.read_text()), geojson=json.loads(geometry.read_text())))
        entries.append(dict(river_id=identity, artifacts=dict(browser_diagram=True,
                            river_json=compressed.relative_to(tmp_path).as_posix())))
        river.unlink()
        geometry.unlink()
    (tmp_path / 'manifest.json').write_text(json.dumps(dict(rivers=entries)))
    lake = path.with_suffix('.json.gz')
    write_gzip_json(lake, json.loads(path.read_text()))
    path.unlink()
    actual = load_import_model(lake)
    assert actual.branches == expected.branches
    assert actual.outflows == expected.outflows
