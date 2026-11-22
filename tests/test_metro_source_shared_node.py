"""Keep a donor and another incoming source branch on their actual banks (#741)."""
from copy import deepcopy
import math
import os
from pathlib import Path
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


@pytest.mark.parametrize('direction', ['left', 'right'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [False, True])
@pytest.mark.parametrize('long_names', [False, True])
def test_same_source_bank_separates_angles_without_changing_side(tmp_path, direction, scale, embedded, long_names):
    model = same_bank_model(direction)
    if long_names:
        model.source_donor.name = 'Ein langer Quellflussname ' * 8
        model.branches[0].label = 'Ein langer Zuflussname ' * 8
    before = deepcopy(model.as_dict())
    opts = options(scale, embedded)
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS['metro'], **opts)
    branch = plan.metro_labels[('branch', 200)]
    sign = 1 if direction == 'left' else -1
    assert branch.sign == sign and abs(branch.angle) == 30
    path = tmp_path / 'source.svg'
    render_svg(model, path, layout_preset='metro', waterway_link_mode='host', **opts)
    root = ET.parse(path).getroot()
    label = root.find(".//*[@id='source-donor-label']")
    angle = float(label.get('transform').split()[0][7:])
    expected_angle = metro.source_donor_angle(model, plan.visible_branches, plan.layout.mouth_receiver_half_width)
    assert angle == pytest.approx(-sign * expected_angle, abs=.005)
    assert abs(angle) >= 60
    box = metro.text_box(float(label.get('x')), float(label.get('y')), angle, sign, [model.source_donor.name])
    donor_shape = text_footprint(float(label.get('x')), float(label.get('y')), angle, sign, [model.source_donor.name])
    branch_shape = text_footprint(branch.x, branch.y, branch.angle, branch.sign, branch.lines)
    assert donor_shape.distance(branch_shape) >= 8
    assert box[0] >= 0 and box[1] >= 0 and box[2] <= plan.width and box[3] <= plan.height
    coords = [float(v) for v in root.find(".//*[@id='source-donor-line']").get('d').split() if v not in {'M', 'L'}]
    x1, y1, x2, y2 = coords
    assert (x1 + x2) / 2 == pytest.approx(plan.x, abs=.01)
    assert (y1 + y2) / 2 == pytest.approx(plan.y(model.main_length_km), abs=.01)
    assert abs((y2 - y1) / (x2 - x1)) == pytest.approx(math.tan(math.radians(expected_angle)), abs=.001)
    assert model.as_dict() == before


@pytest.mark.parametrize('case', ['opposite_bank', 'different_node', 'outgoing', 'hidden_fish_pass', 'hidden_unnamed', 'continuation'])
def test_unrelated_source_branches_keep_normal_angle(case):
    model = same_bank_model('right')
    branch = model.branches[0]
    if case == 'opposite_bank': branch.side = 'right'
    elif case == 'different_node': branch.junction_node_id = 999
    elif case == 'outgoing': branch.kind = 'distributary'
    elif case == 'hidden_fish_pass': branch.waterway_type = 'fish_pass'
    elif case == 'hidden_unnamed': branch.label = None
    else: model.source_donor.connection_kind = 'continuation'
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS['metro'], **options())
    assert metro.source_donor_angle(model, plan.visible_branches, plan.layout.mouth_receiver_half_width) == 30


def test_explicitly_visible_unnamed_inflow_is_also_separated():
    model = same_bank_model('right')
    model.branches[0].label = None
    opts = options()
    opts['show_unnamed_tributaries'] = True
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS['metro'], **opts)
    assert metro.source_donor_angle(model, plan.visible_branches, plan.layout.mouth_receiver_half_width) == 60


@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('native', [False, True])
def test_koenigsmuehle_actual_source_model(tmp_path, scale, native):
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if native and not worker: pytest.skip('optional Rust worker required')
    model = load_river_model_file(Path(__file__).with_name('fixtures') / 'koenigsmuehle_wippra_source.json')
    opts = options(scale)
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS['metro'], **opts)
    donor_sign = -1
    donor = model.source_donor
    assert donor.name == 'Wipper' and donor.flow_direction == 'right'
    incoming = next(branch for branch in model.branches if branch.label == 'Hasselbach')
    label = plan.metro_labels[('branch', incoming.way_id)]
    assert label.sign == donor_sign and label.angle == 30
    assert metro.source_donor_angle(model, plan.visible_branches, plan.layout.mouth_receiver_half_width) == 60
    a = tmp_path / 'python.svg'
    render_svg(model, a, layout_preset='metro', **opts)
    root = ET.parse(a).getroot()
    source_label = root.find(".//*[@id='source-donor-label']")
    donor_shape = text_footprint(float(source_label.get('x')), float(source_label.get('y')),
        60, donor_sign, [donor.name])
    branch_shape = text_footprint(label.x, label.y, label.angle, label.sign, label.lines)
    assert donor_shape.distance(branch_shape) >= 8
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
