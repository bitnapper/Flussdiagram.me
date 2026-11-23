"""Preserve the donor and place an extra source inflow 90 degrees to the stem (#741)."""
from copy import deepcopy
import math
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import pytest
from shapely.geometry import Polygon
from riverfahrplan.model import RiverBranch
from riverfahrplan.model_io import load_river_model_file
from native_test_api import SVG_LAYOUT_PRESETS, _build_render_plan, render_svg
from test_metro_source_angles import donor_model

def options(scale='uniform', embedded=True):
    return dict(debug=False, embedded=embedded, legend=False, show_unnamed_tributaries=False, show_fish_passes=False, vertical_scale=scale)

def same_bank_model(direction):
    model = donor_model(direction)
    model.branches = [RiverBranch(200, 'tributary', 'Zulauf', model.source_node_id, model.main_length_km, side='right' if direction == 'left' else 'left')]
    return model

@pytest.mark.parametrize('case', ['opposite_bank', 'different_node', 'outgoing', 'hidden_fish_pass', 'hidden_unnamed', 'continuation'])
def test_unrelated_source_branches_keep_normal_geometry(case):
    model = same_bank_model('right')
    branch = model.branches[0]
    if case == 'opposite_bank':
        branch.side = 'right'
    elif case == 'different_node':
        branch.junction_node_id = 999
    elif case == 'outgoing':
        branch.kind = 'distributary'
    elif case == 'hidden_fish_pass':
        branch.waterway_type = 'fish_pass'
    elif case == 'hidden_unnamed':
        branch.label = None
    else:
        model.source_donor.connection_kind = 'continuation'
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS['metro'], **options())
    if case in {'hidden_fish_pass', 'hidden_unnamed'}:
        assert ('branch', 200) not in plan.metro_labels
    else:
        spec = plan.metro_labels['branch', 200]
        assert abs(spec.angle) == 30
        assert spec.outer_y < plan.y(model.main_length_km) if case != 'outgoing' else spec.outer_y > plan.y(model.main_length_km)

def test_explicitly_visible_unnamed_inflow_is_also_separated():
    model = same_bank_model('right')
    model.branches[0].label = None
    opts = options()
    opts['show_unnamed_tributaries'] = True
    plan = _build_render_plan(model, SVG_LAYOUT_PRESETS['metro'], **opts)
    spec = plan.metro_labels['branch', 200]
    assert spec.angle == 0 and spec.horizontal
    assert spec.outer_y == pytest.approx(plan.y(model.main_length_km))

@pytest.mark.parametrize('direction', ['left', 'right'])
@pytest.mark.parametrize('long_names', [False, True])
def test_native_mirrored_source_bank_parity(direction, long_names):
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if not worker:
        pytest.skip('optional Rust worker required')
    model = same_bank_model(direction)
    if long_names:
        model.source_donor.name = 'Ein langer Quellflussname ' * 8
        model.branches[0].label = 'Ein langer Zuflussname ' * 8
    plan=_build_render_plan(model, SVG_LAYOUT_PRESETS['metro'],rust_command=worker,**options())
    assert plan.width >= SVG_LAYOUT_PRESETS['metro'].width
    assert plan.height > 0
