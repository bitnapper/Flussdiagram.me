"""One data source across languages without merging reference algorithms."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from riverfahrplan import model_finalize as finalize
from riverfahrplan.model_rules import WAY_EVENT_RULES, STRUCTURE_EVENT_RULES
from riverfahrplan.shared_data import PAINT, WATER_RULES, RADIAL_CSS
from riverfahrplan.structure_relations import is_waterway_relation
from riverfahrplan.osm import OsmRelation
from riverfahrplan.water_features import is_flowing_water_area, water_area_event_kind
from riverfahrplan.waterway_selection import is_flowing_waterway, CATALOGUE_WATERWAYS
from test_diversion_source_743 import branches


def test_shared_resources_do_not_import_reference_graph_or_renderer():
    script = '''
import importlib.abc, sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, *args):
        if fullname in {'networkx','riverfahrplan.graph','riverfahrplan.svg_renderer'}:
            raise AssertionError(fullname)
sys.meta_path.insert(0,Block())
from riverfahrplan.shared_data import PAINT,WATER_RULES,RADIAL_CSS
from riverfahrplan.model_rules import WAY_EVENT_RULES
assert PAINT['events']['weir']=='Wehr' and WATER_RULES['area_events']['fish_pass']=='fish_pass'
assert 'svg.waterbody-diagram' in RADIAL_CSS and WAY_EVENT_RULES
'''
    subprocess.run([sys.executable,'-c',script],check=True)


def test_resource_tables_preserve_selection_contexts():
    assert is_flowing_waterway({'waterway':'fish_pass'})
    assert 'fish_pass' not in CATALOGUE_WATERWAYS
    assert not is_flowing_waterway({'waterway':'pressurised'})
    assert is_flowing_waterway({'waterway':'pressurised'},is_main=True)
    assert 'pressurised' in CATALOGUE_WATERWAYS
    for kind in ['river','stream','canal']:
        assert is_flowing_water_area({'natural':'water','water':kind})
    assert not is_flowing_water_area({'natural':'water','water':'fish_pass'})
    assert water_area_event_kind('fish_pass')=='fish_pass'
    assert water_area_event_kind('lake') is None
    assert WAY_EVENT_RULES == tuple(map(tuple,WATER_RULES['way_events']))
    assert STRUCTURE_EVENT_RULES == tuple(map(tuple,WATER_RULES['structure_events']))
    assert not is_waterway_relation(OsmRelation(1,{'type':'waterway','waterway':'security_lock'},[]))
    assert is_waterway_relation(OsmRelation(1,{'type':'waterway','waterway':'stream'},[]))


def test_generated_native_profile_uses_shared_structure_rules():
    profile=json.loads(Path(__file__).parents[1].joinpath('rust/catalogue-geometry/native-defaults.json').read_text())
    way_rules,relation_rules=[],[]
    def visit(value):
        if isinstance(value,dict):
            if 'way_rules' in value: way_rules.append(value['way_rules'])
            if 'relation_rules' in value: relation_rules.append(value['relation_rules'])
            for child in value.values(): visit(child)
        elif isinstance(value,list):
            for child in value: visit(child)
    visit(profile['model_configuration'])
    assert way_rules and relation_rules
    assert all(rules==WATER_RULES['way_events'] for rules in way_rules)
    assert all(rules==WATER_RULES['structure_events'] for rules in relation_rules)


def test_shared_resource_edits_invalidate_incremental_fingerprint(tmp_path,monkeypatch):
    from riverfahrplan import build_cache
    source=tmp_path/'build_cache.py';source.write_text('# fixture')
    monkeypatch.setattr(build_cache,'__file__',str(source))
    resources=tmp_path/'resources';resources.mkdir()
    styles=tmp_path/'styles';styles.mkdir()
    paint=resources/'diagram-paint.json';paint.write_text('{"schema_version":1}')
    rules=resources/'water-feature-rules.json';rules.write_text('{"schema_version":1}')
    css=styles/'radial.css';css.write_text('text{fill:black}')
    before=build_cache.generator_digest()
    paint.write_text('{"schema_version":1,"changed":true}')
    changed_paint=build_cache.generator_digest();assert changed_paint!=before
    rules.write_text('{"schema_version":1,"changed":true}')
    changed_rules=build_cache.generator_digest();assert changed_rules!=changed_paint
    css.write_text('text{fill:red}')
    assert build_cache.generator_digest()!=changed_rules


@pytest.mark.parametrize('kind',['lake','sea','unknown'])
def test_radial_titles_keep_their_own_scope(kind):
    from test_radial_svg_rust import body
    from riverfahrplan.waterbody_radial import render_radial_python
    from riverfahrplan.radial_svg_rust import render
    data=body(0);data['waterbody_kind']=kind
    expected=render_radial_python(data,allow_unresolved=True)
    assert ('See' if kind=='lake' else 'Wasserfläche') in expected
    if kind=='sea': assert '>Meer</text>' not in expected
    worker=os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if worker:
        assert render(data,allow_unresolved=True,backend='compare',rust_command=worker)==expected


def fake_worker(monkeypatch, value):
    monkeypatch.setattr(finalize,'_run',lambda command,mode,request,timeout,decoder:decoder(deepcopy(value)))


def test_rust_adapter_does_not_execute_python_selection(monkeypatch):
    fake_worker(monkeypatch,dict(schema_version=1,donor_index=1,consumed_indices=[0,1,2]))
    def forbidden(*args): raise AssertionError('Python selection executed')
    monkeypatch.setattr(finalize,'through_source_indices_python',forbidden)
    assert finalize.through_source_indices(branches(),4,backend='rust',rust_command='fixture')==(1,[0,1,2])
    # Ambiguity/absence are native decisions too, without an implicit reference run.
    fake_worker(monkeypatch,dict(schema_version=1,donor_index=None,consumed_indices=[]))
    assert finalize.through_source_indices(branches(),4,backend='rust',rust_command='fixture')==(None,[])


def test_real_rust_adapter_does_not_execute_python_selection(monkeypatch):
    worker=os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if not worker: pytest.skip('native worker required')
    def forbidden(*args): raise AssertionError('Python selection executed')
    monkeypatch.setattr(finalize,'through_source_indices_python',forbidden)
    assert finalize.through_source_indices(branches(),4,backend='rust',rust_command=worker)==(1,[0,1,2])


def test_compare_keeps_independent_selection(monkeypatch):
    fake_worker(monkeypatch,dict(schema_version=1,donor_index=None,consumed_indices=[]))
    with pytest.raises(ValueError,match='mismatch'):
        finalize.through_source_indices(branches(),4,backend='compare',rust_command='fixture')


@pytest.mark.parametrize('change',['index','boolean','unknown','missing_member','duplicate','different_relation',
                                  'wrong_node','wrong_side','wrong_name','incoming_owner','unconsumed'])
def test_native_selection_response_preserves_provenance(monkeypatch,change):
    items=branches();value=dict(schema_version=1,donor_index=1,consumed_indices=[0,1,2])
    if change=='index':value['donor_index']=999
    elif change=='boolean':value['donor_index']=True
    elif change=='unknown':value['consumed_indices'].append(999)
    elif change=='missing_member':value['consumed_indices']=[0,1]
    elif change=='duplicate':value['consumed_indices']=[0,1,1,2]
    elif change=='different_relation':items[0].relation_id=999
    elif change=='wrong_node':items[0].junction_node_id=999
    elif change=='wrong_side':items[0].side='left'
    elif change=='wrong_name':items[0].label='Other'
    elif change=='incoming_owner':value['donor_index']=0
    elif change=='unconsumed':value['donor_index']=None
    fake_worker(monkeypatch,value)
    with pytest.raises(ValueError):
        finalize.through_source_indices(items,4,backend='rust',rust_command='fixture')
