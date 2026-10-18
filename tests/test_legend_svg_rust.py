"""Complete native legend rows, symbols, ordering and byte parity."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from riverfahrplan.model import RiverModel, RiverEvent, RiverBranch, RiverPassage
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_terminal_svg_rust import model_for
from test_river_render_plan_rust import options


VARIANTS = ['empty', 'tributary', 'distributary', 'waterway_contact', 'side_stream', 'fish_pass',
            'receiver_left', 'receiver_unknown', 'lake', 'waterbody', 'donor_left', 'formation_many',
            'all_events', 'all_passages', 'mixed']


def legend_model(variant):
    if variant in ['receiver_left', 'receiver_unknown', 'lake', 'waterbody', 'donor_left', 'formation_many']:
        return model_for(variant)
    model = RiverModel('Q1', 'Legende', 1, 2, 30., [])
    if variant in ['all_events', 'mixed']:
        model.events = [RiverEvent(i+100, i+1., kind, kind) for i, kind in enumerate([*svg.EVENT_TITLES, 'custom_point'])]
    if variant in ['all_passages', 'mixed']:
        model.passages = [RiverPassage('way', i+500, kind, kind, 100+i, 101+i, i+1., i+2.)
                          for i, kind in enumerate([*svg.PASSAGE_TITLES, 'unknown_passage'])]
    if variant in ['tributary', 'distributary', 'waterway_contact', 'side_stream', 'fish_pass', 'mixed']:
        kinds = ['tributary', 'distributary', 'waterway_contact', 'side_stream', 'fish_pass'] if variant == 'mixed' else [variant]
        for i, kind in enumerate(kinds):
            model.branches.append(RiverBranch(i+800, 'tributary' if kind == 'fish_pass' else kind, kind, i+900, i+3.,
                                             side='left', rejoin_km=i+4. if kind=='side_stream' else None,
                                             waterway_type='fish_pass' if kind=='fish_pass' else 'river'))
    if variant == 'mixed':
        model.mouth_receiver = model_for('receiver_left').mouth_receiver
        model.source_waterbody = model_for('waterbody').source_waterbody
        model.source_donor = model_for('source_continuation').source_donor
    return model


@pytest.mark.parametrize('variant', VARIANTS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [False, True])
def test_full_legend_svg(variant, preset, scale, embedded, worker, tmp_path):
    model = legend_model(variant); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, embedded=embedded,
                debug=True, legend=True, show_fish_passes=True, show_unnamed_tributaries=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('case', reference.CASES)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [False, True])
def test_corpus_legend_svg(case, preset, scale, embedded, worker, tmp_path):
    model = fixture_model(case); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, embedded=embedded, debug=True, legend=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_native_complete_legend_blocks_python_helpers(preset, worker, monkeypatch):
    model = legend_model('mixed'); opts = options(); opts['legend'] = True; opts['show_fish_passes'] = True
    layout = svg.SVG_LAYOUT_PRESETS[preset]
    expected = svg._build_render_plan_python(model, layout, **opts)
    lines = svg._render_legend_layer_python(model, expected)
    def forbidden(*a, **kw): raise AssertionError('Python legend geometry executed')
    for name in ['_render_legend_layer_python', '_legend_symbol', '_event_symbol', '_fish_pass_symbol',
                 '_horizontal_flow_indicator', '_vertical_flow_indicator', '_diagonal_flow_indicator']:
        monkeypatch.setattr(svg, name, forbidden)
    actual = svg._build_render_plan(model, layout, backend='rust', rust_command=worker, **opts)
    assert svg._render_legend_layer(model, actual) == lines


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_complete_native_svg_blocks_legend_serializer(preset, worker, monkeypatch, tmp_path):
    model = legend_model('all_events'); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, legend=True, show_fish_passes=True)
    svg.render_svg(model, a, **opts)
    def forbidden(*a, **kw): raise AssertionError('Python legend serializer executed')
    for name in ['_render_legend_layer_python', '_legend_symbol', '_event_symbol', '_fish_pass_symbol',
                 '_horizontal_flow_indicator', '_vertical_flow_indicator', '_diagonal_flow_indicator']:
        monkeypatch.setattr(svg, name, forbidden)
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_disabled_legend_is_absent(preset, worker):
    model = legend_model('mixed'); opts = options(); opts['legend'] = False
    actual = svg._build_render_plan(model, svg.SVG_LAYOUT_PRESETS[preset], backend='compare', rust_command=worker, **opts)
    assert actual.legend_layer == ()


@pytest.mark.parametrize('failure', ['schema', 'empty', 'xml', 'identity', 'rows', 'element', 'nan', 'path', 'clip', 'compare', 'disabled'])
def test_invalid_legend_preserves_file(failure, worker, monkeypatch, tmp_path):
    model = legend_model('mixed'); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); lines = value['legend_layer']
            if failure == 'schema': value['legend_layer'] = True
            if failure == 'empty': value['legend_layer'] = []
            if failure == 'xml': lines[0] = '<g '
            if failure == 'identity': lines[0] = lines[0].replace('id="legend"', 'id="wrong"')
            if failure == 'rows': lines.pop(-2)
            if failure == 'element': lines.insert(1, '<script/>')
            if failure == 'nan': lines[1] = lines[1].replace('y1="', 'y1="nan')
            if failure == 'path': lines[2] = lines[2].replace('translate(', 'scale(')
            if failure == 'clip': lines[2] = lines[2].replace('clip-path="url(#', 'clip-path="url(https://')
            if failure == 'compare': lines[3] = lines[3].replace('Hauptlauf', 'Anderer Lauf')
            if failure == 'disabled': value['legend_layer'] = ['<g id="legend"/>']
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, legend=failure != 'disabled', show_fish_passes=True,
                       backend='compare' if failure == 'compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'
