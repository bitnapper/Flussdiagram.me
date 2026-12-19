"""Reusable SVG paint must preserve appearance, identity and local references."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import math
import os
import xml.etree.ElementTree as ET
import pytest
import native_test_api as svg
from flussdiagramme.model import RiverBranch, RiverEvent, RiverModel
from flussdiagramme.svg_reuse import validate_references
NS = {'s': 'http://www.w3.org/2000/svg'}

def document(body):
    return '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200">' + body + '</svg>'

@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('kind', ['tributary', 'distributary'])
def test_fan_pattern_resumes_after_rounded_bend(side, kind, tmp_path):
    from flussdiagramme.model_io import load_river_model_file
    model = load_river_model_file(Path(__file__).with_name('fixtures')/'wipper_coincident_tributaries.json')
    for branch in model.branches: branch.side, branch.kind = side, kind
    path=tmp_path/'phase.svg'; svg.render_svg(model,path,layout_preset='metro')
    root=ET.parse(path).getroot(); branch=model.branches[-1]
    flow=root.find(f'.//*[@id="flow-branch-way-{branch.way_id}"]')
    bus=root.find(f'.//*[@id="flow-branch-bus-way-{branch.way_id}"]')
    def values(element):
        rectangle=element.find('.//s:rect[@class="flow-pattern"]',NS)
        clip=element.find('s:clipPath/s:rect',NS)
        return float(rectangle.get('x')),float(clip.get('width'))
    diagonal_phase,diagonal_length=values(flow);bus_phase,bus_length=values(bus)
    path = root.find(f'.//*[@id="branch-path-way-{branch.way_id}"]').get('d').split()
    assert path[::3][:2] == ['M', 'L']
    assert path[6] == 'Q' and path[11] == 'L'
    before = tuple(map(float, path[4:6]))
    corner = tuple(map(float, path[7:9]))
    after = tuple(map(float, path[9:11]))
    end = tuple(map(float, path[12:14]))
    assert before[1] == corner[1]
    assert math.dist(before, corner) == pytest.approx(9, abs=.02)
    assert math.dist(corner, after) == pytest.approx(9, abs=.02)
    assert math.dist(corner, after) + math.dist(after, end) == pytest.approx(math.dist(corner, end), abs=.02)
    gap = math.dist(before, corner) + math.dist(corner, after)
    error = ((bus_phase + bus_length - diagonal_phase) if kind == 'distributary' else
             (diagonal_phase + diagonal_length - bus_phase)) + gap
    assert math.remainder(error, 20) == pytest.approx(0, abs=.03)
    assert flow.find('.//s:rect[@class="flow-pattern"]',NS).get('fill') == bus.find('.//s:rect[@class="flow-pattern"]',NS).get('fill')


@pytest.mark.parametrize('side', ['left', 'right'])
def test_short_metro_side_arm_keeps_straight_spine_and_ports(side, tmp_path):
    branch = RiverBranch(10, 'side_stream', 'Seitenarm', 3, 1., side=side,
                         rejoin_node_id=4, rejoin_km=2.)
    model = RiverModel('Q1', 'Fluss', 1, 2, 3., [1, 3, 4, 2], branches=[branch])
    output = tmp_path / 'side-arm.svg'
    svg.render_svg(model, output, layout_preset='metro')
    root = ET.parse(output).getroot()
    tokens = root.find('.//*[@id="branch-path-way-10"]').get('d').split()
    assert [t for t in tokens if t.isalpha()] == ['M', 'L', 'Q', 'L', 'Q', 'L']
    start, first, upper_corner, upper_spine, lower_spine, lower_corner, last, end = (
        tuple(map(float, tokens[i:i+2])) for i in (1, 4, 7, 9, 12, 15, 17, 20)
    )
    assert start[0] == end[0]
    assert upper_corner[0] == upper_spine[0] == lower_spine[0] == lower_corner[0]
    assert upper_corner[1] < upper_spine[1] < lower_spine[1] < lower_corner[1]
    assert 0 < math.dist(first, upper_corner) < 9
    assert 0 < math.dist(last, lower_corner) < 9
    for port, tangent, corner in ((start, first, upper_corner), (end, last, lower_corner)):
        angle = math.degrees(math.atan2(abs(tangent[1] - port[1]), abs(tangent[0] - port[0])))
        assert angle == pytest.approx(30, abs=.03)
        assert math.dist(port, tangent) + math.dist(tangent, corner) == pytest.approx(math.dist(port, corner), abs=.02)

def test_previously_generated_svg_references_remain_valid():
    root = ET.parse(Path(__file__).with_name('fixtures')/'svg-paint-before-direct.svg').getroot()
    validate_references(root)


@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('reverse', [False, True])
def test_metro_rounds_only_terminal_ports_and_reuses_curves_for_tunnels(side, reverse, tmp_path):
    connections = [
        {'node_id': 20, 'km': 2., 'role': 'inlet'},
        {'node_id': 30, 'km': 4., 'role': 'inlet'},
        {'node_id': 40, 'km': 6., 'role': 'inlet'},
        {'node_id': 10, 'km': 8., 'role': 'outlet'},
    ]
    if reverse:
        connections.reverse()
    branch = RiverBranch(123, 'side_stream', 'Nebenarm', 10, 8., side=side,
                         rejoin_node_id=20, rejoin_km=2., connections=connections,
                         path_node_ids=[10, 20], underground_sections=[[8., 2.], [3., 6.]])
    model = RiverModel('Q1', 'Fluss', 1, 2, 10., [], branches=[branch])
    output = tmp_path / 'side-network.svg'
    svg.render_svg(model, output, layout_preset='metro', vertical_scale='proportional')
    root = ET.parse(output).getroot()
    def path(identifier):
        return root.find(f'.//*[@id="{identifier}"]').get('d')

    branch_path = path('branch-path-way-123')
    main, inner1, inner2 = branch_path.split(' M ')
    assert main.count(' Q ') == 2
    assert all(' Q ' not in inner and inner.count(' L ') == 1 for inner in (inner1, inner2))
    assert path('underground-branch-way-123-0') == branch_path
    assert ' Q ' not in path('underground-branch-way-123-1')


@pytest.mark.parametrize('side', ['left', 'right'])
def test_metro_separates_a_direct_outlet_from_a_side_arm_at_the_same_node(side, tmp_path):
    side_arm = RiverBranch(10, 'side_stream', None, 3, 2., side=side, rejoin_node_id=4,
                           rejoin_km=1., connections=[
                               {'node_id': 3, 'km': 2., 'role': 'outlet'},
                               {'node_id': 4, 'km': 1., 'role': 'inlet'},
                           ])
    outlet = RiverBranch(11, 'distributary', 'Ausleitung', 3, 2., side=side)
    model = RiverModel('Q1', 'Fluss', 1, 2, 3., [1, 4, 3, 2], branches=[side_arm, outlet])
    path = tmp_path / 'river.svg'
    svg.render_svg(model, path, layout_preset='metro')
    root = ET.parse(path).getroot()
    def branch_path(way):
        return root.find(f'.//*[@id="branch-path-way-{way}"]').get('d').split()
    arm = branch_path(10)
    direct = branch_path(11)
    origin = tuple(map(float, arm[1:3]))
    assert tuple(map(float, direct[1:3])) == origin
    assert float(direct[5]) == origin[1]
    assert 'Q' in direct
    assert abs(float(direct[4]) - origin[0]) > 42
    suffix = direct[direct.index('Q') + 3:]
    tangent_x, tangent_y, _, end_x, end_y = suffix
    assert math.degrees(math.atan2(float(end_y) - float(tangent_y),
                                  abs(float(end_x) - float(tangent_x)))) == pytest.approx(30, abs=.03)
