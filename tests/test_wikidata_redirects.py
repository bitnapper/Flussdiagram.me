"""Redirects are proved identity aliases, never a licence to export new statements."""
from copy import deepcopy
from datetime import date
import json

import pytest

from flussdiagramme import wikidata_gkz as g
from flussdiagramme import wikidata_relations as relations
from flussdiagramme.wikidata_redirects import canonical, osm_replacements

OLD, TARGET = 'Q89820404', 'Q35654791'
RELATION = 3809684


def abbe():
    # Real identity and code regression; the official evidence below is synthetic.
    source = dict(name='NLWKN', url=g.NLWKN, license='dl-de/by-2-0', retrieved=date.today().isoformat())
    raw = {'source': source, 'features': [{'properties': dict(objectid=1, gkz='4822112', gwz='4822112', gew_name='Abbe')}]}
    river = dict(name='Abbe', wikidata_id=OLD, metadata={'osm_objects': [
        dict(object_type='relation', osm_id=RELATION, roles=['main'], tags={'wikidata': OLD, 'ref:fgkz': '4822112'})]})
    c = {**g.build_candidates(raw, river, '4822112')[0], 'river_id': OLD}
    entity = {OLD: {'id': OLD, 'missing': ''}, TARGET: {'id': TARGET, 'claims': {
        'P3866': [dict(rank='normal', mainsnak={'snaktype': 'value', 'datavalue': {'value': '4822112'}})]}}}
    return c, entity, {'4822112': {TARGET}}, {OLD: TARGET}, river


def test_abbe_redirect_only_is_warning_and_preserves_export_identity():
    c, entities, owners, redirects, _ = abbe()
    original = deepcopy(c)
    rows, qs = g.review_candidates([c], entities, owners, redirects=redirects)
    g.explain_rows(rows, [c], entities, redirects=redirects)
    row = rows[0]
    assert row['status'] == 'warning' and row['reason'] == 'wikidata_redirect'
    assert row['wikidata_id'] == OLD and row['canonical_wikidata_id'] == TARGET
    assert not qs and c == original
    assert OLD + ' → ' + TARGET in row['explanation']
    assert f'wikidata={OLD} durch wikidata={TARGET} ersetzen' in row['action']
    proposal = json.loads(row['osm_replacements'])[0]
    assert proposal == dict(object_type='relation', osm_id=RELATION, key='wikidata', old_value=OLD,
                            new_value=TARGET, url=f'https://www.openstreetmap.org/relation/{RELATION}')
    assert 'warning' in g.review_csv(rows)
    report = g.conflict_report(rows)
    assert OLD in report and TARGET in report and 'ersetzen' in report


@pytest.mark.parametrize('problem', ['other_owner', 'different_code', 'different_claim', 'missing_target', 'other_evidence', 'hidden_evidence'])
def test_redirect_never_hides_other_conflicts(problem):
    c, entities, owners, redirects, _ = abbe()
    candidates = [c]
    if problem == 'other_owner': owners['4822112'].add('Q99')
    elif problem == 'different_code': candidates.append({**c, 'wikidata_id': TARGET, 'gkz': '123'})
    elif problem == 'different_claim': entities[TARGET]['claims']['P3866'][0]['mainsnak']['datavalue']['value'] = '123'
    elif problem == 'missing_target': entities.pop(TARGET)
    elif problem == 'other_evidence': c.update(confirmation='review', reason='official_name_mismatch')
    else:
        c.update(confirmation='review', reason='conflicting_osm_wikidata_identity')
        c['source']['license'] = ''
    rows, qs = g.review_candidates(candidates, entities, owners, redirects=redirects)
    assert all(row['status'] != 'warning' for row in rows)
    assert not qs


def test_two_import_ids_collapse_only_when_canonical_code_agrees():
    c, entities, owners, redirects, _ = abbe()
    cs = [c, {**c, 'wikidata_id': TARGET}]
    rows, qs = g.review_candidates(cs, entities, owners, redirects=redirects)
    assert [r['status'] for r in rows] == ['warning', 'warning']
    assert not qs


def test_osm_member_aliases_are_warned_even_when_model_id_is_canonical():
    c, entities, owners, redirects, _ = abbe()
    c.update(wikidata_id=TARGET, osm_wikidata_ids=[OLD, TARGET], confirmation='review', reason='conflicting_osm_wikidata_identity')
    rows, qs = g.review_candidates([c], entities, owners, redirects=redirects)
    assert rows[0]['status'] == 'warning' and not qs


