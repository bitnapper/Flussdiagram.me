from copy import deepcopy

import pytest

from riverfahrplan.model import RiverBranch, RiverModel
from riverfahrplan.wikidata_tributaries import build_export, main, review_markdown


def fixture():
    model = RiverModel(wikidata_id='Q100', name='Hauptfluss', source_node_id=9,
                       mouth_node_id=1, main_length_km=12.5, main_path=[9, 5, 1],
                       branches=[RiverBranch(way_id=300, kind='tributary', label='Bach',
                                             wikidata_id='Q300', junction_node_id=5,
                                             junction_km=3.4567, side='right',
                                             junction_lon=10.25, junction_lat=51.5)])
    entities = {qid: {'id': qid, 'claims': {}} for qid in ('Q100', 'Q300')}
    return model, entities


def export(model, entities, **kw):
    return build_export(model, entities, **({'diagram_retrieved': '2026-09-29',
                                           'osm_retrieved': '2026-09-28'} | kw))


def snak(value):
    return {'snaktype': 'value', 'datavalue': {'value': value}}


def claim(target, qualifiers=None):
    return {'id': 'Q100$statement', 'rank': 'normal', 'mainsnak': snak({'id': target}),
            'qualifiers': qualifiers or {}}


def complete(entities):
    entities['Q100']['claims']['P974'] = [claim('Q300', {
        'P2148': [snak({'amount': '+3.457', 'unit': 'http://www.wikidata.org/entity/Q828224'})],
        'P3871': [snak({'id': 'Q25303601'})]})]
    entities['Q300']['claims']['P403'] = [claim('Q100', {'P625': [snak({
        'latitude': 51.5, 'longitude': 10.25, 'globe': 'http://www.wikidata.org/entity/Q2'})]})]


def test_both_links_with_separate_sources_and_qualifiers():
    model, entities = fixture()
    before = deepcopy((model, entities))
    lines, rows = export(model, entities)
    assert len(lines) == 2
    assert lines[0].startswith('Q100|P974|Q300|P2148|+3.457UQ828224|P3871|Q25303601|')
    assert '#wikidata=Q100' in lines[0] and 'S813|+2026-09-29' in lines[0]
    assert 'P625' not in lines[0]
    assert lines[1].startswith('Q300|P403|Q100|P625|@51.5/10.25|S248|Q936|S11693|"5"|')
    assert '/node/5' in lines[1] and 'S813|+2026-09-28' in lines[1]
    assert all('CREATE' not in line for line in lines)
    assert (model, entities) == before
    assert 'keine amtliche Stationierung' in review_markdown(rows)


def test_repeat_and_missing_reverse_direction():
    model, entities = fixture()
    complete(entities)
    assert export(model, entities)[0] == []
    entities['Q300']['claims'].clear()
    assert len(export(model, entities)[0]) == 1
    assert export(model, entities)[0][0].startswith('Q300|P403')


def test_existing_statement_missing_qualifier_requires_manual_review():
    model, entities = fixture()
    entities['Q100']['claims']['P974'] = [claim('Q300')]
    lines, rows = export(model, entities)
    assert len(lines) == 1 and 'P403' in lines[0]
    assert rows[0]['status'] == 'review' and 'P2148' in rows[0]['reason']


@pytest.mark.parametrize('mutation', ['mouth', 'side', 'distance', 'deprecated', 'unknown', 'multiple'])
def test_conflicts_do_not_overwrite(mutation):
    model, entities = fixture()
    complete(entities)
    if mutation == 'mouth':
        entities['Q300']['claims']['P403'].append(claim('Q400'))
    else:
        c = entities['Q100']['claims']['P974'][0]
        if mutation == 'side':
            c['qualifiers']['P3871'] = [snak({'id': 'Q27834806'})]
        elif mutation == 'distance':
            c['qualifiers']['P2148'][0]['datavalue']['value']['amount'] = '+10'
        elif mutation == 'deprecated':
            c['rank'] = 'deprecated'
        elif mutation == 'unknown':
            c['mainsnak'] = {'snaktype': 'somevalue'}
        elif mutation == 'multiple':
            entities['Q100']['claims']['P974'].append(deepcopy(c))
    lines, rows = export(model, entities)
    assert not lines and any(r['status'] == 'review' for r in rows)


