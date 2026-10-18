"""Native passage text, title fallback, escaping, final positions and debug links."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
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


@pytest.mark.parametrize('kind', [*svg.PASSAGE_TITLES, 'custom_passage'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_native_title_fallback(kind, preset, debug, worker, tmp_path):
    model = passage_model(kind=kind); model.passages[0].label = None
    assert_svg(model, preset, 'uniform', debug, worker, tmp_path)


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
    model = passage_model('nested'); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, debug=debug, legend=True)
    svg.render_svg(model, a, **opts)
    def forbidden(*a, **kw): raise AssertionError('Python passage label helper executed')
    for name in ['_passage_label_python', '_passage_labels_python', '_debug_trigger',
                 '_passage_interaction_python', '_passage_interactions_python', '_passage_shape_python',
                 '_label_leader', '_interaction_hitbox']:
        monkeypatch.setattr(svg, name, forbidden)
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('failure', ['list', 'index', 'boolean', 'missing', 'duplicate', 'xml', 'element',
                                    'class', 'identity', 'anchor', 'coordinate', 'text', 'link', 'glyph',
                                    'extra_attribute', 'debug_presence', 'compare'])
@pytest.mark.parametrize('preset', ['compact', 'metro'])
def test_invalid_label_preserves_file(failure, preset, worker, monkeypatch, tmp_path):
    model = passage_model(); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); labels = value['passage_labels']
            if failure == 'list': value['passage_labels'] = None
            if failure == 'index': labels[0][0] = 999
            if failure == 'boolean': labels[0][0] = False
            if failure == 'missing': labels.clear()
            if failure == 'duplicate': labels.append(labels[0])
            if failure == 'xml': labels[0][1] = '<text '
            if failure == 'element': labels[0][1] = labels[0][1].replace('<text ', '<script ', 1)
            if failure == 'class': labels[0][1] = labels[0][1].replace('passage-label passage-label-lake', 'wrong')
            if failure == 'identity': labels[0][1] = labels[0][1].replace('id="passage-label-way-123"', 'id="wrong"')
            if failure == 'anchor': labels[0][1] = labels[0][1].replace('text-anchor="start"', 'text-anchor="middle"')
            if failure == 'coordinate': labels[0][1] = labels[0][1].replace(' x="', ' x="nan')
            if failure == 'text': labels[0][1] = labels[0][1].replace('Gewässer', 'Wrong')
            if failure == 'link': labels[0][1] = labels[0][1].replace('href="#debug-card-passage-', 'href="https://external.invalid/')
            if failure == 'glyph': labels[0][1] = labels[0][1].replace('ⓘ', 'X')
            if failure == 'extra_attribute': labels[0][1] = labels[0][1].replace('<text ', '<text onclick="bad" ', 1)
            if failure == 'debug_presence': labels[0][1] = labels[0][1].replace(' <a class="debug-trigger"', '<a class="debug-trigger"')
            if failure == 'compare': labels[0][1] = labels[0][1].replace(' x="', ' x="-', 1)
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, layout_preset=preset, debug=True,
                       backend='compare' if failure=='compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'
