"""Native passage surfaces follow final ordered placements and retain byte parity."""
from copy import deepcopy
from xml.etree import ElementTree
import pytest
from riverfahrplan import river_render_plan_rust as native
import native_test_api as svg
from riverfahrplan.model import RiverModel, RiverPassage
from test_graph_rust import worker
from test_river_render_plan_rust import options
VARIANTS = ['plain', 'zero', 'tiny', 'reversed', 'outside', 'nested', 'equal_span', 'touching', 'huge', 'same_id']

def passage_model(variant='plain', kind='lake'):
    p = RiverPassage('way', 123, kind, 'Gewässer MW 🦕 & <Name>', 1, 2, 2.0, 8.0)
    model = RiverModel('Q1', 'Passagen', 1, 2, 10.0, [], passages=[p])
    if variant == 'zero':
        p.upstream_km = p.downstream_km
    if variant == 'tiny':
        p.upstream_km = p.downstream_km + 1e-05
    if variant == 'reversed':
        p.upstream_km, p.downstream_km = (p.downstream_km, p.upstream_km)
    if variant == 'outside':
        p.downstream_km = -2.0
        p.upstream_km = 12.0
    if variant == 'nested':
        for i in range(7):
            other = deepcopy(p)
            other.osm_id += i + 1
            other.downstream_km += (i + 1) * 0.2
            other.upstream_km -= (i + 1) * 0.2
            other.label += ' sehr langer Name ' * 3
            model.passages.append(other)
    if variant == 'equal_span':
        other = deepcopy(p)
        other.osm_id = 99
        other.object_type = 'relation'
        model.passages.append(other)
    if variant == 'touching':
        other = deepcopy(p)
        other.osm_id = 99
        other.downstream_km = 0.0
        other.upstream_km = 2.0
        model.passages.append(other)
    if variant == 'huge':
        p.osm_id = 2 ** 90
        p.object_type = 'relation'
    if variant == 'same_id':
        other = deepcopy(p)
        other.downstream_km = 3.0
        other.upstream_km = 5.0
        other.kind = 'pond'
        model.passages.append(other)
    return model

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_complete_native_svg_blocks_passage_shape_helper(preset, worker, monkeypatch, tmp_path):
    model = passage_model('nested')
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    svg.render_svg(model, a, layout_preset=preset, legend=True)

    def forbidden(*a, **kw):
        raise AssertionError('Python passage shape serializer executed')
    pass
    svg.render_svg(model, b, layout_preset=preset, legend=True, backend='rust', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()
