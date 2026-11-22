"""Preserve the donor and place an extra source inflow 90 degrees to the stem (#741)."""
from copy import deepcopy
import math
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import pytest
from shapely.geometry import Polygon

from riverfahrplan import metro_layout as metro
from riverfahrplan.model import RiverBranch
from riverfahrplan.model_io import load_river_model_file
from riverfahrplan.svg_renderer import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg
from test_metro_source_angles import donor_model


def options(scale='uniform', embedded=True):
    return dict(debug=False, embedded=embedded, legend=False,
                show_unnamed_tributaries=False, show_fish_passes=False, vertical_scale=scale)


def same_bank_model(direction):
    model = donor_model(direction)
    model.branches = [RiverBranch(200, 'tributary', 'Zulauf', model.source_node_id,
        model.main_length_km, side='right' if direction == 'left' else 'left')]
    return model


def text_footprint(x, y, angle, sign, lines):
    width = max(map(metro.text_width, lines), default=0)
    low, high = (-width, 0) if sign < 0 else (0, width)
    top = -18 - (len(lines) - 1) * 20
    cosine, sine = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return Polygon([(x + u * cosine - v * sine, y + u * sine + v * cosine)
                    for u, v in [(low, top), (high, top), (high, 6), (low, 6)]])


def donor_and_inflow_assertions(root, plan, model, incoming):
    branch = plan.metro_labels[('branch', incoming.way_id)]
    sign = 1 if model.source_donor.flow_direction == 'left' else -1
    assert branch.sign == sign and branch.angle == 0 and branch.horizontal
    dx, dy = branch.outer_x - plan.x, branch.outer_y - plan.y(model.main_length_km)
    assert dy == pytest.approx(0)  # Horizontal: below the donor, perpendicular to the stem.
    assert math.degrees(math.atan2(abs(dx), dy)) == pytest.approx(90)
    label = root.find(".//*[@id='source-donor-label']")
    angle = float(label.get('transform').split()[0][7:])
    assert angle == -sign * 30
    donor_shape = text_footprint(float(label.get('x')), float(label.get('y')),
                                 angle, sign, [model.source_donor.name])
    branch_shape = text_footprint(branch.x, branch.y, branch.angle, sign, branch.lines)
    assert donor_shape.distance(branch_shape) >= 8
    x1, y1, x2, y2 = [float(v) for v in root.find(".//*[@id='source-donor-line']").get('d').split() if v not in {'M', 'L'}]
    half = plan.layout.mouth_receiver_half_width
    assert (x1, x2) == pytest.approx((plan.x + sign * half, plan.x - sign * half), abs=.01)
    assert (y1, y2) == pytest.approx((plan.y(model.main_length_km) - half * metro.SLOPE,
                                    plan.y(model.main_length_km) + half * metro.SLOPE), abs=.01)
    for shape in [donor_shape, branch_shape]:
        low_x, low_y, high_x, high_y = shape.bounds
        assert low_x >= 0 and low_y >= 0 and high_x <= plan.width and high_y <= plan.height
    # Arrow geometry still runs from the incoming branch towards the source node.
    flow = root.find(f".//*[@id='flow-branch-way-{incoming.way_id}']")
    parents = {child: parent for parent in root.iter() for child in parent}
    transform = parents[flow].get('transform')
    flow_angle = float(re.search(r'rotate\(([^)]+)\)', transform)[1])
    assert math.remainder(flow_angle - math.degrees(math.atan2(-dy, -dx)), 360) == pytest.approx(0, abs=.001)


@pytest.mark.parametrize('direction', ['left', 'right'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [False, True])
@pytest.mark.parametrize('long_names', [False, True])
def test_extra_source_inflow_is_between_unchanged_donor_and_stem(tmp_path, direction, scale, embedded, long_names):
    model = same_bank_model(direction)
    if long_names:
        model.source_donor.name = 'Ein langer Quellflussname ' * 8
        model.branches[0].label = 'Ein langer Zuflussname ' * 8
    before = deepcopy(model.as_dict())
    opts = options(scale, embedded)
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS['metro'], **opts)
    path = tmp_path / 'source.svg'
    render_svg(model, path, layout_preset='metro', waterway_link_mode='host', **opts)
    donor_and_inflow_assertions(ET.parse(path).getroot(), plan, model, model.branches[0])
    assert model.as_dict() == before


@pytest.mark.parametrize('case', ['opposite_bank', 'different_node', 'outgoing', 'hidden_fish_pass', 'hidden_unnamed', 'continuation'])
def test_unrelated_source_branches_keep_normal_geometry(case):
    model = same_bank_model('right')
    branch = model.branches[0]
    if case == 'opposite_bank': branch.side = 'right'
    elif case == 'different_node': branch.junction_node_id = 999
    elif case == 'outgoing': branch.kind = 'distributary'
    elif case == 'hidden_fish_pass': branch.waterway_type = 'fish_pass'
    elif case == 'hidden_unnamed': branch.label = None
    else: model.source_donor.connection_kind = 'continuation'
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS['metro'], **options())
    if case in {'hidden_fish_pass', 'hidden_unnamed'}:
        assert ('branch', 200) not in plan.metro_labels
    else:
        spec = plan.metro_labels[('branch', 200)]
        assert abs(spec.angle) == 30
        assert spec.outer_y < plan.y(model.main_length_km) if case != 'outgoing' else spec.outer_y > plan.y(model.main_length_km)


def test_explicitly_visible_unnamed_inflow_is_also_separated():
    model = same_bank_model('right')
    model.branches[0].label = None
    opts = options()
    opts['show_unnamed_tributaries'] = True
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS['metro'], **opts)
    spec = plan.metro_labels[('branch', 200)]
    assert spec.angle == 0 and spec.horizontal
    assert spec.outer_y == pytest.approx(plan.y(model.main_length_km))


@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('native', [False, True])
def test_koenigsmuehle_actual_source_model(tmp_path, scale, native):
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if native and not worker: pytest.skip('optional Rust worker required')
    model = load_river_model_file(Path(__file__).with_name('fixtures') / 'koenigsmuehle_wippra_source.json')
    opts = options(scale)
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS['metro'], **opts)
    assert model.source_donor.name == 'Wipper'
    incoming = next(branch for branch in model.branches if branch.label == 'Hasselbach')
    a = tmp_path / 'python.svg'
    render_svg(model, a, layout_preset='metro', **opts)
    donor_and_inflow_assertions(ET.parse(a).getroot(), plan, model, incoming)
    if native:
        from test_river_render_plan_rust import assert_plan
        assert_plan(model, SVG_LAYOUT_PRESETS['metro'], worker, opts)
        b = tmp_path / 'rust.svg'
        render_svg(model, b, layout_preset='metro', backend='compare', rust_command=worker, **opts)
        assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('direction', ['left', 'right'])
@pytest.mark.parametrize('long_names', [False, True])
def test_native_mirrored_source_bank_parity(direction, long_names):
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if not worker: pytest.skip('optional Rust worker required')
    from test_river_render_plan_rust import assert_plan
    model = same_bank_model(direction)
    if long_names:
        model.source_donor.name = 'Ein langer Quellflussname ' * 8
        model.branches[0].label = 'Ein langer Zuflussname ' * 8
    assert_plan(model, SVG_LAYOUT_PRESETS['metro'], worker, options())
