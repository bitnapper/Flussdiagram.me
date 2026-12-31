from copy import deepcopy
import pytest
from flussdiagramme.model import RiverBranch, RiverModel, SourceBranch
from flussdiagramme.wikidata_tributaries import build_export, main, review_markdown

def fixture():
    model = RiverModel(wikidata_id='Q100', name='Hauptfluss', source_node_id=9,
                       mouth_node_id=1, main_length_km=12.5, main_path=[9, 5, 1],
                       branches=[RiverBranch(way_id=300, kind='tributary', label='Bach',
                                             wikidata_id='Q300', junction_node_id=5,
                                             junction_km=3.4567, side='right',
                                             junction_lon=10.25, junction_lat=51.5)])
    entities = {qid: {'id': qid, 'claims': {}} for qid in ('Q100', 'Q300')}
    return model, entities

@pytest.mark.parametrize('stored,expected', [('left', 'Q25303601'), ('right', 'Q27834806')])
def test_upstream_model_side_is_converted_for_both_statements(stored, expected):
    model, entities = fixture()
    model.main_path = [1, 5, 9]  # actual builder order: mouth -> source
    model.branches[0].side = stored
    before = deepcopy(model)
    lines, _ = export(model, entities)
    assert len(lines) == 4
    assert all(f'|P3871|{expected}|' in line for line in lines)
    assert model == before  # SVG still needs the path-relative side

def test_old_inverted_imports_are_detected_in_both_directions():
    model, entities = fixture()
    complete(entities)  # old exporter wrote right, same as the stored side
    model.main_path = [1, 5, 9]
    before = deepcopy(entities)
    lines, rows = export(model, entities)
    assert not lines
    assert len(rows) == 2 and all(row['status'] == 'review' for row in rows)
    for row in rows:
        assert 'vorhanden rechts, erwartet links' in row['reason']
        assert 'ersetzen, nicht zusätzlich ergänzen' in row['reason']
        assert 'https://www.wikidata.org/wiki/Q100#Q100-statement' in row['reason']
    assert entities == before
    # After manual correction, rerunning must not add duplicate qualifiers.
    for entity in entities.values():
        for claims in entity['claims'].values():
            for statement in claims:
                statement['qualifiers']['P3871'] = [snak({'id': 'Q27834806'})]
    assert export(model, entities)[0] == []

@pytest.mark.parametrize('path', [[], [1], [5, 1, 9], [9, 1, 5]])
def test_unknown_path_direction_never_exports_a_bank(path):
    model, entities = fixture()
    model.main_path = path
    lines, rows = export(model, entities)
    assert all('|P3871|' not in line for line in lines)
    assert any(row['status'] == 'review' for row in rows)

def export(model, entities, **kw):
    return build_export(model, entities, **({'diagram_retrieved': '2026-09-29',
                                           'osm_retrieved': '2026-09-28'} | kw))

def snak(value):
    return {'snaktype': 'value', 'datavalue': {'value': value}}

def claim(target, qualifiers=None):
    return {'id': 'Q100$statement', 'rank': 'normal', 'mainsnak': snak({'id': target}),
            'qualifiers': qualifiers or {}}

def reference_snaks():
    timestamp = snak({'time': '+2026-09-28T00:00:00Z', 'precision': 11,
                      'calendarmodel': 'http://www.wikidata.org/entity/Q1985727'})
    return [
        {'snaks': {'P854': [snak('https://flussdiagram.me/#wikidata=Q100')],
                   'P813': [deepcopy(timestamp)]}},
        {'snaks': {'P248': [snak({'id': 'Q936'})], 'P11693': [snak('5')],
                   'P854': [snak('https://www.openstreetmap.org/node/5')],
                   'P813': [deepcopy(timestamp)]}},
    ]

def complete(entities):
    qualifiers = {
        'P2148': [snak({'amount': '+3.457', 'unit': 'http://www.wikidata.org/entity/Q828224'})],
        'P3871': [snak({'id': 'Q25303601'})],
        'P625': [snak({'latitude': 51.5, 'longitude': 10.25,
                       'globe': 'http://www.wikidata.org/entity/Q2'})]}
    for subject, prop, target in [('Q100', 'P974', 'Q300'), ('Q300', 'P403', 'Q100')]:
        applicable = deepcopy(qualifiers)
        if prop == 'P974':
            applicable.pop('P625')
        statement = claim(target, applicable)
        statement['references'] = reference_snaks()
        entities[subject]['claims'][prop] = [statement]

def test_both_links_with_separate_sources_and_qualifiers():
    model, entities = fixture()
    before = deepcopy((model, entities))
    lines, rows = export(model, entities)
    assert len(lines) == 4
    assert lines[0].startswith('Q100|P974|Q300|P2148|+3.46U828224|P3871|Q25303601|')
    assert '#wikidata=Q100' in lines[0] and 'S813|+2026-09-29' in lines[0]
    assert lines[2].startswith('Q300|P403|Q100|P625|@51.5/10.25|P3871|Q25303601|')
    for line in lines:
        assert '|!S' not in line
        assert ('S248|Q936' in line) != ('flussdiagram.me' in line)
        assert 'UQ' not in line
    assert 'S813|+2026-09-28' in lines[3]
    assert all('openstreetmap.org/node/' not in line for line in lines)
    assert all('CREATE' not in line for line in lines)
    assert (model, entities) == before
    assert 'keine amtliche Stationierung' in review_markdown(rows)

def test_repeat_and_missing_reverse_direction():
    model, entities = fixture()
    complete(entities)
    assert export(model, entities)[0] == []
    entities['Q300']['claims'].clear()
    assert len(export(model, entities)[0]) == 2
    assert export(model, entities)[0][0].startswith('Q300|P403')

def test_existing_statement_missing_qualifiers_is_enriched():
    model, entities = fixture()
    entities['Q100']['claims']['P974'] = [claim('Q300')]
    lines, rows = export(model, entities)
    assert len(lines) == 4
    assert lines[0].startswith('Q100|P974|Q300|P2148|')
    assert '|P625|' not in lines[0]
    assert rows[0]['status'] == 'ready' and 'P2148' in rows[0]['reason']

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

