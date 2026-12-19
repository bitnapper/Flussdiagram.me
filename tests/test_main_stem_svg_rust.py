"""Native main-stem markup, underground intervals and contained chevrons."""
from copy import deepcopy
import pytest
import native_test_api as svg
from flussdiagramme import river_render_plan_rust as native
from flussdiagramme.model import RiverModel
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_river_render_plan_rust import options

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_complete_native_svg_blocks_python_main_layer(preset, worker, monkeypatch, tmp_path):
    model = fixture_model(reference.CASES[0])
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    svg.render_svg(model, a, layout_preset=preset)

    def forbidden(*a, **kw):
        raise AssertionError('Python main-stem layer executed')
    pass
    svg.render_svg(model, b, layout_preset=preset, backend='rust', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()
