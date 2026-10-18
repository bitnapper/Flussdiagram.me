"""Native source and mouth geometric SVG fragments."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from riverfahrplan.model import RiverModel, RiverBranch, MouthReceiver, SourceBranch, RiverPassage
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_river_render_plan_rust import options


VARIANTS = ['none', 'receiver_left', 'receiver_right', 'receiver_unknown', 'continuation',
            'lake', 'suppressed', 'co_inflow', 'waterbody', 'donor_left', 'donor_right',
            'donor_unknown', 'source_continuation', 'formation_two', 'formation_many']


def model_for(variant):
    model = RiverModel('Q1', 'Test', 1, 2, 10., [])
    if variant.startswith('receiver_') or variant in ['continuation', 'lake', 'suppressed', 'co_inflow']:
        model.mouth_receiver = MouthReceiver('way', 900, 'Vorfluter MW 🦕 & <See>', 'river',
                                            bank={'receiver_left':'left', 'receiver_right':'right'}.get(variant))
    if variant == 'continuation': model.mouth_receiver.connection_kind = 'continuation'
    if variant in ['lake', 'suppressed']: model.mouth_receiver.kind = 'lake'
    if variant == 'suppressed':
        model.passages = [RiverPassage('way', 900, 'lake', 'See', 2, 3, 0., 1.)]
    if variant == 'co_inflow':
        model.branches = [RiverBranch(900, 'transfer', 'Abfluss', 2, 0., path_node_ids=[2, 20], transfer_role='source'),
                          RiverBranch(901, 'transfer', 'Zufluss', 2, 0., path_node_ids=[30, 2], transfer_role='destination')]
    if variant == 'waterbody': model.source_waterbody = MouthReceiver('way', 902, 'Quellsee & <Wasser>', 'lake')
    if variant.startswith('donor_') or variant == 'source_continuation':
        model.source_donor = MouthReceiver('way', 903, 'Quellfluss MW 🐈 & <Fluss>', 'river',
                                          flow_direction={'donor_left':'left','donor_right':'right'}.get(variant))
    if variant == 'source_continuation': model.source_donor.connection_kind = 'continuation'
    if variant.startswith('formation_'):
        count = 2 if variant == 'formation_two' else 4
        model.source_branches = [SourceBranch('Sehr langer MW 🦕 Quellname & <Quelle> ' + str(i), 2**80+i) for i in range(count)]
    return model


@pytest.mark.parametrize('variant', VARIANTS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [False, True])
def test_full_terminal_svg_bytes(variant, preset, scale, embedded, worker, tmp_path):
    model = model_for(variant); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, embedded=embedded,
                debug=True, legend=True, waterway_link_mode='host')
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('case', reference.CASES)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_corpus_bytes(case, preset, worker, tmp_path):
    model = fixture_model(case); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    svg.render_svg(model, a, layout_preset=preset, debug=True, legend=True)
    svg.render_svg(model, b, layout_preset=preset, debug=True, legend=True, backend='compare', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_native_fragments_block_python_geometry(preset, worker, monkeypatch, tmp_path):
    model = model_for('formation_many')
    model.mouth_receiver = model_for('receiver_left').mouth_receiver
    model.source_donor = model_for('source_continuation').source_donor
    model.source_waterbody = model_for('waterbody').source_waterbody
    layout = svg.SVG_LAYOUT_PRESETS[preset]; opts = options()
    expected = svg._build_render_plan_python(model, layout, **opts)
    fragments = svg._terminal_geometry_python(model, expected)
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    svg.render_svg(model, a, layout_preset=preset)
    def forbidden(*a, **kw): raise AssertionError('Python terminal geometry executed')
    # Native fragments are constructed without any Python terminal/flow math.
    with monkeypatch.context() as isolated:
        for name in ['_terminal_geometry_python', '_terminal_waterbody_arc', '_diagonal_flow_indicator', '_horizontal_flow_indicator']:
            isolated.setattr(svg, name, forbidden)
        actual = svg._build_render_plan(model, layout, backend='rust', rust_command=worker, **opts)
        assert actual.terminal_geometry == fragments
    for name in ['_terminal_waterbody_arc', '_terminal_geometry_python', '_diagonal_flow_indicator', '_horizontal_flow_indicator']:
        monkeypatch.setattr(svg, name, forbidden)
    svg.render_svg(model, b, layout_preset=preset, backend='rust', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('failure', ['schema', 'missing', 'empty', 'xml', 'identity', 'element', 'nan', 'arc', 'clip', 'compare'])
def test_invalid_terminal_preserves_file(failure, worker, monkeypatch, tmp_path):
    model = model_for('lake'); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); fragments = value['terminal_geometry']
            key = 'mouth-receiver-shape'
            if failure == 'schema': value['terminal_geometry'] = []
            if failure == 'missing': fragments.pop(key)
            if failure == 'empty': fragments[key] = ''
            if failure == 'xml': fragments[key] = '<path '
            if failure == 'identity': fragments[key] = fragments[key].replace('id="mouth-receiver-shape"', 'id="wrong"')
            if failure == 'element': fragments[key] = '<script id="mouth-receiver-shape"/>'
            if failure == 'nan': fragments[key] = fragments[key].replace('M ', 'M nan ')
            if failure == 'arc': fragments[key] = fragments[key].replace(' A ', ' A 1 ')
            if failure == 'clip': fragments[key] = fragments[key].replace(' d=', ' clip-path="url(https://example.org)" d=')
            if failure == 'compare': fragments[key] = fragments[key].replace(' 16 0 0 ', ' 17 0 0 ')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, backend='compare' if failure == 'compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'
