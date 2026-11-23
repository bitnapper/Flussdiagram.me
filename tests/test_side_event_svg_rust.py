"""Native side-network event symbols use model indices and exact lane coordinates."""
from copy import deepcopy
import pytest
from riverfahrplan import river_render_plan_rust as native
import native_test_api as svg
from riverfahrplan.model import RiverEvent
from test_graph_rust import worker
from test_branch_svg_rust import network

def side_model(kind='bridge', variant='spine'):
    model = network('multi')
    b = model.branches[0]
    b.path_length_km = 6.0
    b.side_paths = [dict(start_distance_km=0.0, end_distance_km=6.0, way_ids=[800]), dict(start_distance_km=2.0, end_distance_km=2.4, way_ids=[801])]
    e = RiverEvent(321, 4.0, kind, 'Name MW 🦕 & <Objekt>')
    if variant != 'spine':
        e.side_route_index = 1
    if variant == 'fractional_flat':
        b.side_paths[1]['end_distance_km'] = 3.0
    if variant == 'fractional_metro':
        b.side_paths[1]['end_distance_km'] = 2.2
    if variant == 'tiny':
        b.side_paths[1]['end_distance_km'] = 2.001
    if variant == 'collapsed':
        b.side_paths[1]['end_distance_km'] = 2.0
    if variant == 'long':
        b.side_paths[1]['end_distance_km'] = 6.0
    if variant == 'reverse':
        b.path_node_ids.reverse()
    if variant == 'fallback':
        e.side_route_index = 8
    if variant == 'no_ports':
        b.connections = []
    if variant == 'zero_length':
        b.path_length_km = 0.0
    if variant == 'no_length':
        b.path_length_km = None
    if variant == 'short':
        for i, c in enumerate(b.connections):
            c['km'] = 2.0 + i * 0.005
        b.rejoin_km = 2.01
    if variant == 'way':
        e.object_type = 'way'
        e.osm_id = 2 ** 80
    if variant == 'relation':
        e.object_type = 'relation'
        e.osm_id = 2 ** 80 + 1
    if variant == 'none':
        e.object_type = None
        e.node_id = None
    b.side_events = [e]
    return model

def assert_svg(model, preset, scale, worker, tmp_path, show_fish=True, debug=True):
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    opts = dict(layout_preset=preset, vertical_scale=scale, debug=debug, legend=True, show_fish_passes=show_fish)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()

@pytest.mark.parametrize('variant', ['route', 'fractional_flat', 'fractional_metro', 'tiny', 'collapsed', 'long', 'reverse', 'fallback', 'no_ports', 'zero_length', 'no_length', 'short', 'way', 'relation', 'none'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_route_placement_and_identity(variant, preset, side, scale, worker, tmp_path):
    model = side_model('bridge', variant)
    model.branches[0].side = side
    assert_svg(model, preset, scale, worker, tmp_path)

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('show_fish', [False, True])
def test_visibility(preset, show_fish, worker, tmp_path):
    model = side_model('fish_pass')
    assert_svg(model, preset, 'uniform', worker, tmp_path, show_fish)

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('same_object', [False, True])
def test_equal_ids_across_branches_and_events(preset, same_object, worker, tmp_path):
    model = side_model()
    branch = model.branches[0]
    other = deepcopy(branch)
    other.side = 'right'
    if same_object:
        other.side_events[0] = branch.side_events[0]
    duplicate = deepcopy(branch.side_events[0])
    duplicate.km = 7.0
    duplicate.side_route_index = 1
    branch.side_events.append(duplicate)
    model.branches.append(other)
    assert_svg(model, preset, 'uniform', worker, tmp_path)

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('parent', ['hidden_fish', 'ordinary_branch', 'no_rejoin'])
def test_parent_visibility_and_render_boundary(parent, preset, worker, tmp_path):
    model = side_model()
    branch = model.branches[0]
    if parent == 'hidden_fish':
        branch.waterway_type = 'fish_pass'
    if parent == 'ordinary_branch':
        branch.kind = 'tributary'
    if parent == 'no_rejoin':
        branch.rejoin_km = None
        branch.label = ''
    assert_svg(model, preset, 'uniform', worker, tmp_path, parent != 'hidden_fish', debug=parent != 'no_rejoin')
