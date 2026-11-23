"""Native paths/arrows of children attached to side spines and inner routes."""
from copy import deepcopy
import pytest
from riverfahrplan import river_render_plan_rust as native
import native_test_api as svg
from riverfahrplan.model import RiverBranch
from test_graph_rust import worker
from test_side_route_svg_rust import route_model
VARIANTS = ['spine', 'route', 'fallback', 'fractional_flat', 'fractional_metro', 'short', 'tiny', 'reverse_interval', 'no_ports', 'no_length', 'many', 'huge_id', 'tunnel']

def child_model(variant='spine', kind='tributary'):
    model = route_model(variant)
    parent = model.branches[0]
    child = RiverBranch(901, kind, 'Zufluss MW 🦕 & <Name>', 902, 4.0, side_route_index=None if variant == 'spine' else 1, side_distance_km=2.0)
    if variant == 'fallback':
        child.side_route_index = 9
    if variant == 'huge_id':
        child.way_id = 2 ** 85
        child.relation_id = 2 ** 90
    if variant == 'tunnel':
        child.underground = True
    parent.side_tributaries = [child]
    if variant == 'many':
        for i in range(5):
            other = deepcopy(child)
            other.way_id += i + 1
            other.junction_km += i * 0.01
            other.label += ' sehr langer Name ' * 3
            parent.side_tributaries.append(other)
    return model

def assert_svg(model, preset, scale, worker, tmp_path, **extra):
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    opts = dict(layout_preset=preset, vertical_scale=scale, debug=True, legend=True, **extra)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()

@pytest.mark.parametrize('variant', VARIANTS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('side', ['left', 'right'])
def test_complete_child_geometry(variant, preset, scale, side, worker, tmp_path):
    model = child_model(variant)
    model.branches[0].side = side
    assert_svg(model, preset, scale, worker, tmp_path)

@pytest.mark.parametrize('kind', ['tributary', 'distributary', 'waterway_contact', 'transfer_source', 'transfer_destination', 'custom'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('side', ['left', 'right'])
def test_reference_kind_and_transfer_directions(kind, preset, side, worker, tmp_path):
    model = child_model('route', 'transfer' if kind.startswith('transfer_') else kind)
    model.branches[0].side = side
    if kind.startswith('transfer_'):
        model.branches[0].side_tributaries[0].transfer_role = kind.removeprefix('transfer_')
    assert_svg(model, preset, 'uniform', worker, tmp_path)

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('same_object', [False, True])
def test_equal_ids_and_shared_child_objects(preset, same_object, worker, tmp_path):
    model = child_model('route')
    other = deepcopy(model.branches[0])
    other.side = 'right'
    if same_object:
        other.side_tributaries[0] = model.branches[0].side_tributaries[0]
    else:
        other.side_tributaries[0].junction_km = 7.0
    model.branches.append(other)
    assert_svg(model, preset, 'uniform', worker, tmp_path)

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('variant', ['unnamed_hidden', 'unnamed_shown', 'fish_hidden', 'parent_hidden'])
def test_child_visibility(variant, preset, worker, tmp_path):
    model = child_model('route')
    p = model.branches[0]
    child = p.side_tributaries[0]
    if variant.startswith('unnamed'):
        child.label = ''
    if variant == 'fish_hidden':
        child.waterway_type = 'fish_pass'
    if variant == 'parent_hidden':
        p.waterway_type = 'fish_pass'
    assert_svg(model, preset, 'uniform', worker, tmp_path, show_unnamed_tributaries=variant == 'unnamed_shown', show_fish_passes=False)

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_full_native_svg_blocks_child_and_flow_helpers(preset, worker, monkeypatch, tmp_path):
    model = child_model('many')
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    opts = dict(layout_preset=preset, legend=True)
    svg.render_svg(model, a, **opts)

    def forbidden(*a, **kw):
        raise AssertionError('Python child serializer executed')
    for name in ['_render_side_tributary_geometry_python', '_side_tributary_geometry_python', '_horizontal_flow_indicator', '_vertical_flow_indicator', '_diagonal_flow_indicator']:
        pass
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()
