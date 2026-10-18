"""Native compact/wide branch paths, tunnels and directional chevrons."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from riverfahrplan.model import RiverModel, RiverBranch
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_river_render_plan_rust import options


@pytest.mark.parametrize('case', reference.CASES)
@pytest.mark.parametrize('preset', ['compact', 'wide'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [False, True])
def test_complete_corpus_svg(case, preset, scale, embedded, worker, tmp_path):
    model = fixture_model(case)
    opts = dict(layout_preset=preset, vertical_scale=scale, embedded=embedded,
                debug=True, legend=True, show_fish_passes=True, show_unnamed_tributaries=True,
                waterway_link_mode='host')
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


def network(variant):
    connections = [{'node_id': 10, 'km': 2., 'role': 'outlet'},
                   {'node_id': 20, 'km': 8., 'role': 'inlet'}]
    branch = RiverBranch(123, 'side_stream', 'Nebenarm', 10, 2., side='left',
                         rejoin_node_id=20, rejoin_km=8., connections=connections,
                         path_node_ids=[10, 20], underground_sections=[[3., 7.]])
    if variant == 'reverse': branch.path_node_ids.reverse()
    if variant == 'short': connections[1]['km'] = 2.01; branch.rejoin_km = 2.01
    if variant == 'single': connections[1]['km'] = 2.; branch.rejoin_km = 2.
    if variant == 'whole_tunnel': branch.underground = True
    if variant == 'multi': connections.insert(1, {'node_id': 30, 'km': 5., 'role': 'outlet'})
    if variant == 'unknown': connections[1].pop('role'); branch.path_node_ids = []
    if variant == 'duplicate_node': connections.append({'node_id': 10, 'km': 4., 'role': 'outlet'})
    if variant == 'no_ports': branch.connections = []
    if variant == 'outside': branch.underground_sections = [[-2., 12.], [8., 1.]]
    if variant in ['tributary', 'distributary', 'contact', 'transfer', 'fish']:
        branch.kind = 'waterway_contact' if variant == 'contact' else 'tributary' if variant == 'fish' else variant
        branch.underground = True
        if variant == 'fish': branch.waterway_type = 'fish_pass'
    if variant == 'huge_id': branch.way_id = 2**80
    if variant == 'right': branch.side = 'right'
    return RiverModel('Q1', 'Test', 1, 2, 10., [], branches=[branch])


VARIANTS = ['reverse', 'short', 'single', 'whole_tunnel', 'multi', 'unknown',
            'duplicate_node', 'no_ports', 'outside', 'tributary', 'distributary',
            'contact', 'transfer', 'fish', 'huge_id', 'right']


@pytest.mark.parametrize('variant', VARIANTS)
@pytest.mark.parametrize('preset', ['compact', 'wide'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_network_geometry_and_full_svg(variant, preset, scale, worker, tmp_path):
    model = network(variant)
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, show_fish_passes=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide'])
def test_native_fragment_blocks_python_helpers(preset, worker, monkeypatch):
    model = network('multi')
    opts = options(); layout = svg.SVG_LAYOUT_PRESETS[preset]
    expected = svg._build_render_plan_python(model, layout, **opts)
    lines = svg._render_branch_geometry_python(model.branches[0], expected)
    def forbidden(*a, **kw): raise AssertionError('Python branch serializer executed')
    for name in ['_render_branch_geometry_python', '_horizontal_flow_indicator', '_vertical_flow_indicator', '_diagonal_flow_indicator']:
        monkeypatch.setattr(svg, name, forbidden)
    actual = svg._build_render_plan(model, layout, backend='rust', rust_command=worker, **opts)
    assert svg._render_branch_geometry(model.branches[0], actual) == lines


@pytest.mark.parametrize('preset', ['compact', 'wide'])
def test_native_full_svg_blocks_reference(preset, worker, monkeypatch, tmp_path):
    model = network('multi'); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    svg.render_svg(model, a, layout_preset=preset)
    def forbidden(*a, **kw): raise AssertionError('Python branch serializer executed')
    monkeypatch.setattr(svg, '_render_branch_geometry_python', forbidden)
    svg.render_svg(model, b, layout_preset=preset, backend='rust', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('failure', ['list', 'identity', 'xml', 'path', 'element', 'nan', 'grammar', 'clip', 'compare'])
def test_invalid_fragment_preserves_file(failure, worker, monkeypatch, tmp_path):
    model = network('multi'); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope))
            lines = value['branch_geometry'][0][1]
            if failure == 'list': value['branch_geometry'] = True
            if failure == 'identity': value['branch_geometry'][0][0] = '456'
            if failure == 'xml': lines[0] = '<path '
            if failure == 'path': lines[0] = lines[0].replace('underground-branch-way-123-0', 'wrong')
            if failure == 'element': lines.insert(0, '<script/>')
            if failure == 'nan': lines[0] = lines[0].replace('M ', 'M nan ')
            if failure == 'grammar': lines[0] = lines[0].replace('M ', 'M 0 ')
            if failure == 'clip': lines[-1] = lines[-1].replace('clip-path="url(#', 'clip-path="url(https://')
            if failure == 'compare': lines[0] = lines[0].replace('L ', 'M ')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, backend='compare' if failure == 'compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'


@pytest.mark.parametrize('preset', ['compact', 'wide'])
def test_equal_way_ids_keep_distinct_branch_objects(preset, worker, tmp_path):
    model = network('multi')
    other = deepcopy(model.branches[0]); other.side = 'right'; other.junction_km = 1.
    other.connections[0]['km'] = 1.
    model.branches.append(other)
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    svg.render_svg(model, a, layout_preset=preset)
    svg.render_svg(model, b, layout_preset=preset, backend='compare', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()
