"""Water labels must use real free space and wrapped labels must clear surfaces."""
from copy import deepcopy

import pytest

from riverfahrplan import metro_layout as metro
from riverfahrplan.model import RiverBranch, RiverEvent, RiverModel, RiverPassage
from riverfahrplan.svg_renderer import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg


def model(case, kind='reservoir'):
    event_km = 1.02 if case == 'free_side' else .49
    name = 'Testwehr' if case == 'free_side' else 'Sehr langes Wehr ' * 12
    return RiverModel('QTEST', 'Testfluss', 1, 2, 2, [1, 3, 2],
        events=[RiverEvent(1, 0, 'mouth', ''), RiverEvent(2, 2, 'source', ''),
                RiverEvent(11, event_km, 'weir', name)],
        branches=[RiverBranch(10, 'tributary', 'Langer Seitenarm', 3, event_km, side='left')]
                 if case == 'free_side' else [],
        passages=[RiverPassage('way', 20, kind, 'Testsee', 4, 5, .5, 1.5)])


def plan_for(value, **kwargs):
    return _build_render_plan(value, SVG_LAYOUT_PRESETS['metro'], debug=False,
        embedded=True, legend=False, show_unnamed_tributaries=False,
        show_fish_passes=False, vertical_scale='proportional', **kwargs)


@pytest.mark.parametrize('kind', ['lake', 'pond', 'reservoir', 'basin', 'sea', 'water'])
def test_water_label_rechecks_free_side_after_event_moves(kind):
    value = model('free_side', kind)
    original = deepcopy(value.as_dict())
    plan = plan_for(value)
    passage = plan.passage_placements[0]
    key = ('passage', passage['key'])
    assert plan.event_label_sides[('node', 11)] == 1
    assert plan.flexible_label_sides[key] == -1
    assert plan.label_x_positions[key] == plan.x - passage['width'] / 2 - 12
    assert plan.label_positions[key] == passage['desired_label_y']
    assert value.as_dict() == original


@pytest.mark.parametrize('kind', ['lake', 'pond', 'reservoir', 'basin', 'sea', 'water'])
def test_wrapped_event_outside_surface_still_clears_water(kind):
    value = model('wrapped', kind)
    plan = plan_for(value)
    passage = plan.passage_placements[0]
    key = ('event', ('node', 11))
    lines = plan.event_label_lines[('node', 11)]
    assert len(lines) > 3
    box = metro.text_box(plan.label_x_positions[key], plan.label_positions[key], 0,
                         plan.event_label_sides[('node', 11)], lines)
    water = (plan.x - passage['width'] / 2, passage['top_y'],
             plan.x + passage['width'] / 2, passage['bottom_y'])
    assert not metro.overlaps(box, water)
    assert plan.label_positions[key] == plan.y(.49) + 5


@pytest.mark.parametrize('line', [(0, 0, 100, 100), (100, 100, 0, 0)])
def test_connector_obstacle_uses_only_label_height_band(line):
    box = (0, 80, 20, 90)
    obstacle = metro.line_obstacle(line, box)
    assert obstacle is not None
    assert not metro.overlaps(box, obstacle)
    assert metro.overlaps((75, 80, 95, 90), metro.line_obstacle(line, (75, 80, 95, 90)))


def test_connector_outside_height_band_is_not_an_obstacle():
    assert metro.line_obstacle((0, 0, 100, 0), (20, 30, 40, 50)) is None
    assert metro.line_obstacle((0, 0, 0, 100), (20, 200, 40, 250)) is None


@pytest.mark.parametrize('case', ['free_side', 'wrapped'])
def test_native_water_label_plan_and_svg_parity(case, tmp_path):
    import os
    from test_river_render_plan_rust import assert_plan
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if not worker:
        pytest.skip('optional Rust worker required')
    value = model(case)
    opts = dict(debug=False, embedded=True, legend=False,
        show_unnamed_tributaries=False, show_fish_passes=False, vertical_scale='proportional')
    assert_plan(value, SVG_LAYOUT_PRESETS['metro'], worker, opts)
    a, b = tmp_path / 'python.svg', tmp_path / 'rust.svg'
    render_svg(value, a, layout_preset='metro', **opts)
    render_svg(value, b, layout_preset='metro', backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()
