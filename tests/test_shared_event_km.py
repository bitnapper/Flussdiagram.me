"""One km per actual main-path position; stylesheet must respect label plans."""
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan.model import RiverModel, RiverEvent, MouthReceiver, RiverBranch
from riverfahrplan.svg_renderer import render_svg, SVG_LAYOUT_PRESETS


def model():
    return RiverModel('Q2138905', 'Rehberger Graben', 1, 3, 7.233960179260175, [1, 2, 3],
        events=[RiverEvent(1, 0, 'mouth', ''), RiverEvent(2, 0.7, 'weir', ''),
                RiverEvent(3, 7.233960179260175, 'source', ''),
                RiverEvent(None, 7.233960179260175, 'dam', '', object_type='way', osm_id=832480450)],
        source_waterbody=MouthReceiver('way', 896062955, 'Oderteich', 'reservoir'),
        mouth_receiver=MouthReceiver('way', 127948762, 'Gesehr Wasserlauf', 'drain',
                                     connection_kind='continuation'))


def texts(root):
    return [e for e in root.iter() if e.tag.endswith('text') and 'event-label' in e.get('class', '')]


@pytest.mark.parametrize('preset', list(SVG_LAYOUT_PRESETS))
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_source_and_dam_share_km_without_losing_symbols(tmp_path, preset, scale):
    target = tmp_path / 'river.svg'
    river = model()
    render_svg(river, target, layout_preset=preset, vertical_scale=scale)
    root = ET.fromstring(target.read_text())
    labels = [e for e in texts(root) if '7.2 km' in ''.join(e.itertext())]
    assert len(labels) == 1 and labels[0].get('text-anchor') == 'end'
    assert root.find(".//*[@id='event-symbol-node-3']") is not None
    assert root.find(".//*[@id='event-symbol-way-832480450']") is not None
    mouth = root.find(".//*[@id='event-label-node-1']")
    weir = root.find(".//*[@id='event-label-node-2']")
    assert mouth.get('text-anchor') == weir.get('text-anchor') == 'end'
    assert mouth.get('x') == weir.get('x')
    # The embedded stylesheet cannot silently override these SVG attributes.
    assert '.event-label-mouth{text-anchor:middle}' not in target.read_text()


@pytest.mark.parametrize('preset', list(SVG_LAYOUT_PRESETS))
def test_named_objects_keep_their_names_but_one_km(tmp_path, preset):
    river = model()
    river.events[-1].label = 'Staumauer'
    river.events[-2].label = 'Quellanschluss'
    target = tmp_path / 'river.svg'
    render_svg(river, target, layout_preset=preset)
    labels = texts(ET.fromstring(target.read_text()))
    combined = ' '.join(''.join(e.itertext()) for e in labels)
    assert 'Staumauer' in combined and 'Quellanschluss' in combined
    assert combined.count('7.2 km') == 1


def test_equal_display_values_at_distinct_positions_are_not_deduplicated(tmp_path):
    river = model()
    river.events[-1].km = 7.21
    target = tmp_path / 'river.svg'
    render_svg(river, target)
    labels = texts(ET.fromstring(target.read_text()))
    assert sum('7.2 km' in ''.join(e.itertext()) for e in labels) == 2


def test_branch_owned_km_is_shared_by_all_events_at_that_port(tmp_path):
    river = model()
    river.events = [RiverEvent(2, 0.7, 'weir', ''), RiverEvent(None, 0.7, 'dam', '', 'way', 30)]
    river.branches = [RiverBranch(10, 'waterway_contact', 'Kreuzender Graben', 2, 0.7, 'left')]
    target = tmp_path / 'river.svg'
    render_svg(river, target)
    labels = texts(ET.fromstring(target.read_text()))
    assert not any('0.7 km' in ''.join(e.itertext()) for e in labels)
    assert '0.7 km' in ''.join(ET.fromstring(target.read_text()).find(".//*[@id='branch-label-way-10']").itertext())
