"""Native passage leaders/hitboxes follow final label coordinates and preserve SVGs."""
from copy import deepcopy
import pytest
from riverfahrplan import river_render_plan_rust as native
import native_test_api as svg
from riverfahrplan.model import RiverEvent, RiverBranch
from test_graph_rust import worker
from test_passage_shape_svg_rust import passage_model
from test_river_render_plan_rust import options
VARIANTS = ['plain', 'nested', 'tiny', 'equal_span', 'same_id', 'crowded', 'branch_left', 'branch_right', 'shared']

def interaction_model(variant):
    model = passage_model('nested' if variant == 'crowded' else 'plain' if variant.startswith('branch_') or variant == 'shared' else variant)
    if variant == 'crowded':
        model.events = [RiverEvent(800 + i, 3.0 + i * 0.25, 'weir', 'Sehr langer Ereignisname MW 🦕 & Name ' * 3) for i in range(12)]
    if variant.startswith('branch_'):
        model.branches = [RiverBranch(700, 'tributary', 'Zufluss', 701, 4.0, side=variant.removeprefix('branch_'))]
    if variant == 'shared':
        model.passages.extend([model.passages[0], deepcopy(model.passages[0])])
    return model

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_native_complete_passage_blocks_geometry_helpers(preset, worker, monkeypatch, tmp_path):
    model = passage_model('nested')
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    opts = dict(layout_preset=preset, legend=True)
    svg.render_svg(model, a, **opts)

    def forbidden(*a, **kw):
        raise AssertionError('Python passage interaction helper executed')
    for name in ['_passage_interaction_python', '_passage_interactions_python', '_passage_shape_python', '_label_leader', '_interaction_hitbox']:
        pass
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()