@pytest.mark.parametrize('mutation', ['missing', 'redirect', 'self', 'two_nodes', 'ambiguous'])
def test_invalid_identity_or_junction(mutation):
    model, entities = fixture()
    b = model.branches[0]
    if mutation == 'missing':
        entities['Q300'] = {'id': 'Q300', 'missing': ''}
    elif mutation == 'redirect':
        entities['Q300']['id'] = 'Q400'
    elif mutation == 'self':
        b.wikidata_id = 'Q100'
    elif mutation == 'two_nodes':
        model.branches.append(deepcopy(b))
        model.branches[1].junction_node_id = 6
    else:
        b.wikidata_id = 'Q300;Q400'
    lines, rows = export(model, entities)
    assert not lines and rows[0]['status'] == 'review'


@pytest.mark.parametrize('mutation', ['unknown_side', 'direction', 'date', 'coords', 'distance'])
def test_incomplete_evidence_blocks_only_affected_direction(mutation):
    model, entities = fixture()
    kwargs = {}
    if mutation == 'unknown_side':
        model.branches[0].side = None
    elif mutation == 'direction':
        model.metadata['qa_findings'] = [{'code': 'reversed_main_way'}]
    elif mutation == 'date':
        kwargs = {'diagram_retrieved': None}
    elif mutation == 'coords':
        model.branches[0].junction_lat = float('nan')
    else:
        model.branches[0].junction_km = float('inf')
    lines, rows = export(model, entities, **kwargs)
    assert len(lines) == 1 and any(row['status'] == 'review' for row in rows)


def test_excluded_kinds_and_deduplicated_junction():
    model, entities = fixture()
    for kind in ('side_channel', 'transfer', 'crossing'):
        other = deepcopy(model.branches[0])
        other.kind = kind
        model.branches.append(other)
    model.branches.append(deepcopy(model.branches[0]))
    assert len(export(model, entities)[0]) == 2


def test_missing_both_dates_and_invalid_date():
    model, entities = fixture()
    assert export(model, entities, diagram_retrieved=None, osm_retrieved=None)[0] == []
    with pytest.raises(ValueError):
        export(model, entities, osm_retrieved='2026-02-30')


def test_cli_does_not_overwrite_input(tmp_path):
    path = tmp_path / 'river.json'
    path.write_text('unchanged')
    with pytest.raises(SystemExit) as exc:
        main(['--river-json', str(path), '--review', str(path), '--quickstatements', str(tmp_path / 'out')])
    assert exc.value.code == 1 and path.read_text() == 'unchanged'


def test_left_bank_and_metre_equivalence():
    model, entities = fixture()
    model.branches[0].side = 'left'
    assert '|P3871|Q27834806|' in export(model, entities)[0][0]
    complete(entities)
    c = entities['Q100']['claims']['P974'][0]
    c['qualifiers']['P3871'] = [snak({'id': 'Q27834806'})]
    c['qualifiers']['P2148'] = [snak({'amount': '+3457', 'unit': 'http://www.wikidata.org/entity/Q11573'})]
    assert export(model, entities)[0] == []


def test_api_failure_preserves_outputs(tmp_path, monkeypatch):
    import riverfahrplan.wikidata_tributaries as module
    model, _ = fixture()
    monkeypatch.setattr(module, 'load_river_model_file', lambda path: model)
    def fail(*args, **kwargs):
        raise ValueError('maxlag')
    monkeypatch.setattr(module, 'fetch_entities', fail)
    qs, review = tmp_path / 'out.qs', tmp_path / 'review.md'
    qs.write_text('previous QS')
    review.write_text('previous review')
    with pytest.raises(SystemExit):
        main(['--river-json', str(tmp_path / 'river.json'), '--quickstatements', str(qs), '--review', str(review)])
    assert qs.read_text() == 'previous QS'
    assert review.read_text() == 'previous review'
