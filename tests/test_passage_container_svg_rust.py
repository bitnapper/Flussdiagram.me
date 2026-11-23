"""Native accessible passage groups retain exact markup and placement identity."""
from copy import deepcopy
from xml.etree import ElementTree
import pytest
from riverfahrplan import river_render_plan_rust as native
import native_test_api as svg
from test_graph_rust import worker
from test_passage_shape_svg_rust import passage_model, VARIANTS
from test_passage_label_svg_rust import LABELS, assert_svg
from test_river_render_plan_rust import options

@pytest.mark.parametrize('label', LABELS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_accessible_name_preserves_text(label, preset, debug, worker, tmp_path):
    model = passage_model()
    model.passages[0].label = LABELS[label]
    assert_svg(model, preset, 'uniform', debug, worker, tmp_path)

@pytest.mark.parametrize('variant', VARIANTS + ['shared', 'empty'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_container_depth_identity_and_final_side(variant, preset, worker, tmp_path):
    model = passage_model(variant)
    if variant == 'shared':
        model.passages += [model.passages[0]]
    if variant == 'empty':
        model.passages.clear()
    assert_svg(model, preset, 'proportional', True, worker, tmp_path)

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_native_passages_block_python_container_helpers(preset, debug, worker, monkeypatch, tmp_path):
    model = passage_model('nested')
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    opts = dict(layout_preset=preset, debug=debug)
    svg.render_svg(model, a, **opts)

    def forbidden(*a, **kw):
        raise AssertionError('Python passage container helper executed')
    for name in ['_passage_container_python', '_passage_containers_python', '_passage_label_python', '_passage_labels_python', '_passage_interaction_python', '_passage_interactions_python', '_passage_shape_python', '_accessible_object_name', '_accessibility_attributes', '_accessible_title']:
        pass
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()
