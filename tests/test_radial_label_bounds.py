"""Regression: all labels fit the SVG and remain outside other labels/pipes."""
import math
from xml.etree import ElementTree as ET

import pytest

from riverfahrplan.waterbody_radial import render_radial
from test_graph_rust import worker


def crowded_data(count, name):
    return {'name': name, 'river_id': 'W1', 'center': [0, 0],
            'ports': [{'name': f'{name} {i}', 'river_id': f'R{i + 1}',
                       'direction': ['outflow', 'inflow', 'unknown'][i % 3],
                       'lon': math.sin(i), 'lat': math.cos(i)} for i in range(count)]}


def assert_label_bounds(svg):
    root = ET.fromstring(svg)
    ns = '{http://www.w3.org/2000/svg}'
    left, top, width, height = map(float, root.get('viewBox').split())
    circle = root.find(ns + 'circle')
    cx, cy, radius = (float(circle.get(k)) for k in ('cx', 'cy', 'r'))
    boxes = []
    for link in root.findall(ns + 'a'):
        texts = link.findall(ns + 'text')
        anchor = texts[0].get('text-anchor')
        x = float(texts[0].get('x'))
        span = max(len(t.text or '') * (19 if t.get('class') == 'name' else 14) for t in texts)
        x0 = x - (span if anchor == 'end' else span / 2 if anchor == 'middle' else 0)
        y0 = float(texts[0].get('y')) - 19
        x1, y1 = x0 + span, float(texts[-1].get('y')) + 5
        assert left <= x0 < x1 <= left + width
        assert top <= y0 < y1 <= top + height
        dx = max(x0 - cx, cx - x1, 0)
        dy = max(y0 - cy, cy - y1, 0)
        assert math.hypot(dx, dy) >= radius + 72
        assert all(t.get('class') == 'name' for t in texts)
        assert link.find(ns + 'title').text
        guide = link.find(ns + 'path[@class="label-guide"]')
        if guide is not None:
            commands = guide.get('d').split()
            assert len(commands) == 6 and commands[0] == 'M' and commands[3] == 'L'
            pipe = link.find(ns + 'path').get('d').split()
            assert commands[1:3] == pipe[-2:]
        boxes.append((x0, y0, x1, y1))
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
    headings = root.findall(ns + 'text[@class="heading"]')
    if headings and boxes:
        assert max(float(t.get('y')) + 8 for t in headings) < min(b[1] for b in boxes)
    for t in headings:
        assert float(t.get('x')) + len(t.text or '') * 32 <= width


@pytest.mark.parametrize('count', [1, 2, 7, 24, 80])
@pytest.mark.parametrize('name', ['Verbundenes Gewässer mit sehr langem Namen ' * 3,
                                'W' * 120, '漢字日本語水源' * 12, 'Mündung 🦕 🐈 ' * 10])
@pytest.mark.parametrize('embedded', [True, False])
def test_complete_label_blocks_fit_and_do_not_overlap(count, name, embedded):
    assert_label_bounds(render_radial(crowded_data(count, name),
                                     allow_unresolved=True, embedded=embedded))


@pytest.mark.parametrize('embedded', [True, False])
def test_native_crowded_labels_match_reference_and_fit(worker, embedded):
    data = crowded_data(24, 'Verbundenes Gewässer mit sehr langem Namen ' * 3)
    svg = render_radial(data, allow_unresolved=True, embedded=embedded,
                        backend='compare', rust_command=worker)
    assert_label_bounds(svg)



def test_short_labels_fit_next_to_their_ports_without_guides():
    data = crowded_data(4, 'Bach')
    svg = render_radial(data, allow_unresolved=True)
    root = ET.fromstring(svg)
    ns = '{http://www.w3.org/2000/svg}'
    links = root.findall(ns + 'a')
    assert all(link.find(ns + 'path[@class="label-guide"]') is None for link in links)
    assert all(link.findtext(ns + 'text').startswith('Bach ') for link in links)
    assert any('Zufluss' in link.findtext(ns + 'title') for link in links)
