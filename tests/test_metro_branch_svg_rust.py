"""Native diagonal branch paths, clipped tunnel sections and chevrons."""
from copy import deepcopy
import pytest
from flussdiagramme import river_render_plan_rust as native
import native_test_api as svg
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_branch_svg_rust import network, VARIANTS
from test_river_render_plan_rust import options
from test_label_footprint_regression import make_model
from test_metro_regressions_259 import simple_model
from test_metro_regressions_261 import model_with_side_features

def parity(model, worker, tmp_path, **opts):
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = {'layout_preset': 'metro', 'debug': True, 'legend': True,
            'show_unnamed_tributaries': True, 'show_fish_passes': True,
            'waterway_link_mode': 'host', **opts}
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()

@pytest.mark.parametrize('case', reference.CASES)
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [False, True])
def test_complete_corpus_svg(case, scale, embedded, worker, tmp_path):
    parity(fixture_model(case), worker, tmp_path, vertical_scale=scale, embedded=embedded)

@pytest.mark.parametrize('variant', VARIANTS)
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('side', ['left', 'right'])
def test_side_networks_and_direct_branches(variant, scale, side, worker, tmp_path):
    model = network(variant); model.branches[0].side = side
    parity(model, worker, tmp_path, vertical_scale=scale, debug=variant != 'unknown')

@pytest.mark.parametrize('interval', [[-2., 12.], [2., 8.], [4., 6.], [8., 2.],
                                      [0., 0.], [-5., -2.], [12., 14.], [2., 2.1], [7.9, 8.]])
@pytest.mark.parametrize('side', ['left', 'right'])
def test_tunnel_clipping_at_diagonal_transitions(interval, side, worker, tmp_path):
    model = network('reverse'); branch = model.branches[0]
    branch.side = side; branch.underground_sections = [interval]
    parity(model, worker, tmp_path)

@pytest.mark.parametrize('constructor', [make_model, simple_model, model_with_side_features])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_real_side_detail_and_label_regressions(constructor, scale, worker, tmp_path):
    parity(constructor(), worker, tmp_path, vertical_scale=scale)

def test_full_native_svg_blocks_reference_serializer(worker, monkeypatch, tmp_path):
    model = network('multi')
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    svg.render_svg(model, a, layout_preset='metro')

    def forbidden(*a, **kw):
        raise AssertionError('Python metro serializer executed')
    pass
    svg.render_svg(model, b, layout_preset='metro', backend='rust', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()

@pytest.mark.parametrize('same_object', [False, True])
def test_repeated_way_ids_and_objects(same_object, worker, tmp_path):
    model = network('multi'); other = model.branches[0] if same_object else deepcopy(model.branches[0])
    if not same_object: other.side = 'right'; other.connections[0]['km'] = 1.
    model.branches.append(other)
    parity(model, worker, tmp_path)

@pytest.mark.parametrize('role', ['source', 'destination'])
@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_transfer_direction(role, side, scale, worker, tmp_path):
    model = network('transfer'); model.branches[0].transfer_role = role
    model.branches[0].side = side
    parity(model, worker, tmp_path, vertical_scale=scale)