@pytest.mark.parametrize('mutation', ['unknown_side', 'direction', 'distance'])
def test_incomplete_evidence_blocks_only_affected_direction(mutation):
    model, entities = fixture()
    kwargs = {}
    if mutation == 'unknown_side':
        model.branches[0].side = None
    elif mutation == 'direction':
        model.metadata['qa_findings'] = [{'code': 'reversed_main_way'}]
    else:
        model.branches[0].junction_km = float('inf')
    lines, rows = export(model, entities, **kwargs)
    assert len(lines) == 2 and any(row['status'] == 'review' for row in rows)
    assert lines[0].startswith('Q300|P403|Q100|P625|')
    assert '|P2148|' not in lines[0] and '|P3871|' not in lines[0]
    assert 'nicht exportiert' in review_markdown(rows)

def test_excluded_kinds_and_deduplicated_junction():
    model, entities = fixture()
    for kind in ('side_channel', 'transfer', 'crossing'):
        other = deepcopy(model.branches[0])
        other.kind = kind
        model.branches.append(other)
    model.branches.append(deepcopy(model.branches[0]))
    assert len(export(model, entities)[0]) == 4

def test_missing_both_dates_and_invalid_date():
    model, entities = fixture()
    from datetime import date
    lines = export(model, entities, diagram_retrieved=None, osm_retrieved=None)[0]
    assert len(lines) == 4
    assert all(f'S813|+{date.today().isoformat()}T00:00:00Z/11' in line for line in lines)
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
    for subject, prop in [('Q100', 'P974'), ('Q300', 'P403')]:
        c = entities[subject]['claims'][prop][0]
        c['qualifiers']['P3871'] = [snak({'id': 'Q27834806'})]
        c['qualifiers']['P2148'] = [snak({'amount': '+3457', 'unit': 'http://www.wikidata.org/entity/Q11573'})]
    assert export(model, entities)[0] == []

def test_api_failure_preserves_outputs(tmp_path, monkeypatch):
    import flussdiagramme.wikidata_tributaries as module
    model, _ = fixture()
    monkeypatch.setattr(module, 'load_import_model', lambda *args, **kwargs: model)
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

@pytest.mark.parametrize('subject,prop', [('Q100', 'P974'), ('Q300', 'P403')])
@pytest.mark.parametrize('missing', ['P625', 'P2148', 'P3871', 'sources'])
def test_enriches_only_missing_parts_of_existing_statements(subject, prop, missing):
    model, entities = fixture()
    complete(entities)
    statement = entities[subject]['claims'][prop][0]
    if missing == 'P625' and prop == 'P974':
        assert not export(model, entities)[0]
        return
    if missing == 'sources':
        statement['references'] = []
    else:
        del statement['qualifiers'][missing]
    before = deepcopy(entities)
    lines, rows = export(model, entities)
    if missing == 'P2148' and prop == 'P403':
        assert not lines and entities == before
        return
    assert len(lines) == (2 if missing == "sources" else 1) and lines[0].startswith(f'{subject}|{prop}|')
    if missing == 'sources':
        assert '|P625|' not in lines[0] and '|P2148|' not in lines[0] and '|P3871|' not in lines[0]
        assert '|S854|' in lines[0] and '|S248|Q936|S11693|"5"|' in lines[1]
    else:
        assert f'|{missing}|' in lines[0]
        for other in {'P625', 'P2148', 'P3871'} - {missing}:
            assert f'|{other}|' not in lines[0]
        assert '|S' not in lines[0]
    assert entities == before
    # API snapshot after import: the same source with an older date is sufficient.
    complete(entities)
    assert not export(model, entities)[0]

def test_different_osm_node_does_not_count_as_existing_source():
    model, entities = fixture()
    complete(entities)
    statement = entities['Q300']['claims']['P403'][0]
    osm = statement['references'][1]['snaks']
    osm['P11693'] = [snak('6')]
    osm['P854'] = [snak('https://www.openstreetmap.org/node/6')]
    lines, _ = export(model, entities)
    assert len(lines) == 1 and lines[0].startswith('Q300|P403|Q100|S248|Q936|')
    assert '|S11693|"5"|' in lines[0]
    assert '#wikidata=' not in lines[0]  # already complete separate diagram reference

@pytest.mark.parametrize('change, hint', [
    ('missing date', 'P813=2026-09-29 am vorhandenen Beleg ergänzen'),
    ('diagram URL', 'P854 am vorhandenen Beleg auf https://flussdiagram.me/#wikidata=Q100 korrigieren'),
    ('OSM URL', 'OSM-Knoten 5: P11693 am vorhandenen Beleg ergänzen'),
])
def test_existing_reference_changes_are_reported_without_duplicate_source(change, hint):
    model, entities = fixture()
    complete(entities)
    diagram, osm = [ref['snaks'] for ref in entities['Q300']['claims']['P403'][0]['references']]
    if change == 'missing date':
        del diagram['P813']
    elif change == 'diagram URL':
        diagram['P854'] = [snak('https://flussdiagram.me#wikidata=Q100')]
    else:
        del osm['P11693']
        del osm['P248']

    before = deepcopy(entities)
    lines, rows = export(model, entities)
    assert not lines
    row = next(row for row in rows if row['direction'] == 'Q300 P403 Q100')
    assert row['status'] == 'review'
    report = review_markdown(rows)
    assert hint in report
    assert 'https://www.wikidata.org/wiki/Q100#Q100-statement' in report
    assert 'Datum=' not in report
    assert entities == before

    if change == 'OSM URL':
        osm['P11693'] = [snak('5')]
        del osm['P854']
        assert not export(model, entities)[0]
        assert all(row['status'] == 'existing' for row in export(model, entities)[1])

def test_existing_reference_repair_allows_missing_qualifier_export():
    model, entities = fixture()
    complete(entities)
    claim = entities['Q300']['claims']['P403'][0]
    del claim['qualifiers']['P625']
    del claim['references'][0]['snaks']['P813']

    lines, rows = export(model, entities)
    assert len(lines) == 1 and '|P625|' in lines[0] and '|S' not in lines[0]
    assert 'P813=2026-09-29 am vorhandenen Beleg ergänzen' in review_markdown(rows)

@pytest.mark.parametrize('mutation', ['node', 'nan', 'range', 'boolean'])
def test_invalid_junction_evidence_blocks_both_directions(mutation):
    model, entities = fixture()
    branch = model.branches[0]
    if mutation == 'node':
        branch.junction_node_id = 0
        model.main_path.append(0)
    elif mutation == 'nan':
        branch.junction_lat = float('nan')
    elif mutation == 'range':
        branch.junction_lat = 91
    else:
        branch.junction_lat = True
    lines, rows = export(model, entities)
    assert not lines and all(row['status'] == 'review' for row in rows)

