"""Native inner side-route paths, clamped elbows, lane offsets and chevrons."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from test_graph_rust import worker
from test_side_event_svg_rust import side_model

VARIANTS = ['ordinary', 'fractional_flat', 'fractional_metro', 'tiny', 'collapsed',
            'long', 'reverse_interval', 'outside', 'no_ports', 'zero_length', 'no_length',
            'short', 'no_routes', 'missing_outlet', 'duplicate_port', 'huge_way_ids',
            'many_routes', 'reverse_ports']


def route_model(variant):
    model = side_model('bridge', variant); b = model.branches[0]
    if variant == 'reverse_interval': b.side_paths[1]['start_distance_km'] = 4.; b.side_paths[1]['end_distance_km'] = 1.
    if variant == 'outside': b.side_paths[1]['start_distance_km'] = -2.; b.side_paths[1]['end_distance_km'] = 8.
    if variant == 'no_routes': b.side_paths = []
    if variant == 'missing_outlet': b.connections[0]['role'] = 'unknown'
    if variant == 'duplicate_port': b.connections.append({'node_id': 10, 'role': 'outlet', 'km': 3.})
    if variant == 'huge_way_ids': b.way_id = 2**80; b.side_paths[1]['way_ids'] = [2**85, 2**90+1]
    if variant == 'many_routes': b.side_paths.extend([deepcopy(b.side_paths[1]) for _ in range(4)])
    if variant == 'reverse_ports': b.connections[0]['km'] = 8.; b.connections[-1]['km'] = 2.
    return model


@pytest.mark.parametrize('variant', VARIANTS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('side', ['left', 'right'])
def test_complete_inner_routes(variant, preset, scale, side, worker, tmp_path):
    model = route_model(variant); model.branches[0].side = side
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, debug=True, legend=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_full_native_svg_blocks_route_and_flow_helpers(preset, worker, monkeypatch, tmp_path):
    model = route_model('many_routes'); model.branches[0].side_events = []
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, legend=True)
    svg.render_svg(model, a, **opts)
    def forbidden(*a, **kw): raise AssertionError('Python side route geometry executed')
    for name in ['_render_side_route_geometry_python', '_side_route_geometry_python',
                 '_side_route_offset', '_vertical_flow_indicator', '_diagonal_flow_indicator']:
        monkeypatch.setattr(svg, name, forbidden)
    monkeypatch.setattr(svg.metro, 'side_port_path', forbidden)
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('same_object', [False, True])
def test_equal_ids_keep_route_objects_distinct(preset, same_object, worker, tmp_path):
    model = route_model('ordinary'); other = deepcopy(model.branches[0]); other.side = 'right'
    if same_object: other.side_paths = model.branches[0].side_paths
    else: other.side_paths[1]['end_distance_km'] = 5.
    model.branches.append(other)
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    svg.render_svg(model, a, layout_preset=preset)
    svg.render_svg(model, b, layout_preset=preset, backend='compare', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('failure', ['list', 'parent', 'missing', 'path', 'way', 'xml', 'element',
                                    'grammar', 'nan', 'clip', 'offset_list', 'offset_id',
                                    'offset_nan', 'offset_compare', 'flow_compare'])
@pytest.mark.parametrize('preset', ['compact', 'metro'])
def test_invalid_route_preserves_file(failure, preset, worker, monkeypatch, tmp_path):
    model = route_model('ordinary'); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); entries = value['side_route_geometry']; lines = entries[0][1]
            if failure == 'list': value['side_route_geometry'] = None
            if failure == 'parent': entries[0][0] = True
            if failure == 'missing': lines.pop(0)
            if failure == 'path': lines[0] = lines[0].replace('side-route-123-0', 'wrong')
            if failure == 'way': lines[0] = lines[0].replace('data-osm-way-id="800"', 'data-osm-way-id="900"')
            if failure == 'xml': lines[0] = '<path '
            if failure == 'element': lines.append('<script/>')
            if failure == 'grammar': lines[0] = lines[0].replace('M ', 'A ')
            if failure == 'nan': lines[0] = lines[0].replace('M ', 'M nan ')
            if failure == 'clip': lines[-1] = lines[-1].replace('clip-path="url(#', 'clip-path="url(https://')
            if failure == 'offset_list': entries[0][2] = None
            if failure == 'offset_id': entries[0][2][0][0] = 8
            if failure == 'offset_nan': entries[0][2][0][1] = float('nan')
            if failure == 'offset_compare': entries[0][2][0][1] += .25
            if failure == 'flow_compare': lines[-1] = lines[-1].replace('flow-indicator-branch', 'flow-indicator-main-stem')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, layout_preset=preset,
                       backend='compare' if failure.endswith('compare') else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'