def test_redirect_chains_cycles_and_semicolon_tags():
    assert canonical(OLD, {OLD: 'Q2', 'Q2': TARGET}) == TARGET
    assert canonical(OLD, {OLD: 'Q2', 'Q2': OLD}) is None
    assert canonical(OLD, {OLD: 'invalid'}) is None
    record = dict(object_type='way', osm_id=10, tags={'wikidata': OLD + '; ' + TARGET})
    assert osm_replacements([record], {OLD: TARGET})[0]['new_value'] == TARGET
    assert not osm_replacements([{**record, 'osm_id': True}], {OLD: TARGET})
    assert not osm_replacements([{**record, 'tags': {'wikidata': OLD + ';invalid'}}], {OLD: TARGET})


def test_old_imports_recover_exact_tag_provenance_without_rebuild(tmp_path):
    c, _, _, _, river = abbe()
    c.pop('osm_wikidata_ids'); c.pop('osm_wikidata_tags')
    path = tmp_path / 'rivers' / OLD / 'river.json'; path.parent.mkdir(parents=True)
    river['metadata']['osm_objects'].append(dict(object_type='way', osm_id=20, tags={'wikidata': 'Q99'}))
    path.write_text(json.dumps(river))
    g.enrich_osm_tags([c], tmp_path)
    assert c['osm_wikidata_ids'] == [OLD]
    assert c['osm_wikidata_tags'] == [dict(object_type='relation', osm_id=RELATION, value=OLD)]


def test_relation_export_also_warns_instead_of_treating_alias_as_missing():
    c, entities, _, redirects, _ = abbe()
    target = {**c, 'relation_ids': [str(RELATION)], 'relation_reason': ''}
    rows, qs = relations.review([target], entities, {str(RELATION): {TARGET}}, redirects=redirects)
    assert rows[0]['status'] == 'warning'
    assert not qs and OLD in rows[0]['action'] and TARGET in rows[0]['action']
    assert 'warning' in relations.review_csv(rows)
    rows, qs = relations.review([target], entities, {str(RELATION): {'Q99'}}, redirects=redirects)
    assert rows[0]['status'] != 'warning' and not qs


def test_cli_exports_warning_and_osm_replacement_without_any_quickstatements(tmp_path, monkeypatch, capsys):
    import csv
    from flussdiagramme.catchments import publish_catchment
    c, entities, owners, redirects, river = abbe()
    output = tmp_path / 'dist'
    publish_catchment(output, OLD, {'gkz_candidates': [c]})
    path = output / 'rivers' / OLD / 'river.json'; path.parent.mkdir(parents=True)
    path.write_text(json.dumps(river))
    requested = []
    def fetch(ids, **kwargs):
        requested.extend(ids)
        return {qid: entities[qid] for qid in ids}
    monkeypatch.setattr(g, 'fetch_entities', fetch)
    monkeypatch.setattr(g, 'fetch_code_owners', lambda codes: owners)
    monkeypatch.setattr(g, 'fetch_redirects', lambda values, **kw: redirects if OLD in values else {})
    monkeypatch.setattr(relations, 'fetch_owners', lambda ids: {str(RELATION): {TARGET}})
    monkeypatch.setattr(g, 'fetch_official_names', lambda names: pytest.fail('Redirect is not a different official watercourse'))
    review, qs = tmp_path / 'review.csv', tmp_path / 'statements.qs'
    monkeypatch.setattr('sys.argv', ['export', '--output', str(output), '--review', str(review), '--quickstatements', str(qs)])
    g.main()
    assert qs.read_text() == ''
    with review.open() as stream: row = next(csv.DictReader(stream))
    assert row['status'] == 'warning' and row['canonical_wikidata_id'] == TARGET
    assert json.loads(row['osm_replacements'])[0]['osm_id'] == RELATION
    with review.with_suffix('.relations.csv').open() as stream: relation_row = next(csv.DictReader(stream))
    assert relation_row['status'] == 'warning'
    assert TARGET in requested and OLD in requested
    assert 'warning=1' in capsys.readouterr().out


def test_relation_without_wikidata_tag_does_not_become_confirmed_alias(tmp_path):
    c, entities, _, redirects, river = abbe()
    river['metadata']['osm_objects'][0]['tags'].pop('wikidata')
    path = tmp_path / 'rivers' / OLD / 'river.json'; path.parent.mkdir(parents=True)
    path.write_text(json.dumps(river))
    target = relations.targets([c], tmp_path)[0]
    assert target['relation_reason'] == 'unconfirmed_osm_wikidata_link'
    rows, qs = relations.review([target], entities, {}, redirects=redirects)
    assert rows[0]['status'] == 'review' and not qs