def test_cli_uses_export_date_when_no_dates_given(tmp_path, monkeypatch):
    from datetime import date
    import flussdiagramme.wikidata_tributaries as module
    model, entities = fixture()
    monkeypatch.setattr(module, 'load_import_model', lambda *args, **kwargs: model)
    monkeypatch.setattr(module, 'fetch_entities', lambda *args, **kwargs: entities)
    qs, review = tmp_path / 'out.qs', tmp_path / 'review.md'
    assert main(['--river-json', str(tmp_path / 'river.json'), '--quickstatements', str(qs),
                 '--review', str(review)]) == 0
    assert len(qs.read_text().splitlines()) == 4
    assert qs.read_text().count('S813|+' + date.today().isoformat()) == 4
    assert 'P248=Q936' in review.read_text() and 'P11693=5' in review.read_text()

def test_existing_tributary_coordinate_is_neither_required_nor_changed():
    model, entities = fixture()
    complete(entities)
    assert not export(model, entities)[0]
    statement = entities['Q100']['claims']['P974'][0]
    statement['qualifiers']['P625'] = [snak({'latitude': 40, 'longitude': 20,
                                           'globe': 'http://www.wikidata.org/entity/Q2'})]
    before = deepcopy(entities)
    assert not export(model, entities)[0]
    assert entities == before

def test_osm_node_reference_needs_no_duplicate_url():
    model, entities = fixture()
    complete(entities)
    for subject, prop in [('Q100', 'P974'), ('Q300', 'P403')]:
        del entities[subject]['claims'][prop][0]['references'][1]['snaks']['P854']
    assert not export(model, entities)[0]
    entities['Q300']['claims'].clear()
    lines, _ = export(model, entities)
    assert len(lines) == 2
    assert '|S248|Q936|S11693|"5"|S813|' in lines[1]
    assert 'openstreetmap.org' not in lines[0]
    assert 'flussdiagram.me' in lines[0]

def write_model(root, model, directory=None):
    import json
    path = root / (directory or f'rivers/{model.wikidata_id}') / 'river.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(model.as_dict()))
    return path

def source_formation():
    model, entities = fixture()
    model.wikidata_id, model.name = 'Q90675957', 'Tiefenbach'
    model.source_branches = [
        SourceBranch('Westlicher Quellbach', 400, wikidata_id='Q400', side='left'),
        SourceBranch('Östlicher Quellbach', 500, wikidata_id='Q500', side='right'),
    ]
    entities.pop('Q100')
    for qid in ('Q90675957', 'Q400', 'Q500'):
        entities[qid] = {'id': qid, 'claims': {}}
    return model, entities

@pytest.mark.parametrize('matching_geojson', [True, False])
@pytest.mark.parametrize('compressed', [False, True])
def test_source_formation_cli_exports_p885_and_reverse_p403(tmp_path, monkeypatch, matching_geojson, compressed):
    import json
    from flussdiagramme import wikidata_tributaries

    model, entities = source_formation()
    # Older data can still carry the same upstream way in the tributary list.
    model.branches.append(RiverBranch(400, 'tributary', 'Quellbach', 9, 12.5, wikidata_id='Q400'))
    path = write_model(tmp_path, model)
    path.with_name('Q90675957.geojson').write_text(json.dumps({'features': [{
        'properties': {'feature_type': 'main_stem', 'wikidata_id': model.wikidata_id,
                       'source_node_id': model.source_node_id if matching_geojson else 999,
                       'mouth_node_id': model.mouth_node_id, 'coordinate_order': 'source_to_mouth'},
        'geometry': {'type': 'LineString', 'coordinates': [[10.25, 51.5], [10.3, 51.6]]},
    }]}))
    if compressed:
        from flussdiagramme.detail_io import write_gzip_json
        geometry = path.with_name('Q90675957.geojson')
        bundle = path.with_suffix('.json.gz')
        write_gzip_json(bundle, dict(json.loads(path.read_text()), geojson=json.loads(geometry.read_text())))
        path.unlink()
        geometry.unlink()
        entry = dict(wikidata_id=model.wikidata_id, artifacts=dict(browser_diagram=True,
                     river_json=bundle.relative_to(tmp_path).as_posix()))
        (tmp_path / 'manifest.json').write_text(json.dumps(dict(rivers=[entry])))
    entities[model.wikidata_id]['claims']['P974'] = [claim('Q400')]

    def fetch(qids, **kwargs):
        assert qids == set(entities)
        return entities

    monkeypatch.setattr(wikidata_tributaries, 'fetch_entities', fetch)
    qs, review = tmp_path / 'out.qs', tmp_path / 'review.md'
    assert main(['Q90675957', '--dist', str(tmp_path), '--quickstatements', str(qs),
                 '--review', str(review)]) == 0
    lines = qs.read_text().splitlines()
    assert any(line.startswith('Q90675957|P974|Q300|') for line in lines)
    assert not any(line.startswith(('Q90675957|P974|Q400', 'Q90675957|P974|Q500')) for line in lines)
    for qid, side in [('Q400', 'Q27834806'), ('Q500', 'Q25303601')]:
        origin = [line for line in lines if line.startswith(f'Q90675957|P885|{qid}|')]
        mouth = [line for line in lines if line.startswith(f'{qid}|P403|Q90675957|')]
        assert len(origin) == len(mouth) == 2
        assert all(f'|P2148|+12.50U828224|P3871|{side}|' in line for line in origin)
        assert all('|P2148|' not in line and f'|P3871|{side}|' in line for line in mouth)
        assert all(('|P625|@51.5/10.25|' in line) == matching_geojson for line in mouth)
        assert any('|S11693|"9"|' in line for line in origin)
        assert any('|S11693|"9"|' in line for line in mouth)
    report = review.read_text()
    assert 'Vorhandenes P974 für dieses Quellgewässer prüfen' in report
    assert ('P625 nicht exportiert' in report) != matching_geojson

