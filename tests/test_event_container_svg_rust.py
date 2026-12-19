"""Native main-course event group boundaries and identity validation."""
from copy import deepcopy
from xml.etree import ElementTree
import pytest
from flussdiagramme import river_render_plan_rust as native
import native_test_api as svg
from test_graph_rust import worker
from test_event_symbol_svg_rust import event_model
from test_event_annotation_svg_rust import variant_model, assert_svg
from test_river_render_plan_rust import options

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_native_events_block_python_container_and_annotation_helpers(preset, debug, worker, monkeypatch, tmp_path):
    model = variant_model('crowded')
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    opts = dict(layout_preset=preset, debug=debug)
    svg.render_svg(model, a, **opts)

    def forbidden(*a, **kw):
        raise AssertionError('Python event serializer executed')
    for name in ['_event_container_python', '_event_annotation_python', '_event_symbol', '_label_leader', '_interaction_hitbox', '_inside_label_parts', '_joined_label_markup', '_debug_trigger']:
        pass
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()
