"""Native accessible passage groups retain exact markup and placement identity."""
from copy import deepcopy
from xml.etree import ElementTree
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from test_graph_rust import worker
from test_passage_shape_svg_rust import passage_model, VARIANTS
from test_passage_label_svg_rust import LABELS, assert_svg
from test_river_render_plan_rust import options


@pytest.mark.parametrize('label', LABELS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_accessible_name_preserves_text(label, preset, debug, worker, tmp_path):
    model = passage_model(); model.passages[0].label = LABELS[label]
    assert_svg(model, preset, 'uniform', debug, worker, tmp_path)


@pytest.mark.parametrize('kind', [*svg.PASSAGE_TITLES, 'custom_passage'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_accessible_type_fallback(kind, preset, worker, tmp_path):
    model = passage_model(kind=kind); model.passages[0].label = None
    assert_svg(model, preset, 'proportional', False, worker, tmp_path)
    plan = svg._build_render_plan(model, svg.SVG_LAYOUT_PRESETS[preset], backend='rust', rust_command=worker, **options())
    opening, title, closing = plan.passage_containers[0]
    group = ElementTree.fromstring(opening + title + closing)
    assert group.get('aria-label') == svg.PASSAGE_TITLES.get(kind, kind)
    assert group[0].text == group.get('aria-label')
    assert group.get('role') == 'group' and group.get('tabindex') == '0'


@pytest.mark.parametrize('variant', VARIANTS + ['shared', 'empty'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_container_depth_identity_and_final_side(variant, preset, worker, tmp_path):
    model = passage_model(variant)
    if variant == 'shared': model.passages += [model.passages[0]]
    if variant == 'empty': model.passages.clear()
    assert_svg(model, preset, 'proportional', True, worker, tmp_path)


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('debug', [False, True])
def test_native_passages_block_python_container_helpers(preset, debug, worker, monkeypatch, tmp_path):
    model = passage_model('nested'); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, debug=debug)
    svg.render_svg(model, a, **opts)
    def forbidden(*a, **kw): raise AssertionError('Python passage container helper executed')
    for name in ['_passage_container_python', '_passage_containers_python', '_passage_label_python',
                 '_passage_labels_python', '_passage_interaction_python', '_passage_interactions_python',
                 '_passage_shape_python', '_accessible_object_name', '_accessibility_attributes', '_accessible_title']:
        monkeypatch.setattr(svg, name, forbidden)
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('failure', ['list', 'index', 'boolean', 'missing', 'duplicate', 'parts', 'part_type',
                                    'xml', 'declaration', 'identity', 'class', 'side', 'role', 'focus',
                                    'aria', 'title', 'nested', 'attribute', 'closing', 'split', 'compare'])
@pytest.mark.parametrize('preset', ['compact', 'metro'])
def test_invalid_container_preserves_existing_file(failure, preset, worker, monkeypatch, tmp_path):
    model = passage_model(); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); entries = value['passage_containers']; parts = entries[0][1]
            if failure == 'list': value['passage_containers'] = None
            if failure == 'index': entries[0][0] = 999
            if failure == 'boolean': entries[0][0] = False
            if failure == 'missing': entries.clear()
            if failure == 'duplicate': entries.append(deepcopy(entries[0]))
            if failure == 'parts': parts.pop()
            if failure == 'part_type': parts[0] = False
            if failure == 'xml': parts[0] = '<g '
            if failure == 'declaration': parts[1] = '<!--injected-->' + parts[1]
            if failure == 'identity': parts[0] = parts[0].replace('id="passage-way-123"', 'id="wrong"')
            if failure == 'class': parts[0] = parts[0].replace('passage-depth-0', 'passage-depth-99')
            if failure == 'side': parts[0] = parts[0].replace('render-side-right', 'render-side-left')
            if failure == 'role': parts[0] = parts[0].replace('role="group"', 'role="link"')
            if failure == 'focus': parts[0] = parts[0].replace('tabindex="0"', 'tabindex="-1"')
            if failure == 'aria': parts[0] = parts[0].replace('aria-label="', 'aria-label="wrong')
            if failure == 'title': parts[1] = '<title>wrong</title>'
            if failure == 'nested': parts[1] = parts[1].replace('</title>', '<a/></title>')
            if failure == 'attribute': parts[0] = parts[0].replace('<g ', '<g onclick="bad" ', 1)
            if failure == 'closing': parts[2] = '</g><g/>'
            if failure == 'split': parts[0] += parts[1]; parts[1] = ''
            if failure == 'compare': parts[0] = parts[0].replace(' role=', '  role=')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, layout_preset=preset, debug=True,
                       backend='compare' if failure == 'compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'