def test_source_formation_recursion_and_conflicting_receivers(tmp_path):
    from flussdiagramme.wikidata_tributaries import export_models, recursive_models

    root, entities = source_formation()
    root.branches.clear()
    child = deepcopy(root)
    child.wikidata_id, child.name = 'Q400', 'Westlicher Quellbach'
    child.source_branches.clear()
    path = write_model(tmp_path, root)
    write_model(tmp_path, child)
    models, _ = recursive_models(root, path, tmp_path)
    assert [model.wikidata_id for model in models] == ['Q90675957', 'Q400']

    other, other_entities = fixture()
    other.branches[0].wikidata_id = 'Q400'
    lines, rows = export_models([*models, other], {**entities, **other_entities})
    assert any(line.startswith('Q90675957|P885|Q500|') for line in lines)
    assert all('Q400' not in line for line in lines)
    assert all(row['status'] == 'review' for row in rows if row['qid'] == 'Q400')

def chain():
    root, entities = fixture()
    child = deepcopy(root)
    child.wikidata_id, child.name = 'Q300', 'Bach'
    child.main_length_km = 8
    child.branches[0].wikidata_id = 'Q400'
    child.branches[0].junction_km = 1.25
    child.branches[0].side = 'left'
    grandchild = deepcopy(child)
    grandchild.wikidata_id, grandchild.name, grandchild.branches = 'Q400', 'Quellbach', []
    entities['Q400'] = {'id': 'Q400', 'claims': {}}
    return root, child, grandchild, entities

def test_recursive_chain_uses_each_receivers_own_distance_and_bank(tmp_path):
    from flussdiagramme.wikidata_tributaries import recursive_models, export_models
    root, child, grandchild, entities = chain()
    root_path = write_model(tmp_path, root)
    write_model(tmp_path, child)
    write_model(tmp_path, grandchild)
    models, findings = recursive_models(root, root_path, tmp_path)
    assert [m.wikidata_id for m in models] == ['Q100', 'Q300', 'Q400']
    assert not findings
    lines, rows = export_models(models, entities)
    assert len(lines) == 8
    assert any(line.startswith('Q300|P974|Q400|P2148|+1.25U828224|P3871|Q27834806|') for line in lines)
    assert any(line.startswith('Q400|P403|Q300|P625|') and '|P2148|' not in line for line in lines)
    assert any(row.get('checked_model') == 'Bach' and row['name'] == child.branches[0].label for row in rows)

def test_recursive_cycle_and_duplicate_branch_are_visited_once(tmp_path):
    from flussdiagramme.wikidata_tributaries import recursive_models
    root, child, grandchild, _ = chain()
    root.branches.append(deepcopy(root.branches[0]))
    grandchild.branches = [deepcopy(child.branches[0])]
    grandchild.branches[0].wikidata_id = 'Q100'
    path = write_model(tmp_path, root)
    write_model(tmp_path, child)
    write_model(tmp_path, grandchild)
    models, findings = recursive_models(root, path, tmp_path)
    assert len(models) == 3 and not findings

def test_recursive_missing_child_is_reported_without_losing_parent(tmp_path):
    from flussdiagramme.wikidata_tributaries import recursive_models, export_models
    root, _, _, entities = chain()
    path = write_model(tmp_path, root)
    models, findings = recursive_models(root, path, tmp_path)
    assert len(models) == 1 and 'River-JSON fehlt' in findings[0]['reason']
    assert len(export_models(models, entities)[0]) == 4

def test_recursive_traverses_osm_only_models_and_ignores_side_channels(tmp_path):
    from flussdiagramme.wikidata_tributaries import recursive_models, export_models
    root, child, grandchild, entities = chain()
    root.branches[0].wikidata_id = None
    root.branches[0].river_id = 'W300'
    child.wikidata_id = 'W300'
    side = deepcopy(root.branches[0]); side.kind = 'side_channel'; side.river_id = 'W999'
    root.branches.append(side)
    path = write_model(tmp_path, root)
    write_model(tmp_path, child)
    write_model(tmp_path, grandchild)
    models, findings = recursive_models(root, path, tmp_path)
    assert [m.wikidata_id for m in models] == ['Q100', 'W300', 'Q400']
    assert not findings
    lines, rows = export_models(models, entities)
    assert not lines and any('Keine Wikidata-ID für dieses aufnehmende' in row['reason'] for row in rows)

def test_recursive_manifest_paths_and_output_protection(tmp_path):
    import json
    from flussdiagramme.wikidata_tributaries import recursive_models
    root, child, _, _ = chain()
    path = write_model(tmp_path, root)
    child_path = write_model(tmp_path, child, 'custom/Q300')
    (tmp_path / 'manifest.json').write_text(json.dumps({'rivers':[
        {'wikidata_id':'Q300', 'artifacts':{'river_json':'custom/Q300/river.json'}}]}))
    assert len(recursive_models(root, path, tmp_path)[0]) == 2
    with pytest.raises(ValueError, match='Ausgabedatei'):
        recursive_models(root, path, tmp_path, [child_path])
    (tmp_path / 'manifest.json').write_text(json.dumps({'rivers':[
        {'wikidata_id':'Q300', 'artifacts':{'river_json':'../outside.json'}}]}))
    assert 'außerhalb' in recursive_models(root, path, tmp_path)[1][0]['reason']

def test_recursive_cli_fetches_union_once(tmp_path, monkeypatch):
    import flussdiagramme.wikidata_tributaries as module
    root, child, grandchild, entities = chain()
    path = write_model(tmp_path, root)
    write_model(tmp_path, child); write_model(tmp_path, grandchild)
    calls = []
    def fetch(ids, **kwargs):
        calls.append(ids)
        return entities
    monkeypatch.setattr(module, 'fetch_entities', fetch)
    qs, review = tmp_path / 'export.qs', tmp_path / 'review.md'
    assert main(['--river-json', str(path), '--dist', str(tmp_path), '--recursive',
                 '--quickstatements', str(qs), '--review', str(review)]) == 0
    assert calls == [{'Q100','Q300','Q400'}]
    assert len(qs.read_text().splitlines()) == 8

@pytest.mark.parametrize('flag', ['--recursive', '--dist'])
def test_recursive_cli_rejects_incomplete_options(tmp_path, flag):
    options = [flag] + ([str(tmp_path)] if flag == '--dist' else [])
    with pytest.raises(SystemExit) as error:
        main(['--river-json', str(tmp_path / 'river.json'), '--quickstatements', str(tmp_path / 'out'),
              '--review', str(tmp_path / 'review'), *options])
    assert error.value.code == 1

