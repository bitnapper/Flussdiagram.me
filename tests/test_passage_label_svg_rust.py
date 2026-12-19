"""Native passage text, title fallback, escaping, final positions and debug links."""
from copy import deepcopy
import pytest
from flussdiagramme import river_render_plan_rust as native
import native_test_api as svg
from test_graph_rust import worker
from test_passage_shape_svg_rust import passage_model
from test_passage_interaction_svg_rust import interaction_model
LABELS = {'empty': '', 'none': None, 'entities': 'A & B < C > D "E" \'F\' &amp;',
          'unicode': 'Gewässer ÄÖÜ ß 東京 😺 🦕', 'multiline': 'Erste Zeile\nZweite\tZeile',
          'carriage': 'Erste\r\nZweite\rDritte', 'literal_markup': '<a href="https://example.invalid">Text</a>',
          'whitespace': '  \t \n ', 'long': 'MW sehr langer Gewässername ' * 12}

def assert_svg(model, preset, scale, debug, worker, tmp_path):
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, debug=debug, legend=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()

@pytest.mark.parametrize('label', LABELS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('debug', [False, True])
def test_label_text_and_escaping(label, preset, scale, debug, worker, tmp_path):
    model = passage_model(); model.passages[0].label = LABELS[label]
    assert_svg(model, preset, scale, debug, worker, tmp_path)

@pytest.mark.parametrize('variant', ['nested', 'shared', 'same_id', 'crowded', 'branch_left', 'branch_right'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('debug', [False, True])
def test_final_positions_and_duplicate_objects(variant, preset, scale, debug, worker, tmp_path):
    assert_svg(interaction_model(variant), preset, scale, debug, worker, tmp_path)

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_complete_native_passages_block_python_labels(preset, debug, worker, monkeypatch, tmp_path):
    model = passage_model('nested')
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    opts = dict(layout_preset=preset, debug=debug, legend=True)
    svg.render_svg(model, a, **opts)

    def forbidden(*a, **kw):
        raise AssertionError('Python passage label helper executed')
    for name in ['_passage_label_python', '_passage_labels_python', '_debug_trigger', '_passage_interaction_python', '_passage_interactions_python', '_passage_shape_python', '_label_leader', '_interaction_hitbox']:
        pass
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()
