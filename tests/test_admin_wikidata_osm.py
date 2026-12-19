from xml.etree import ElementTree as ET

import pytest

from flussdiagramme import admin_wikidata_osm as export


def create(property_id, osm_id):
    return f'CREATE\nLAST|Lde|"Bach"\nLAST|{property_id}|"{osm_id}"\n'


def test_create_parser_uses_only_last_statements_in_create_blocks():
    statements = 'Q9|P402|"900"\nLAST|P10689|"100"\n' + create('P402', 20)
    statements += create('P10689', 20) + 'Q10|P10689|"101"\n'
    assert export.created_osm_objects(statements) == [('relation', '20'), ('way', '20')]


@pytest.mark.parametrize('statements', ['CREATE\n', create('P402', 20) * 2,
                                       create('P402', 20) + 'LAST|P10689|"20"\n'])
def test_unassignable_create_blocks_cannot_generate_an_osm_change(statements):
    with pytest.raises(ValueError):
        export.prepare_osm_change(statements)


def test_osm_change_keeps_versions_and_only_adds_unambiguous_missing_tags(monkeypatch):
    statements = create('P402', 20) + ''.join(create('P10689', n) for n in range(21, 28))
    owners = {'P402': {'20': {'Q200'}}, 'P10689': {
        '21': {'Q201'}, '22': {'Q202'}, '23': {'Q203'}, '24': {'Q204', 'Q300'},
        '26': {'Q206'}, '27': {'Q207'},
    }}

    def fetch_owners(ids, session, *, property_id):
        assert set(ids) == ({'20'} if property_id == 'P402' else set(map(str, range(21, 28))))
        return owners[property_id]

    def fetch_entities(qids, **kwargs):
        return {qid: {'id': qid, 'claims': {prop: [{
            'rank': 'deprecated' if qid == 'Q206' else 'normal',
            'mainsnak': {'snaktype': 'value', 'datavalue': {'value': ident}},
        }]}} for prop, records in owners.items() for ident, candidates in records.items()
                for qid in candidates if qid in qids}

    def fetch_objects(targets, session):
        assert targets == {
            ('relation', '20'): 'Q200', ('way', '21'): 'Q201', ('way', '22'): 'Q202',
            ('way', '23'): 'Q203', ('way', '27'): 'Q207',
        }
        xml = ET.fromstring('''<osm>
          <relation id="20" version="4"><member type="way" ref="21" role="main_stream"/>
            <tag k="name" v="Bach &amp; Graben"/></relation>
          <way id="21" version="8"><nd ref="110"/><nd ref="111"/><tag k="waterway" v="stream"/></way>
          <way id="22" version="19"><tag k="wikidata" v="Q202"/></way>
          <way id="23" version="20"><tag k="wikidata" v="Q999"/></way>
          <way id="27" version="3" visible="false"/>
        </osm>''')
        return {(node.tag, node.get('id')): node for node in xml}

    monkeypatch.setattr(export, 'fetch_owners', fetch_owners)
    monkeypatch.setattr(export, 'fetch_entities', fetch_entities)
    monkeypatch.setattr(export, 'search_osm_claims', lambda targets, session: set())
    monkeypatch.setattr(export, 'fetch_osm_objects', fetch_objects)

    result = export.prepare_osm_change(statements)
    assert result['count'] == 2
    root = ET.fromstring(result['osc'])
    assert root.tag == 'osmChange'
    relation, way = root.find('modify')
    assert set(root) == {root.find('modify')}
    assert relation.attrib == {'id': '20', 'version': '4'}
    assert relation.find('member').get('ref') == '21'
    assert relation.find("tag[@k='name']").get('v') == 'Bach & Graben'
    assert relation.find("tag[@k='wikidata']").get('v') == 'Q200'
    assert way.get('version') == '8'
    assert [node.get('ref') for node in way.findall('nd')] == ['110', '111']
    assert way.find("tag[@k='wikidata']").get('v') == 'Q201'
    messages = {row['osm_id']: row['message'] for row in result['rows']}
    assert 'Bereits' in messages['22']
    assert 'Q999' in messages['23']
    assert 'mehrdeutig' in messages['24']
    assert 'Suchindizes' in messages['25']
    assert 'nicht aktiv' in messages['26']
    assert 'nicht mehr verfügbar' in messages['27']


def test_osm_response_checks_the_requested_versioned_objects():
    class Response:
        def raise_for_status(self):
            pass

    response = Response()
    response.content = b'<osm><way id="21" version="3"/></osm>'
    assert set(export.osm_response(response, 'way', ['21'])) == {('way', '21')}
    with pytest.raises(ValueError, match='Unerwartetes'):
        export.osm_response(response, 'way', ['20'])
    response.content = b'<osm><way id="21" version="3"/><error>partial</error></osm>'
    with pytest.raises(ValueError, match='Unvollständige'):
        export.osm_response(response, 'way', ['21'])

@pytest.mark.parametrize('manual', [True, False])
def test_new_items_can_be_verified_without_the_sparql_index(monkeypatch, manual):
    statements = create('P402', 20) + create('P402', 30)
    def owners(ids, **kwargs):
        assert not manual
        return {}

    def search(session, url, params):
        assert not manual
        assert params['srsearch'] == 'haswbstatement:P402=20|P402=30'
        return {'query': {'search': [{'title': 'Q300'}, {'title': 'Q200'}]}}

    def entities(qids, **kwargs):
        assert set(qids) == ({'Q200', 'Q300', 'Q999'} if manual else {'Q200', 'Q300'})
        return {qid: {'id': qid, 'claims': {'P402': [{
            'rank': 'normal', 'mainsnak': {'snaktype': 'value', 'datavalue': {'value': ident}},
        }]}} for qid, ident in [('Q300', '30'), ('Q200', '20'), ('Q999', '99')] if qid in qids}

    def objects(targets, session):
        return {(kind, ident): ET.Element(kind, id=ident, version='1') for kind, ident in targets}

    monkeypatch.setattr(export, 'fetch_owners', owners)
    monkeypatch.setattr(export, '_read_json', search)
    monkeypatch.setattr(export, 'fetch_entities', entities)
    monkeypatch.setattr(export, 'fetch_osm_objects', objects)
    result = export.prepare_osm_change(statements, ['Q300', 'Q999', 'Q200'] if manual else None)

    assert result['count'] == 2
    assert result['unmatched_qids'] == (['Q999'] if manual else [])
    objects = ET.fromstring(result['osc']).findall('modify/relation')
    assert [(obj.get('id'), obj.find('tag').get('v')) for obj in objects] == [('20', 'Q200'), ('30', 'Q300')]