def test_recursive_multiple_receivers_do_not_generate_conflicting_links():
    from flussdiagramme.wikidata_tributaries import export_models
    root, entities = fixture()
    other = deepcopy(root); other.wikidata_id = 'Q200'; other.name = 'Anderer Fluss'
    entities['Q200'] = {'id':'Q200','claims':{}}
    lines, rows = export_models([root, other], entities)
    assert not lines
    assert all(row['status'] == 'review' and 'Mehrere aufnehmende' in row['reason'] for row in rows)

def test_recursive_exports_deeper_wikidata_children_after_osm_only_parent(tmp_path):
    from flussdiagramme.wikidata_tributaries import recursive_models, export_models
    root, child, grandchild, entities = chain()
    root.branches[0].wikidata_id = None; root.branches[0].river_id = 'W300'
    child.wikidata_id = 'W300'
    grandchild.branches = [deepcopy(child.branches[0])]
    grandchild.branches[0].wikidata_id = 'Q500'
    leaf = deepcopy(grandchild); leaf.wikidata_id = 'Q500'; leaf.branches = []
    entities['Q500'] = {'id':'Q500','claims':{}}
    path = write_model(tmp_path, root)
    for model in (child, grandchild, leaf):
        write_model(tmp_path, model)
    models, _ = recursive_models(root, path, tmp_path)
    lines, rows = export_models(models, entities)
    assert len(lines) == 4
    assert lines[0].startswith('Q400|P974|Q500|')
    assert lines[2].startswith('Q500|P403|Q400|')
    assert any(row['status'] == 'review' for row in rows)

def test_known_name_variants_do_not_block_identity_but_conflicting_qids_do():
    model, entities = fixture()
    branch = model.branches[0]
    branch.label = 'Sachsengraben'
    branch.relation_id = 3824516
    model.metadata['osm_objects'] = [
        {'object_type': 'way', 'osm_id': 300,
         'tags': {'name': 'Sachsengraben', 'alt_name': 'Uffe', 'wikidata': 'Q300'}},
        {'object_type': 'relation', 'osm_id': 3824516,
         'tags': {'name': 'Uffe', 'alt_name': 'Sachsengraben', 'wikidata': 'Q300'}},
    ]
    before = deepcopy((model, entities))
    assert len([line for line in export(model, entities)[0] if '|P974|' in line or '|P403|' in line]) == 4
    assert (model, entities) == before
    model.metadata['osm_objects'][0]['tags']['wikidata'] = 'Q400'
    assert not any('|P974|' in line or '|P403|' in line for line in export(model, entities)[0])

@pytest.mark.parametrize('prop,subject', [('P974', 'Q100'), ('P403', 'Q300')])
def test_side_conflict_allows_only_missing_distance_at_verified_mouth(prop, subject):
    model, entities = fixture()
    complete(entities)
    statement = entities[subject]['claims'][prop][0]
    statement['qualifiers'].pop('P2148')
    statement['qualifiers']['P3871'] = [snak({'id': 'Q27834806'})]
    statement['references'] = []
    before = deepcopy(entities)
    lines, rows = export(model, entities)
    target = 'Q300' if prop == 'P974' else 'Q100'
    if prop == 'P403':
        assert not lines and entities == before
        assert any(row['status'] == 'review' for row in rows)
        return
    assert lines == [f'{subject}|{prop}|{target}|P2148|+3.46U828224']
    row = next(row for row in rows if row['direction'] == f'{subject} {prop} {target}')
    assert 'Teilergänzung' in row['reason'] and 'P3871 weicht ab' in row['reason']
    assert row['added_references'] == []
    assert entities == before
    statement['qualifiers']['P2148'] = [snak({
        'amount': '+3.46', 'unit': 'http://www.wikidata.org/entity/Q828224'})]
    repeated_lines, repeated_rows = export(model, entities)
    assert not repeated_lines
    assert any(row['status'] == 'review' and 'P3871 weicht ab' in row['reason']
               for row in repeated_rows)

@pytest.mark.parametrize('mouth', ['missing', 'far', 'duplicate', 'deprecated', 'unknown', 'other_receiver'])
def test_side_conflict_needs_unambiguous_matching_mouth(mouth):
    model, entities = fixture()
    complete(entities)
    forward = entities['Q100']['claims']['P974'][0]
    forward['qualifiers'].pop('P2148')
    forward['qualifiers']['P3871'] = [snak({'id': 'Q27834806'})]
    reverse = entities['Q300']['claims']['P403'][0]
    coords = reverse['qualifiers']['P625']
    if mouth == 'missing':
        reverse['qualifiers'].pop('P625')
    elif mouth == 'far':
        coords[0]['datavalue']['value']['longitude'] += .1
    elif mouth == 'duplicate':
        coords.append(deepcopy(coords[0]))
    elif mouth == 'deprecated':
        reverse['rank'] = 'deprecated'
    elif mouth == 'unknown':
        coords[0] = {'snaktype': 'somevalue'}
    else:
        reverse['mainsnak'] = snak({'id': 'Q400'})
    lines, rows = export(model, entities)
    assert not any(line.startswith('Q100|P974') for line in lines)
    assert rows[0]['status'] == 'review'

@pytest.mark.parametrize('offset,precision,accepted', [
    (.000001, .00001, True),  # rounding within stated precision
    (.000001, None, False),  # no invented accuracy
    (.001, 1., False),       # coarse precision cannot license a distant mouth
    (.0001, .001, False),    # cap at five metres
])
def test_coordinate_precision_and_review_details(offset, precision, accepted):
    model, entities = fixture()
    complete(entities)
    for subject, prop in [('Q100', 'P974'), ('Q300', 'P403')]:
        entities[subject]['claims'][prop][0]['qualifiers'].pop('P2148')
    coordinates = entities['Q300']['claims']['P403'][0]['qualifiers']['P625'][0]['datavalue']['value']
    coordinates['latitude'] += offset
    if precision is not None:
        coordinates['precision'] = precision
    before = deepcopy(entities)
    lines, rows = export(model, entities)
    if accepted:
        assert len(lines) == 1 and lines[0].startswith('Q100|P974|Q300|')
        assert all('|P2148|' in line and '|P625|' not in line for line in lines)
    else:
        assert not lines
        report = review_markdown(rows)
        for text in ['vorhanden=', 'berechnet=', 'Abstand=', 'Toleranz=', 'https://www.openstreetmap.org/node/5']:
            assert text in report
    assert entities == before

