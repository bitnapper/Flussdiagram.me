"""Wipper regression: distinct waterways at one node must not share a text ray."""
from copy import deepcopy
import itertools
import math
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import pytest
from shapely.geometry import LineString, Polygon

from riverfahrplan.model_io import load_river_model_file
from riverfahrplan import metro_layout as metro
from riverfahrplan import svg_renderer as svg

FIXTURE = Path(__file__).with_name('fixtures') / 'wipper_coincident_tributaries.json'


def footprint(spec):
    width = max(map(metro.text_width, spec.lines))
    u0, u1 = (-width, 0) if spec.sign < 0 else (0, width)
    v0, v1 = -(len(spec.lines) - 1) * 20 - 18, 6
    c, s = math.cos(math.radians(spec.angle)), math.sin(math.radians(spec.angle))
    return Polygon([(spec.x + u*c - v*s, spec.y + u*s + v*c)
                    for u,v in [(u0,v0),(u1,v0),(u1,v1),(u0,v1)]])


@pytest.mark.parametrize('backend', ['python', 'compare'])
@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('kind', ['tributary', 'distributary'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('count', [2, 3])
def test_same_node_connections_keep_short_parallel_rays(backend, side, kind, scale, count, tmp_path):
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if backend != 'python' and not worker:
        pytest.skip('optional Rust worker required')
    model = load_river_model_file(FIXTURE)
    if count == 3:
        extra = deepcopy(model.branches[0]); extra.way_id = 999; extra.label = 'Dritter Zufluss mit einem längeren Namen für mehrere Zeilen'
        model.branches.append(extra)
    for branch in model.branches:
        branch.side, branch.kind = side, kind
    plan = svg._build_render_plan(model, svg.SVG_LAYOUT_PRESETS['metro'], debug=False,
        embedded=True, legend=False, show_unnamed_tributaries=False, show_fish_passes=False,
        vertical_scale=scale, backend=backend, rust_command=worker)
    specs = [plan.metro_labels[('branch', b.way_id)] for b in model.branches]
    for a,b in itertools.combinations(specs, 2):
        assert not footprint(a).intersects(footprint(b))
    for spec in specs:
        assert abs(spec.angle) == 30
        assert spec.length == plan.layout.branch_length
        assert 0 <= spec.box[0] <= spec.box[2] <= plan.width
        assert 0 <= spec.box[1] <= spec.box[3] <= plan.height
    output = tmp_path / 'river.svg'
    svg.render_svg(model, output, layout_preset='metro', vertical_scale=scale,
                   debug=False, embedded=True, legend=False,
                   show_unnamed_tributaries=False, show_fish_passes=False,
                   backend=backend, rust_command=worker)
    root = ET.parse(output).getroot()
    # Shared straight segments get one complete chevron band, painted by the
    # outermost lane after the shorter overlapping strokes. Cover both flow
    # directions and avoid doubled patterns where several lanes share the bus.
    owner = max(zip(model.branches, specs), key=lambda item: abs(item[1].origin_x))
    bus_id = f'flow-branch-bus-way-{owner[0].way_id}'
    bands = [element for element in root.iter()
             if element.get('id', '').startswith('flow-branch-bus-way-')
             and 'clip' not in element.get('id', '')]
    assert len(bands) == 1 and bands[0].get('id') == bus_id
    clip = bands[0].find('.//{http://www.w3.org/2000/svg}rect')
    assert float(clip.get('width')) == pytest.approx(abs(owner[1].origin_x), abs=.01)
    parents = {child: parent for parent in root.iter() for child in parent}
    angle = 0 if (side == 'right') == (kind == 'distributary') else 180
    assert parents[bands[0]].get('transform').endswith(f'rotate({angle:.4f})')
    for branch,spec in zip(model.branches, specs):
        labels = root.findall(f".//*[@id='branch-label-way-{branch.way_id}']")
        assert len(labels) == 1 and branch.label in ' '.join(labels[0].itertext())
        path = root.find(f".//*[@id='branch-path-way-{branch.way_id}']").get('d')
        coordinates = list(map(float, re.findall(r'-?\d+\.\d+', path)))
        points = list(zip(coordinates[::2],coordinates[1::2]))
        assert points[0] == pytest.approx((plan.x, plan.y(branch.junction_km)), abs=.01)
        line = LineString(points).buffer(2.5)
        for other in specs:
            if other is not spec:
                assert not line.intersects(footprint(other))


@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [False, True])
def test_wipper_saved_model_native_svg_parity(scale, embedded, tmp_path):
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if not worker:
        pytest.skip('optional Rust worker required')
    model = load_river_model_file(FIXTURE)
    a,b = tmp_path/'python.svg', tmp_path/'compare.svg'
    opts = dict(layout_preset='metro', vertical_scale=scale, embedded=embedded)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()
