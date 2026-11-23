"""Final main-course event text, wrapping, shared kilometres and pointers."""
from copy import deepcopy
import pytest
from riverfahrplan import river_render_plan_rust as native
import native_test_api as svg
from riverfahrplan.model import RiverEvent, RiverModel, MouthReceiver
from test_graph_rust import worker
from test_event_symbol_svg_rust import event_model
from test_passage_label_svg_rust import LABELS

def assert_svg(model, preset, scale, debug, worker, tmp_path):
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    opts = dict(layout_preset=preset, vertical_scale=scale, debug=debug, legend=True, show_fish_passes=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()

@pytest.mark.parametrize('label', LABELS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_event_text_escaping_and_wrapping(label, preset, debug, worker, tmp_path):
    model = event_model('bridge')
    model.events[0].label = LABELS[label]
    assert_svg(model, preset, 'proportional', debug, worker, tmp_path)

def variant_model(variant):
    model = event_model('weir')
    event = model.events[0]
    if variant == 'shared':
        model.events.append(RiverEvent(456, event.km, 'bridge', None))
    if variant == 'same_id':
        other = deepcopy(event)
        other.km = 6.0
        model.events.append(other)
    if variant == 'same_object':
        model.events.append(event)
    if variant == 'crowded':
        model.events = [RiverEvent(i + 100, 4.0 + i * 1e-06, 'bridge', 'Very long 名字 & Wasser ' * 12) for i in range(10)]
    if variant == 'empty':
        model.events.clear()
    if variant == 'source':
        event.kind = 'source'
        event.node_id = model.source_node_id
        model.source_donor = MouthReceiver('way', 789, 'Quellfluss', 'stream', None, 'Q789', 'right', connection_kind='continuation')
    if variant == 'mouth':
        event.kind = 'mouth'
        event.node_id = model.mouth_node_id
    return model

@pytest.mark.parametrize('variant', ['shared', 'same_id', 'same_object', 'crowded', 'empty', 'source', 'mouth'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_final_label_planning_and_identity(variant, preset, debug, worker, tmp_path):
    assert_svg(variant_model(variant), preset, 'uniform', debug, worker, tmp_path)

@pytest.mark.parametrize('km', [-0.0, 0.05, 0.15, 2.45, 2.55, 4.25, 4.35, -1.25])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_kilometre_rounding(km, preset, worker, tmp_path):
    model = event_model('weir')
    model.events[0].km = km
    assert_svg(model, preset, 'proportional', True, worker, tmp_path)

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_native_event_annotations_block_python_helpers(preset, debug, worker, monkeypatch, tmp_path):
    model = variant_model('crowded')
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    opts = dict(layout_preset=preset, debug=debug)
    svg.render_svg(model, a, **opts)

    def forbidden(*a, **kw):
        raise AssertionError('Python event annotation serializer executed')
    for name in ['_event_annotation_python', '_label_leader', '_interaction_hitbox', '_inside_label_parts', '_joined_label_markup', '_debug_trigger']:
        pass
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()