@pytest.mark.parametrize('value', [True, float('nan'), float('inf'), 91])
def test_invalid_coordinates_never_match(value):
    from flussdiagramme.wikidata_tributaries import _equal
    assert not _equal({'latitude': value, 'longitude': 10.25,
                       'globe': 'http://www.wikidata.org/entity/Q2', 'precision': 1},
                      {'latitude': 51.5, 'longitude': 10.25})

@pytest.mark.parametrize('reverse_distance', [None, '+3.46', '+999'])
def test_missing_receiving_river_distance_is_never_written_to_mouth(reverse_distance):
    model, entities = fixture()
    complete(entities)
    forward = entities['Q100']['claims']['P974'][0]
    reverse = entities['Q300']['claims']['P403'][0]
    forward['qualifiers'].pop('P2148')
    reverse['qualifiers'].pop('P2148')
    if reverse_distance is not None:
        reverse['qualifiers']['P2148'] = [snak({
            'amount': reverse_distance, 'unit': 'http://www.wikidata.org/entity/Q828224'})]
    # Missing reverse references must not cause stationing to be reintroduced.
    reverse['references'] = []
    before = deepcopy(entities)
    lines, rows = export(model, entities)
    assert lines[0] == 'Q100|P974|Q300|P2148|+3.46U828224'
    assert all('|P2148|' not in line for line in lines if line.startswith('Q300|P403|'))
    reverse_row = next(row for row in rows if row['direction'] == 'Q300 P403 Q100')
    assert all(item[0] != 'P2148' for item in reverse_row['qualifiers'])
    assert all(item[0] != 'P2148' for item in reverse_row['added_qualifiers'])
    assert entities == before

def test_qid_cli_uses_configured_native_site_and_keeps_recursion_optional(tmp_path, monkeypatch):
    import json
    import flussdiagramme.wikidata_tributaries as module

    root, child, grandchild, entities = chain()
    site = tmp_path / "build with spaces" / "site"
    write_model(site, root, "custom/Q100")
    write_model(site, child)
    write_model(site, grandchild)
    (site / "manifest.json").write_text(json.dumps({"rivers": [
        {"wikidata_id": "Q100", "artifacts": {"river_json": "custom/Q100/river.json"}},
    ]}))
    (tmp_path / "other.conf").write_text("suffix='with spaces'\nBUILD_OUTPUT=\"build $suffix\"\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FLUSSDIAGRAMME_CONFIG", "other.conf")
    calls = []
    def fetch(ids, **kwargs):
        calls.append(ids)
        return entities
    monkeypatch.setattr(module, "fetch_entities", fetch)

    assert main(["Q100"]) == 0
    assert (tmp_path / "Q100-system.qs").is_file()
    assert (tmp_path / "Q100-system-review.md").is_file()
    assert main(["Q100", "--recursive", "--quickstatements", "explicit.qs"]) == 0
    assert (tmp_path / "explicit.qs").is_file()
    assert calls == [{"Q100", "Q300"}, {"Q100", "Q300", "Q400"}]


@pytest.mark.parametrize('spring', [True, False])
def test_export_adds_osm_endpoint_elevations_with_node_references(spring):
    model, entities = fixture()
    model.branches = []
    model.metadata['osm_objects'] = [
        {'object_type': 'node', 'osm_id': 9,
         'tags': {'ele': '422.5', 'natural': 'spring' if spring else 'water'}},
        {'object_type': 'node', 'osm_id': 1, 'tags': {'ele': '-2'}},
        {'object_type': 'way', 'osm_id': 1, 'tags': {'ele': '999'}},
    ]
    entities['Q100']['claims'] = {'P885': [claim('Q123')], 'P403': [claim('Q124')]}
    lines, rows = export(model, entities)
    assert all('|S854|' not in line for line in lines)
    assert 'openstreetmap.org/node/' not in review_markdown(rows)
    assert 'Q100|P403|Q124|P2044|-2.0U11573|S248|Q936|S11693|"1"|S813|+2026-09-28T00:00:00Z/11' in lines
    assert any(line.startswith('Q100|P885|Q123|P2044|+422.5U11573|S248|Q936|S11693|"9"|') for line in lines) == spring
    entities['Q100']['claims']['P403'][0]['qualifiers'] = {
        'P2044': [snak({'amount': '+33', 'unit': 'http://www.wikidata.org/entity/Q11573'})]}
    lines, rows = export(model, entities)
    assert not any(line.startswith('Q100|P403|') for line in lines)
    assert any(row['name'] == 'Mündungshöhe' and row['status'] == 'review' for row in rows)


@pytest.mark.parametrize('owners', [{}, {'301': {'Q999'}}])
def test_cli_combines_existing_updates_and_confirmed_new_items(tmp_path, monkeypatch, owners):
    import flussdiagramme.wikidata_relations as relations
    import flussdiagramme.wikidata_tributaries as module

    model, entities = fixture()
    model.branches.append(RiverBranch(
        way_id=301, kind='tributary', label='Neuer Bach', junction_node_id=5,
        junction_km=3.45, side='right', junction_lon=10.25, junction_lat=51.5,
        waterway_type='stream', junction_areas=[
            {'category': 'administrative', 'match': 'interior', 'object_type': 'relation',
             'osm_id': 51477, 'wikidata_id': 'Q183', 'admin_level': '2'},
        ],
    ))
    entities['Q100']['claims']['P4614'] = [claim('Q800')]
    model.metadata['osm_objects'] = [
        {'object_type': 'way', 'osm_id': 301, 'tags': {'name': 'Neuer Bach'}},
    ]
    monkeypatch.setattr(module, 'load_import_model', lambda *args, **kwargs: model)
    monkeypatch.setattr(module, 'fetch_entities', lambda *args, **kwargs: entities)
    monkeypatch.setattr(relations, 'fetch_owners', lambda *args, **kwargs: owners)
    qs, review = tmp_path / 'out.qs', tmp_path / 'review.md'
    args = ['--river-json', str(tmp_path / 'river.json'), '--quickstatements', str(qs),
            '--review', str(review)]
    assert main(args) == 0
    assert 'CREATE' not in qs.read_text().splitlines()
    assert ('--confirm-missing way/301' in review.read_text()) == (not owners)
    if owners:
        assert 'wikidata=Q999' in review.read_text()
    assert main([*args, '--confirm-missing', 'way/301']) == 0
    lines = qs.read_text().splitlines()
    assert any(line.startswith('Q100|P974|Q300|') for line in lines)
    assert lines.count('CREATE') == (0 if owners else 1)
    if owners:
        assert 'Q999' in review.read_text()
        assert not any(line.startswith('LAST|') for line in lines)
    else:
        assert any(line.startswith('LAST|P403|Q100|') for line in lines)
        assert [line for line in lines if line.startswith('LAST|P4614|')] == ['LAST|P4614|Q800|S3452|Q100']
        assert any(line.startswith('LAST|P17|Q183|S248|Q936|S402|"51477"|S813|') for line in lines)


