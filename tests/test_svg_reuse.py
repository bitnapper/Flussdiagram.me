"""Reusable SVG paint must preserve appearance, identity and local references."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import math
import os
import xml.etree.ElementTree as ET
import pytest
import native_test_api as svg
from riverfahrplan.model import RiverEvent, RiverModel
from riverfahrplan.svg_reuse import validate_references
NS = {'s': 'http://www.w3.org/2000/svg'}

def document(body):
    return '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200">' + body + '</svg>'

@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('kind', ['tributary', 'distributary'])
def test_fan_pattern_continues_in_flow_direction_at_bend(side, kind, tmp_path):
    from riverfahrplan.model_io import load_river_model_file
    model = load_river_model_file(Path(__file__).with_name('fixtures') / 'wipper_coincident_tributaries.json')
    for branch in model.branches:
        branch.side, branch.kind = (side, kind)
    path = tmp_path / 'phase.svg'
    svg.render_svg(model, path, layout_preset='metro')
    root = ET.parse(path).getroot()
    branch = model.branches[-1]
    flow = root.find(f'.//*[@id="flow-branch-way-{branch.way_id}"]')
    bus = root.find(f'.//*[@id="flow-branch-bus-way-{branch.way_id}"]')

    def values(element):
        rectangle = element.find('.//s:rect[@class="flow-pattern"]', NS)
        clip = element.find('s:clipPath/s:rect', NS)
        return (float(rectangle.get('x')), float(clip.get('width')))
    diagonal_phase, diagonal_length = values(flow)
    bus_phase, bus_length = values(bus)
    error = (bus_phase + bus_length - diagonal_phase if kind == 'distributary' else diagonal_phase + diagonal_length - bus_phase) % 20
    assert min(error, 20 - error) < 0.02
    assert flow.find('.//s:rect[@class="flow-pattern"]', NS).get('fill') == bus.find('.//s:rect[@class="flow-pattern"]', NS).get('fill')

def test_previously_generated_svg_references_remain_valid():
    root = ET.parse(Path(__file__).with_name('fixtures') / 'svg-paint-before-direct.svg').getroot()
    validate_references(root)
