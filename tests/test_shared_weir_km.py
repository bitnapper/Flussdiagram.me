"""A through-waterway label supplies the shared weir's river kilometre."""
from dataclasses import replace
import xml.etree.ElementTree as ET
import pytest
from test_side_identity_272 import dataset, model
from native_test_api import render_svg, SVG_LAYOUT_PRESETS

@pytest.mark.parametrize('preset', list(SVG_LAYOUT_PRESETS))
@pytest.mark.parametrize('name', ['', 'Testwehr'])
def test_shared_weir_keeps_symbol_and_name_without_duplicate_km(tmp_path, preset, name):
    river = model(dataset())
    weir = next((e for e in river.events if e.kind == 'weir'))
    weir.label = name
    target = tmp_path / 'river.svg'
    render_svg(river, target, layout_preset=preset)
    root = ET.parse(target).getroot()
    group = next((e for e in root.iter() if e.get('id') == f'event-node-{weir.node_id}'))
    label = next((e for e in group.iter() if e.get('id') == f'event-label-node-{weir.node_id}'), None)
    assert any(('event-symbol' in e.get('class', '') for e in group.iter()))
    if name:
        assert label is not None
        assert ''.join(label.itertext()) == name
    else:
        assert label is None
    branch_label = next((e for e in root.iter() if e.get('id') == 'branch-label-way-375671861'))
    assert f'{weir.km:.1f} km' in ''.join(branch_label.itertext())

def test_same_km_at_different_node_keeps_weir_km(tmp_path):
    river = model(dataset())
    weir = next((e for e in river.events if e.kind == 'weir'))
    river.events = [replace(e, node_id=99999, osm_id=99999) if e is weir else e for e in river.events]
    target = tmp_path / 'river.svg'
    render_svg(river, target)
    root = ET.parse(target).getroot()
    label = next((e for e in root.iter() if e.get('id') == 'event-label-node-99999'))
    assert f'{weir.km:.1f} km' in ''.join(label.itertext())

def test_weir_without_visible_contact_keeps_km(tmp_path):
    river = model(dataset())
    river.branches = [b for b in river.branches if b.kind != 'waterway_contact']
    weir = next((e for e in river.events if e.kind == 'weir'))
    target = tmp_path / 'river.svg'
    render_svg(river, target)
    root = ET.parse(target).getroot()
    label = next((e for e in root.iter() if e.get('id') == f'event-label-node-{weir.node_id}'))
    assert f'{weir.km:.1f} km' in ''.join(label.itertext())