def test_cli_confirms_all_direct_tributaries_without_object_ids(tmp_path, monkeypatch):
    import flussdiagramme.wikidata_relations as relations
    import flussdiagramme.wikidata_tributaries as module

    model, entities = fixture()
    model.branches.extend([
        RiverBranch(way_id=way, kind='tributary', label=f'Bach {way}',
                    junction_node_id=5, junction_km=3.45, side='right',
                    junction_lon=10.25, junction_lat=51.5)
        for way in (301, 302, 303, 304)
    ])
    model.metadata['osm_objects'] = [
        {'object_type': 'way', 'osm_id': way, 'tags': {'name': f'Bach {way}'}}
        for way in (301, 302, 303)
    ]
    monkeypatch.setattr(module, 'load_import_model', lambda *args, **kwargs: model)
    monkeypatch.setattr(module, 'fetch_entities', lambda *args, **kwargs: entities)
    monkeypatch.setattr(relations, 'fetch_owners', lambda ids, **kwargs: {'302': {'Q999'}})
    qs, review = tmp_path / 'out.qs', tmp_path / 'review.md'
    assert main(['--river-json', str(tmp_path / 'river.json'), '--quickstatements', str(qs),
                 '--review', str(review), '--confirm-missing']) == 0
    lines = qs.read_text().splitlines()
    assert any(line.startswith('Q100|P974|Q300|') for line in lines)
    assert lines.count('CREATE') == 2
    assert 'LAST|Lde|"Bach 301"' in lines
    assert 'LAST|Lde|"Bach 303"' in lines
    assert 'LAST|Lde|"Bach 302"' not in lines
    assert 'LAST|Lde|"Bach 304"' not in lines
    assert 'Kein eindeutiges name=* am OSM-Objekt' in review.read_text()
    assert 'Q999' in review.read_text()


@pytest.mark.parametrize('relation_id,kind,osm_id', [(None, 'way', 300), (42, 'relation', 42)])
def test_unnamed_review_row_preserves_osm_connection(relation_id, kind, osm_id):
    from flussdiagramme.wikidata_tributaries import export_models

    model, entities = fixture()
    model.name = 'Neile'
    branch = model.branches[0]
    branch.label = branch.wikidata_id = None
    branch.relation_id = relation_id
    lines, rows = export_models([model], entities)
    assert not lines
    row = next(row for row in rows if 'kein Wikidata-Item verknüpft' in row['reason'])
    assert row['name'] == f'OSM {kind}/{osm_id} – Zufluss zu Neile'
    assert row['direction'] == 'Zufluss zu Neile (Q100, P974)'
    assert row['osm']['way_ids'] == [300]
    assert row['osm']['confluence_node_id'] == 5
    report = review_markdown(rows)
    assert f'https://www.openstreetmap.org/{kind}/{osm_id}' in report
    assert 'https://www.openstreetmap.org/node/5' in report


def test_reverse_lookup_batches_exact_relations_and_single_ways(monkeypatch):
    from flussdiagramme import wikidata_relations
    from flussdiagramme.wikidata_tributaries import _review_missing_osm_tags

    queries = []
    def fetch(ids, *, property_id):
        queries.append((property_id, set(ids)))
        return {'42': {'Q200', 'Q300'}} if property_id == 'P402' else {'301': {'Q400'}}

    monkeypatch.setattr(wikidata_relations, 'fetch_owners', fetch)
    rows = [
        {'qid': '', 'property': 'P974', 'osm': {'object_type': kind, 'osm_id': ident, 'way_ids': ways}}
        for kind, ident, ways in [('relation', 42, [41, 43]), ('way', 301, [301]),
                                  ('way', 302, [302, 303])]
    ]
    assert _review_missing_osm_tags(rows) == {('relation', 42), ('way', 301)}
    assert queries == [('P402', {'42'}), ('P10689', {'301'})]
    assert rows[0]['qid'] == 'Q200, Q300'
    assert 'Mehrere Wikidata-Treffer' in rows[0]['reason']
    assert 'wikidata=Q400' in rows[1]['reason']
    assert rows[2]['qid'] == ''

