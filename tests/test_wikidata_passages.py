import pytest

from flussdiagramme.model import RiverModel, RiverPassage
from flussdiagramme.wikidata_passages import build_passage_export


def claim(qid, rank='normal'):
    return dict(rank=rank, mainsnak=dict(snaktype='value', datavalue={'value': {'id': qid}}))


@pytest.mark.parametrize('case,status', [
    ('missing', 'ready'), ('other_lake', 'ready'), ('existing', 'existing'),
    ('deprecated', 'review'), ('boundary', 'review'), ('terminal', 'review'),
    ('missing_wikidata', 'review'), ('conflicting_mouth', 'review'), ('multipolygon', 'review'),
])
def test_export_requires_evidence_for_new_p469(case, status):
    passage = RiverPassage('relation' if case == 'multipolygon' else 'way', 25,
                          'reservoir', 'Stausee', 2, 4, 1., 2., matched_node_ids=[2, 3, 4])
    model = RiverModel('Q100', 'Fluss', 1, 5, 3., [1, 2, 3, 4, 5], passages=[passage])
    claims = {}
    if case in ('existing', 'deprecated', 'other_lake'):
        claims['P469'] = [claim('Q300' if case == 'other_lake' else 'Q200',
                                'deprecated' if case == 'deprecated' else 'normal')]
    if case == 'conflicting_mouth':
        claims['P403'] = [claim('Q200')]
    ways = {25: dict(tags={'natural': 'water', 'wikidata': 'Q200'}, version=3, nodes=[2, 4, 9, 2])}
    if case == 'boundary':
        ways[25]['nodes'] = [2, 8, 9, 2]
    if case == 'terminal':
        model.main_path.pop()
    entities = {'Q100': dict(id='Q100', claims=claims)}
    if case != 'missing_wikidata':
        entities['Q200'] = dict(id='Q200', claims={})
    lines, rows = build_passage_export(model, ways, entities, retrieved='2026-11-30')
    assert len(rows) == 1
    assert rows[0]['status'] == status
    if status == 'ready':
        assert lines == ['Q100|P469|Q200|S248|Q936|S854|"https://www.openstreetmap.org/way/25/history/3"|S813|+2026-11-30T00:00:00Z/11']
    else:
        assert lines == []


@pytest.mark.parametrize('outlet_nodes,expected', [([2, 1], 'ready'), ([2, 8], 'review')])
def test_penstock_can_document_submerged_outlet(outlet_nodes, expected):
    passage = RiverPassage('way', 25, 'reservoir', 'Stausee', 2, 4, 1., 2.,
                           matched_node_ids=[2, 3, 4])
    tags = dict(waterway='pressurised', location='underground', usage='penstock', wikidata='Q100')
    model = RiverModel('Q100', 'Fluss', 1, 5, 3., [1, 2, 3, 4, 5], passages=[passage],
                       metadata={'osm_objects': [dict(object_type='way', osm_id=26, roles=['main'], tags=tags)]})
    ways = {25: dict(nodes=[4, 7, 8, 4], version=3, tags={'natural': 'water', 'wikidata': 'Q200'}),
            26: dict(nodes=outlet_nodes, version=2, tags=tags)}
    entities = {qid: dict(id=qid, claims={}) for qid in ('Q100', 'Q200')}
    lines, rows = build_passage_export(model, ways, entities, retrieved='2026-11-30')
    assert rows[0]['status'] == expected
    if expected == 'ready':
        assert len(lines) == 1
        assert '/way/25/history/3' in lines[0] and '/way/26/history/2' in lines[0]
    else:
        assert not lines
