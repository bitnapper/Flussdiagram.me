from copy import deepcopy
import pytest
from test_wikidata_tributaries import fixture, claim
from flussdiagramme.wikidata_tributaries import build_export, export_models
from flussdiagramme.wikidata_import import build_import_proposal


def case():
    model, entities = fixture()
    model.branches[0].waterway_type = 'stream'
    entities['Q100']['claims']['P4614'] = [claim('Q900')]
    return model, entities


def basin_lines(models, entities):
    return [l for l in export_models(models, entities)[0] if '|P4614|' in l]


def test_single_export_inherits_basin_with_wikidata_source():
    model, entities = case()
    lines, rows = build_export(model, entities)
    assert [l for l in lines if '|P4614|' in l] == ['Q300|P4614|Q900|S3452|Q100']
    assert any(r.get('property') == 'P4614' and r['status'] == 'ready' for r in rows)


@pytest.mark.parametrize('kind', ['canal', 'ditch', 'drain', None])
def test_artificial_or_unknown_waterway_does_not_inherit(kind):
    model, entities = case()
    model.branches[0].waterway_type = kind
    assert not basin_lines([model], entities)


@pytest.mark.parametrize('field,value', [('underground', True), ('qa_flags', ['unresolved']), ('junction_node_id', 999)])
def test_unsafe_connection_does_not_inherit(field, value):
    model, entities = case()
    setattr(model.branches[0], field, value)
    assert not basin_lines([model], entities)


def test_preserves_specific_existing_basin_and_propagates_it_downstream():
    model, entities = case()
    child = deepcopy(model)
    child.wikidata_id = 'Q300'
    child.branches[0].wikidata_id = 'Q400'
    entities['Q300']['claims']['P4614'] = [claim('Q901')]
    entities['Q400'] = {'id':'Q400', 'claims':{}}
    lines = basin_lines([model, child], entities)
    assert lines == ['Q400|P4614|Q901|S3452|Q300']


def test_recursive_inheritance_is_order_independent_and_does_not_mutate_entities():
    model, entities = case()
    child = deepcopy(model)
    child.wikidata_id = 'Q300'
    child.branches[0].wikidata_id = 'Q400'
    entities['Q400'] = {'id':'Q400', 'claims':{}}
    before = deepcopy(entities)
    lines = basin_lines([child, model], entities)
    assert len(lines) == 2
    assert set(lines) == {'Q300|P4614|Q900|S3452|Q100', 'Q400|P4614|Q900|S3452|Q100'}
    assert entities == before


def test_canal_blocks_whole_inherited_chain():
    model, entities = case()
    child = deepcopy(model)
    child.wikidata_id = 'Q300'
    child.branches[0].wikidata_id = 'Q400'
    entities['Q400'] = {'id':'Q400', 'claims':{}}
    model.branches[0].waterway_type = 'canal'
    assert not basin_lines([model, child], entities)


def test_conflicting_receivers_and_conflicting_mouth_are_not_exported():
    model, entities = case()
    other = deepcopy(model)
    other.wikidata_id = 'Q200'
    entities['Q200'] = {'id':'Q200', 'claims': {'P4614':[claim('Q901')]}}
    assert not basin_lines([model, other], entities)
    entities['Q300']['claims']['P403'] = [claim('Q200')]
    assert not basin_lines([model], entities)


def test_new_item_proposal_includes_basin_only_for_natural_tributary():
    model, entities = case()
    model.branches[0].wikidata_id = None
    model.metadata['osm_objects'] = [
        {'object_type': 'way', 'osm_id': model.branches[0].way_id, 'tags': {'name': 'Bach'}},
    ]
    proposal = build_import_proposal(model, '2026-10-26', entities=entities)
    basin_ops = [op for entry in proposal['tributaries'] for op in entry['operations'] if op.get('property') == 'P4614']
    assert len(basin_ops) == 1
    assert basin_ops[0]['references'] == [{'derived_from': {'property': 'P3452', 'value': 'Q100'}}]
    from flussdiagramme.wikidata_import import proposal_to_quickstatements
    qs = proposal_to_quickstatements(proposal, allow_unverified=True)
    assert [line for line in qs.splitlines() if '|P4614|' in line] == ['LAST|P4614|Q900|S3452|Q100']
    model.branches[0].waterway_type = 'canal'
    assert 'P4614' not in str(build_import_proposal(model, '2026-10-26', entities=entities))


def test_qualified_or_unknown_parent_basin_does_not_propagate():
    model, entities = case()
    entities['Q100']['claims']['P4614'][0]['qualifiers'] = {'P582': []}
    assert not basin_lines([model], entities)
    entities['Q100']['claims']['P4614'][0]['qualifiers'] = {}
    entities['Q100']['claims']['P4614'][0]['mainsnak']['snaktype'] = 'somevalue'
    assert not basin_lines([model], entities)


def test_osm_only_intermediate_can_pass_basin_to_existing_child():
    model, entities = case()
    model.branches[0].wikidata_id = None
    model.branches[0].river_id = 'W300'
    child = deepcopy(model)
    child.wikidata_id = 'W300'
    child.branches[0].wikidata_id = 'Q400'
    entities['Q400'] = {'id':'Q400', 'claims':{}}
    lines = basin_lines([child, model], entities)
    assert lines == ['Q400|P4614|Q900|S3452|Q100']


def test_mixed_duplicate_and_two_junctions_block_basin():
    model, entities = case()
    other = deepcopy(model.branches[0])
    other.waterway_type = 'canal'
    model.branches.append(other)
    assert not basin_lines([model], entities)
    other.waterway_type = 'river'
    other.junction_node_id = 9
    assert not basin_lines([model], entities)


def test_cycles_terminate_and_do_not_export_into_existing_basin():
    model, entities = case()
    child = deepcopy(model)
    child.wikidata_id = 'Q300'
    child.branches[0].wikidata_id = 'Q100'
    lines = basin_lines([model, child], entities)
    assert len(lines) == 1 and lines[0].startswith('Q300|P4614|Q900|')


def test_nonrecursive_cli_exports_basin(tmp_path, monkeypatch):
    from flussdiagramme import wikidata_tributaries as module
    model, entities = case()
    monkeypatch.setattr(module, 'load_import_model', lambda *args, **kwargs: model)
    monkeypatch.setattr(module, 'fetch_entities', lambda *args, **kwargs: entities)
    output, review = tmp_path/'out.qs', tmp_path/'review.md'
    assert module.main(['--river-json', str(tmp_path/'river.json'), '--quickstatements', str(output), '--review', str(review)]) == 0
    assert 'Q300|P4614|Q900|' in output.read_text()


def test_culvert_and_resolved_name_gap_preserve_basin_but_transfer_does_not():
    model, entities = case()
    branch = model.branches[0]
    branch.underground = True
    model.metadata['qa_findings'] = [{'code': 'unnamed_waterway_gap', 'severity': 'error'}]
    model.metadata['osm_objects'] = [
        {'object_type': 'way', 'osm_id': branch.way_id, 'tags': {'tunnel': 'culvert'}},
        {'object_type': 'way', 'osm_id': 123, 'roles': ['main'], 'tags': {'tunnel': 'culvert'}},
    ]
    assert basin_lines([model], entities) == ['Q300|P4614|Q900|S3452|Q100']
    branch.transfer_role = 'transfer'
    assert not basin_lines([model], entities)