@pytest.mark.parametrize('kind,property_id', [('way', '10689'), ('relation', '402')])
def test_export_waterbody_passage_with_independent_sources_and_no_duplicates(kind, property_id):
    from flussdiagramme.model import RiverPassage
    from flussdiagramme.wikidata_tributaries import passage_identities

    model, entities = fixture()
    model.passages = [
        RiverPassage(kind, 820, 'reservoir', 'Stausee', 5, 6, 1., 2.),
        RiverPassage(kind, 820, 'reservoir', 'Stausee', 6, 7, 2., 3.),
        RiverPassage('way', 821, 'reservoir', 'Mündungssee', model.mouth_node_id, 5, 0., 1.),
    ]
    model.metadata['osm_objects'] = [
        {'object_type': kind, 'osm_id': 820, 'roles': ['passage'], 'tags': {'wikidata': 'Q820'}},
        {'object_type': 'way', 'osm_id': 821, 'roles': ['passage'], 'tags': {'wikidata': 'Q821'}},
    ]
    entities.update({qid: {'id': qid, 'claims': {}} for qid in ('Q820', 'Q821')})
    assert passage_identities(model) == {'Q820'}
    options = dict(diagram_retrieved='2026-09-25', osm_retrieved='2026-09-24')
    lines, rows = build_export(model, entities, **options)
    assert [line for line in lines if '|P469|' in line] == [
        'Q100|P469|Q820|S854|"https://flussdiagram.me/#wikidata=Q100"|S813|+2026-09-25T00:00:00Z/11',
        f'Q100|P469|Q820|S248|Q936|S{property_id}|"820"|S813|+2026-09-24T00:00:00Z/11',
    ]
    assert [row['status'] for row in rows if row.get('property') == 'P469'] == ['ready']
    assert [line for line in lines if line.startswith(f'Q820|P{property_id}|')] == [
        f'Q820|P{property_id}|"820"|S248|Q936|S854|"https://www.openstreetmap.org/{kind}/820"|S813|+2026-09-24T00:00:00Z/11',
    ]
    for prop in ('P200', 'P201'):
        assert [line for line in lines if line.startswith(f'Q820|{prop}|')] == [
            f'Q820|{prop}|Q100|S854|"https://flussdiagram.me/#wikidata=Q100"|S813|+2026-09-25T00:00:00Z/11',
            f'Q820|{prop}|Q100|S248|Q936|S{property_id}|"820"|S813|+2026-09-24T00:00:00Z/11',
        ]
    statement = claim('Q820')
    statement['references'] = [
        {'snaks': {'P854': [snak('https://flussdiagram.me/#wikidata=Q100')], 'P813': [snak({'time': '+2026-09-01T00:00:00Z'})]}},
        {'snaks': {'P248': [snak({'id': 'Q936'})], f'P{property_id}': [snak('820')], 'P813': [snak({'time': '+2026-09-01T00:00:00Z'})]}},
    ]
    entities['Q100']['claims']['P469'] = [statement]
    lines, rows = build_export(model, entities, **options)
    assert not any('|P469|' in line for line in lines)
    assert [row['status'] for row in rows if row.get('property') == 'P469'] == ['existing']
    model.metadata['qa_findings'] = [{'code': 'standing_water_passage_leaves_water',
                                      'object_type': kind, 'osm_id': 820, 'severity': 'warning'}]
    assert passage_identities(model) == set()
    lines, rows = build_export(model, entities, **options)
    assert not any('|P469|' in line for line in lines)
    assert [row['status'] for row in rows if row.get('property') == 'P469'] == ['review']
    assert not any(line.startswith(('Q820|P200|', 'Q820|P201|')) for line in lines)


def test_river_waterbody_endpoints_only_export_their_respective_flow_direction():
    from flussdiagramme.model import MouthReceiver
    from flussdiagramme.wikidata_tributaries import passage_identities

    model, entities = fixture()
    model.mouth_receiver = MouthReceiver('relation', 820, 'Mündungssee', 'lake', wikidata_id='Q820')
    model.source_waterbody = MouthReceiver('way', 821, 'Quellteich', 'pond', wikidata_id='Q821')
    entities.update({qid: {'id': qid, 'claims': {}} for qid in ('Q820', 'Q821')})
    assert passage_identities(model) == {'Q820', 'Q821'}
    lines, _ = build_export(model, entities)
    assert {tuple(line.split('|')[:3]) for line in lines if line.startswith(('Q820|', 'Q821|'))} == {
        ('Q820', 'P200', 'Q100'), ('Q821', 'P201', 'Q100'),
    }


def test_passage_exports_relation_before_way_and_respects_existing_relation():
    from flussdiagramme.model import RiverPassage

    model, entities = fixture()
    model.passages = [
        RiverPassage('way', 820, 'pond', 'Teich', 5, 6, 1., 2.),
        RiverPassage('relation', 821, 'pond', 'Teich', 5, 6, 1., 2.),
    ]
    model.metadata['osm_objects'] = [
        {'object_type': obj.object_type, 'osm_id': obj.osm_id, 'tags': {'wikidata': 'Q820'}}
        for obj in model.passages
    ]
    entities['Q820'] = {'id': 'Q820', 'claims': {}}
    lines, _ = build_export(model, entities)
    assert any(line.startswith('Q820|P402|"821"|') for line in lines)
    assert not any(line.startswith('Q820|P10689|') for line in lines)

    model.passages.pop()
    entities['Q820']['claims']['P402'] = [claim('821')]
    lines, rows = build_export(model, entities)
    assert not any(line.startswith('Q820|P10689|') for line in lines)
    assert any(row.get('property') == 'P10689' and row['status'] == 'review' for row in rows)


@pytest.mark.parametrize('stored,bank', [('left', 'right'), ('right', 'left')])
def test_add_missing_bilingual_descriptions_using_downstream_side(stored, bank):
    model, entities = fixture()
    model.main_path.reverse()
    model.name = 'Rhein'
    model.branches[0].side = stored
    model.branches[0].waterway_type = 'stream'
    entities['Q100']['labels'] = {'en': {'language': 'en', 'value': 'Rhine'}}
    entities['Q300']['descriptions'] = {}
    before = deepcopy(entities)
    lines, rows = build_export(model, entities)
    de = {'left': 'linker', 'right': 'rechter'}[bank]
    assert f'Q300|Dde|"{de} Nebenfluss des Rheins"' in lines
    assert f'Q300|Den|"{bank} tributary of the Rhine"' in lines
    assert entities == before
    assert any(r.get('property') == 'Dde' and r['status'] == 'ready' for r in rows)


@pytest.mark.parametrize('existing,expected', [
    ({'de': {'language': 'de', 'value': 'Schon vorhanden'}}, {'Den'}),
    ({'en': {'language': 'en', 'value': 'Existing description'}}, {'Dde'}),
    ({'de': {'value': 'alt'}, 'en': {'value': 'old'}}, set()),
])
def test_existing_descriptions_are_preserved_per_language(existing, expected):
    model, entities = fixture()
    model.name = 'Oder'
    entities['Q300']['descriptions'] = existing
    lines, _ = build_export(model, entities)
    assert {line.split('|')[1] for line in lines if line.startswith(('Q300|Dde|', 'Q300|Den|'))} == expected
    assert not any(line.startswith(('Q300|Lde|', 'Q300|Len|')) for line in lines)


def test_no_description_for_conflicting_mouth_or_unsafe_direction():
    model, entities = fixture()
    entities['Q300']['descriptions'] = {}
    entities['Q300']['claims']['P403'] = [claim('Q999')]
    lines, _ = build_export(model, entities)
    assert not any(line.startswith(('Q300|Dde|', 'Q300|Den|')) for line in lines)
    entities['Q300']['claims'].clear()
    model.branches[0].qa_flags = ['uncertain_direction']
    lines, _ = build_export(model, entities)
    assert not any(line.startswith(('Q300|Dde|', 'Q300|Den|')) for line in lines)
