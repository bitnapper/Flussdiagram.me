"""Water labels must use real free space and wrapped labels must clear surfaces."""
from copy import deepcopy
import pytest
from flussdiagramme.model import RiverBranch, RiverEvent, RiverModel, RiverPassage
from native_test_api import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg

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
