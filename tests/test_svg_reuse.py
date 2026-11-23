"""Reusable SVG paint must preserve appearance, identity and local references."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import math
import os
import xml.etree.ElementTree as ET

import pytest
from riverfahrplan import svg_renderer as svg
from riverfahrplan.model import RiverEvent, RiverModel
from riverfahrplan.svg_reuse import complete_svg, validate_references

NS = {'s': 'http://www.w3.org/2000/svg'}


def document(body):
    return '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200">' + body + '</svg>'


def test_chevrons_are_pattern_cells_not_one_polygon_per_repeat():
    for length in [42, 10000, 1e12]:
        body = ''.join(svg._diagonal_flow_indicator(0, 10+i*20, length, 10+i*20, 5, f'flow-{i}', '', phase)
                       for i, phase in enumerate([0, 3.25, 17.99]))
        assert "<polygon" not in body and "<pattern" not in body
        assert len(body) < 2400  # Includes clips/transforms, independent of repeat count.
        result = complete_svg(document(body)); root = ET.fromstring(result)
        assert len(root.findall('.//s:pattern', NS)) == 1
        assert len(root.findall('.//s:polygon', NS)) == 1
        assert len(root.findall('.//s:rect[@class="flow-pattern"]', NS)) == 3
        validate_references(root)
        assert complete_svg(result) == result
        assert len(result) < 2500


def test_event_instances_and_legend_share_graphics_without_sharing_identity():
    kinds = ['weir', 'bridge', 'dam', 'ford', 'waterfall', 'waterbody', 'fish_pass', 'source', 'mouth', 'aqueduct', 'air_shaft', 'mine_shaft']
    body = []
    for index, kind in enumerate(kinds):
        for instance in range(3):
            event = RiverEvent(index*10+instance, 1, kind, 'Name')
            body.append(svg._event_symbol(event, 20+instance*30, 40+index*30))
    assert all('<use ' in fragment and not any(tag in fragment for tag in ('<path','<circle','<ellipse')) for fragment in body)
    root = ET.fromstring(complete_svg(document(''.join(body))))
    validate_references(root)
    assert len(root.findall('.//s:symbol', NS)) == len(kinds)
    uses = root.findall('.//s:use', NS)
    assert len(uses) == 3*len(kinds)
    assert sorted(Counter(e.get('href') for e in uses).values()) == [3]*len(kinds)
    for index, kind in enumerate(kinds):
        for instance in range(3):
            element = root.find(f'.//*[@id="event-symbol-node-{index*10+instance}"]')
            assert element is not None and element.find('s:use', NS) is not None
    assert not root.findall('.//s:defs//s:title', NS)


def test_pattern_phase_is_emitted_directly():
    phase = 3.25
    root = ET.fromstring(complete_svg(document(svg._diagonal_flow_indicator(0, 0, 100, 0, 5, 'flow', '', phase))))
    rectangle = root.find('.//s:rect[@class="flow-pattern"]', NS)
    assert rectangle.get('x') == '3.25'
    assert rectangle.get('transform') == 'translate(-3.25 0)'


@pytest.mark.parametrize('corruption', ['external_use', 'missing_use', 'duplicate', 'external_pattern', 'cycle'])
def test_reuse_reference_validation(corruption):
    root = ET.fromstring(complete_svg(document(svg._event_symbol(RiverEvent(1,1,'weir',''),20,20))))
    use = root.find('.//s:use', NS); symbol = root.find('.//s:symbol', NS)
    if corruption == 'external_use': use.set('href', 'https://example.org/icon.svg#x')
    if corruption == 'missing_use': use.set('href', '#rfp-symbol-missing')
    if corruption == 'duplicate': root.append(deepcopy(symbol))
    if corruption == 'external_pattern': symbol.set('href', 'https://example.org/icon.svg')
    if corruption == 'cycle': symbol.append(deepcopy(use))
    with pytest.raises(ValueError): validate_references(root)


@pytest.mark.parametrize('backend', ['python', 'compare'])
def test_complete_document_definitions_and_symbols(backend, tmp_path):
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if backend != 'python' and not worker: pytest.skip('optional Rust worker required')
    model = RiverModel('Q1','Reuse',1,2,10,[2,1], events=[RiverEvent(i, i/10, 'bridge', 'Brücke') for i in range(3,33)])
    path = tmp_path/'river.svg'
    svg.render_svg(model,path,layout_preset='metro',legend=True,backend=backend,rust_command=worker)
    root = ET.parse(path).getroot(); validate_references(root)
    assert len(root.findall('.//s:symbol',NS)) == 1
    assert len(root.findall('.//s:use',NS)) == 31
    assert len(root.findall('.//s:pattern',NS)) == 1


def test_waterbody_and_fish_glyphs_share_definitions_across_uses():
    body = (svg._event_symbol(RiverEvent(1,1,'waterbody',''),20,20)
            + svg._water_area_event(50,20)
            + svg._event_symbol(RiverEvent(2,1,'fish_pass',''),80,20)
            + svg._fish_pass_symbol('fish-branch',110,20,'left'))
    root = ET.fromstring(complete_svg(document(body)))
    assert len(root.findall('.//s:symbol',NS)) == 2
    assert sorted(Counter(e.get('href') for e in root.findall('.//s:use',NS)).values()) == [2,2]


@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('kind', ['tributary', 'distributary'])
def test_fan_pattern_continues_in_flow_direction_at_bend(side, kind, tmp_path):
    from riverfahrplan.model_io import load_river_model_file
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
    error = ((bus_phase+bus_length-diagonal_phase) if kind=='distributary' else
             (diagonal_phase+diagonal_length-bus_phase)) % 20
    assert min(error,20-error) < .02
    assert flow.find('.//s:rect[@class="flow-pattern"]',NS).get('fill') == bus.find('.//s:rect[@class="flow-pattern"]',NS).get('fill')


def test_reuse_preserves_symbol_pixels_and_pattern_footprint():
    # Optional renderer verification; no browser JS or new runtime dependency.
    cairosvg=pytest.importorskip('cairosvg')
    from PIL import Image,ImageChops,ImageStat
    import io
    css=('.event-symbol{fill:#fff;stroke:#333;stroke-width:2}'
         '.event-source,.event-mouth{stroke:#087ea0}.symbol-backdrop{fill:#fff;stroke:#333}'
         '.event-symbol .symbol-line{fill:none;stroke:#333}.symbol-solid,.symbol-stone{fill:#333;stroke:none}'
         '.symbol-water{fill:none;stroke:#087ea0}.symbol-spill{fill:none;stroke:#fff}'
         '.fish-pass-symbol-tail,.fish-pass-symbol-body{fill:#fff;stroke:#333}'
         '.fish-pass-symbol-eye{fill:#087ea0}.flow-chevron{fill:#fff;stroke:none}')
    kinds=['source','mouth','weir','dam','waterfall','ford','bridge','aqueduct','air_shaft','mine_shaft','fish_pass','waterbody']
    body=''.join(svg._event_symbol(RiverEvent(i,1,k,''),30+i*35,40) for i,k in enumerate(kinds))
    body+='<path stroke="#21875b" stroke-width="5" d="M 10 90 H 430"/>'+svg._diagonal_flow_indicator(10,90,430,90,5,'flow','')
    raw=f'<svg xmlns="http://www.w3.org/2000/svg" width="460" height="120"><style>{css}</style>{body}</svg>'
    images=[Image.open(io.BytesIO(cairosvg.svg2png(bytestring=s.encode()))).convert('RGBA') for s in [Path(__file__).with_name('fixtures').joinpath('svg-paint-before-direct.svg').read_text(),complete_svg(raw)]]
    assert images[0].crop((0,0,460,80)).tobytes() == images[1].crop((0,0,460,80)).tobytes()
    difference=ImageStat.Stat(ImageChops.difference(*images)).mean
    assert max(difference) < .5  # Only subpixel antialiasing at the pattern's stroke edges.


def test_definitions_are_per_document_and_body_is_not_rewritten():
    fragment = svg._event_symbol(RiverEvent(1,1,'weir',''),20,20)
    result = complete_svg(document(fragment))
    assert fragment in result
    assert '<defs>' not in complete_svg(document('<text>Kein Symbol</text>'))
    with pytest.raises(ValueError,match='Unknown SVG symbol'):
        complete_svg(document('<use href="#rfp-symbol-missing"/>'))


def test_previously_generated_svg_references_remain_valid():
    root = ET.parse(Path(__file__).with_name('fixtures')/'svg-paint-before-direct.svg').getroot()
    validate_references(root)


@pytest.mark.parametrize('change',['external','unknown','dimensions','children','pattern_width','phase'])
def test_direct_native_fragment_references_are_checked(change):
    from riverfahrplan.river_render_plan_rust import validate_paint_fragment
    fragment = svg._event_symbol(RiverEvent(1,1,'weir',''),20,20)
    fragment += svg._diagonal_flow_indicator(0,0,100,0,5,'flow','',3.25)
    root = ET.fromstring('<g>'+fragment+'</g>')
    use = root.find('.//use')
    pattern = root.find('.//rect[@class="flow-pattern"]')
    if change == 'external': use.set('href','https://example.org/symbol.svg')
    if change == 'unknown': use.set('href','#rfp-symbol-missing')
    if change == 'dimensions': use.set('width','99')
    if change == 'children': use.append(ET.Element('path'))
    if change == 'pattern_width': pattern.set('fill','url(#rfp-chevron-10p00)')
    if change == 'phase': pattern.set('transform','translate(0 0)')
    with pytest.raises(ValueError): validate_paint_fragment(root)
