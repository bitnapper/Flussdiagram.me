"""Native main-course event pictograms and their identity/markup boundary."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from riverfahrplan.model import RiverEvent, RiverModel
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_river_render_plan_rust import options


KINDS = [*svg.EVENT_TITLES, 'custom_point']


def event_model(kind, identity='node'):
    event = RiverEvent(123, 4., kind, 'Name MW 🦕 & <Objekt>')
    if identity == 'way': event.object_type = 'way'; event.osm_id = 2**80
    if identity == 'relation': event.object_type = 'relation'; event.osm_id = 2**80+1
    if identity == 'none': event.object_type = None; event.node_id = None
    return RiverModel('Q1', 'Test', 1, 2, 10., [], events=[event])


@pytest.mark.parametrize('kind', KINDS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_all_event_kinds_full_svg(kind, preset, scale, worker, tmp_path):
    model = event_model(kind); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, debug=True, legend=True,
                show_fish_passes=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('identity', ['node', 'way', 'relation', 'none'])
@pytest.mark.parametrize('kind', ['weir', 'fish_pass', 'custom_point'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_symbol_identity_and_large_ids(identity, kind, preset, worker, tmp_path):
    model = event_model(kind, identity); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, show_fish_passes=True, embedded=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('same_object', [False, True])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_repeated_event_ids_and_objects(same_object, preset, worker, tmp_path):
    model = event_model('bridge'); other = model.events[0] if same_object else deepcopy(model.events[0])
    if not same_object: other.km = 8.
    model.events.append(other); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    svg.render_svg(model, a, layout_preset=preset)
    svg.render_svg(model, b, layout_preset=preset, backend='compare', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('case', reference.CASES)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_corpus_full_svg(case, preset, worker, tmp_path):
    model = fixture_model(case); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, debug=True, legend=True, show_fish_passes=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_full_native_svg_blocks_python_symbols(preset, worker, monkeypatch, tmp_path):
    model = RiverModel('Q1', 'Symbole', 1, 2, 30., [], events=[RiverEvent(i+100, i+1., kind, kind) for i, kind in enumerate(KINDS)])
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, show_fish_passes=True)
    svg.render_svg(model, a, **opts)
    def forbidden(*a, **kw): raise AssertionError('Python event symbol executed')
    monkeypatch.setattr(svg, '_event_symbol', forbidden)
    monkeypatch.setattr(svg, '_fish_pass_symbol', forbidden)
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('failure', ['list', 'index', 'empty', 'xml', 'identity', 'element', 'nan', 'transform', 'path', 'radius', 'compare'])
def test_invalid_symbol_preserves_file(failure, worker, monkeypatch, tmp_path):
    model = event_model('weir'); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); symbols = value['event_symbols']
            if failure == 'list': value['event_symbols'] = None
            if failure == 'index': symbols[0][0] = 999
            if failure == 'empty': symbols[0][1] = ''
            if failure == 'xml': symbols[0][1] = '<g '
            if failure == 'identity': symbols[0][1] = symbols[0][1].replace('event-symbol-node-123', 'wrong')
            if failure == 'element': symbols[0][1] = symbols[0][1].replace('<title>', '<script>')
            if failure == 'nan': symbols[0][1] = symbols[0][1].replace('translate(', 'translate(nan ')
            if failure == 'transform': symbols[0][1] = symbols[0][1].replace('translate(', 'scale(')
            if failure == 'path': symbols[0][1] = symbols[0][1].replace('M -9 -5', 'M -9')
            if failure == 'radius': symbols[0][1] = symbols[0][1].replace('r="12"', 'r="-12"')
            if failure == 'compare': symbols[0][1] = symbols[0][1].replace('r="12"', 'r="13"')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, backend='compare' if failure == 'compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'
