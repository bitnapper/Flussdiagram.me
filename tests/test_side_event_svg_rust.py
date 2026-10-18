"""Native side-network event symbols use model indices and exact lane coordinates."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from riverfahrplan.model import RiverEvent
from test_graph_rust import worker
from test_branch_svg_rust import network
from test_event_symbol_svg_rust import KINDS


def side_model(kind='bridge', variant='spine'):
    model = network('multi'); b = model.branches[0]
    b.path_length_km = 6.
    b.side_paths = [dict(start_distance_km=0., end_distance_km=6., way_ids=[800]),
                    dict(start_distance_km=2., end_distance_km=2.4, way_ids=[801])]
    e = RiverEvent(321, 4., kind, 'Name MW 🦕 & <Objekt>')
    if variant != 'spine': e.side_route_index = 1
    if variant == 'fractional_flat': b.side_paths[1]['end_distance_km'] = 3.
    if variant == 'fractional_metro': b.side_paths[1]['end_distance_km'] = 2.2
    if variant == 'tiny': b.side_paths[1]['end_distance_km'] = 2.001
    if variant == 'collapsed': b.side_paths[1]['end_distance_km'] = 2.
    if variant == 'long': b.side_paths[1]['end_distance_km'] = 6.
    if variant == 'reverse': b.path_node_ids.reverse()
    if variant == 'fallback': e.side_route_index = 8
    if variant == 'no_ports': b.connections = []
    if variant == 'zero_length': b.path_length_km = 0.
    if variant == 'no_length': b.path_length_km = None
    if variant == 'short':
        for i, c in enumerate(b.connections): c['km'] = 2. + i*.005
        b.rejoin_km = 2.01
    if variant == 'way': e.object_type = 'way'; e.osm_id = 2**80
    if variant == 'relation': e.object_type = 'relation'; e.osm_id = 2**80+1
    if variant == 'none': e.object_type = None; e.node_id = None
    b.side_events = [e]
    return model


@pytest.mark.parametrize('kind', KINDS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_all_side_event_kinds(kind, preset, scale, worker, tmp_path):
    assert_svg(side_model(kind), preset, scale, worker, tmp_path)


def assert_svg(model, preset, scale, worker, tmp_path, show_fish=True, debug=True):
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, debug=debug, legend=True,
                show_fish_passes=show_fish)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('variant', ['route', 'fractional_flat', 'fractional_metro', 'tiny', 'collapsed', 'long', 'reverse', 'fallback',
                                    'no_ports', 'zero_length', 'no_length', 'short', 'way', 'relation', 'none'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_route_placement_and_identity(variant, preset, side, scale, worker, tmp_path):
    model = side_model('bridge', variant); model.branches[0].side = side
    assert_svg(model, preset, scale, worker, tmp_path)


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_full_native_svg_blocks_python_symbols(preset, worker, monkeypatch, tmp_path):
    model = side_model(); b = model.branches[0]
    b.side_events = [RiverEvent(500+i, 2.+i*.1, kind, kind, side_route_index=i%2)
                     for i, kind in enumerate(KINDS)]
    a, c = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, show_fish_passes=True, legend=True)
    svg.render_svg(model, a, **opts)
    def forbidden(*a, **kw): raise AssertionError('Python event symbol executed')
    monkeypatch.setattr(svg, '_event_symbol', forbidden)
    monkeypatch.setattr(svg, '_fish_pass_symbol', forbidden)
    monkeypatch.setattr(svg, '_side_event_symbol_python', forbidden)
    svg.render_svg(model, c, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == c.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('show_fish', [False, True])
def test_visibility(preset, show_fish, worker, tmp_path):
    model = side_model('fish_pass')
    assert_svg(model, preset, 'uniform', worker, tmp_path, show_fish)


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('same_object', [False, True])
def test_equal_ids_across_branches_and_events(preset, same_object, worker, tmp_path):
    model = side_model(); branch = model.branches[0]
    other = deepcopy(branch); other.side = 'right'
    if same_object: other.side_events[0] = branch.side_events[0]
    duplicate = deepcopy(branch.side_events[0]); duplicate.km = 7.
    duplicate.side_route_index = 1; branch.side_events.append(duplicate)
    model.branches.append(other)
    assert_svg(model, preset, 'uniform', worker, tmp_path)


@pytest.mark.parametrize('failure', ['list', 'parent', 'index', 'boolean', 'missing', 'duplicate',
                                    'empty', 'xml', 'id', 'element', 'nan', 'compare'])
@pytest.mark.parametrize('preset', ['compact', 'metro'])
def test_invalid_side_symbol_preserves_file(failure, preset, worker, monkeypatch, tmp_path):
    model = side_model(); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); symbols = value['side_event_symbols']
            if failure == 'list': value['side_event_symbols'] = None
            if failure == 'parent': symbols[0][0] = 999
            if failure == 'index': symbols[0][1] = 999
            if failure == 'boolean': symbols[0][1] = False
            if failure == 'missing': symbols.clear()
            if failure == 'duplicate': symbols.append(symbols[0])
            if failure == 'empty': symbols[0][2] = ''
            if failure == 'xml': symbols[0][2] = '<g '
            if failure == 'id': symbols[0][2] = symbols[0][2].replace('event-symbol-node-321', 'wrong')
            if failure == 'element': symbols[0][2] = symbols[0][2].replace('<title>', '<script>')
            if failure == 'nan': symbols[0][2] = symbols[0][2].replace('translate(', 'translate(nan ')
            if failure == 'compare': symbols[0][2] = symbols[0][2].replace('r="12"', 'r="13"')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, layout_preset=preset, backend='compare' if failure=='compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('parent', ['hidden_fish', 'ordinary_branch', 'no_rejoin'])
def test_parent_visibility_and_render_boundary(parent, preset, worker, tmp_path):
    model = side_model(); branch = model.branches[0]
    if parent == 'hidden_fish': branch.waterway_type = 'fish_pass'
    if parent == 'ordinary_branch': branch.kind = 'tributary'
    if parent == 'no_rejoin': branch.rejoin_km = None; branch.label = ''
    assert_svg(model, preset, 'uniform', worker, tmp_path, parent != 'hidden_fish', debug=parent != 'no_rejoin')
