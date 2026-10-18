"""Native paths/arrows of children attached to side spines and inner routes."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from riverfahrplan.model import RiverBranch
from test_graph_rust import worker
from test_side_route_svg_rust import route_model

VARIANTS = ['spine', 'route', 'fallback', 'fractional_flat', 'fractional_metro', 'short',
            'tiny', 'reverse_interval', 'no_ports', 'no_length', 'many', 'huge_id', 'tunnel']


def child_model(variant='spine', kind='tributary'):
    model = route_model(variant); parent = model.branches[0]
    child = RiverBranch(901, kind, 'Zufluss MW 🦕 & <Name>', 902, 4.,
                        side_route_index=None if variant == 'spine' else 1,
                        side_distance_km=2.)
    if variant == 'fallback': child.side_route_index = 9
    if variant == 'huge_id': child.way_id = 2**85; child.relation_id = 2**90
    if variant == 'tunnel': child.underground = True
    parent.side_tributaries = [child]
    if variant == 'many':
        for i in range(5):
            other = deepcopy(child); other.way_id += i+1; other.junction_km += i*.01
            other.label += ' sehr langer Name ' * 3; parent.side_tributaries.append(other)
    return model


def assert_svg(model, preset, scale, worker, tmp_path, **extra):
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, debug=True, legend=True, **extra)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('variant', VARIANTS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('side', ['left', 'right'])
def test_complete_child_geometry(variant, preset, scale, side, worker, tmp_path):
    model = child_model(variant); model.branches[0].side = side
    assert_svg(model, preset, scale, worker, tmp_path)


@pytest.mark.parametrize('kind', ['tributary', 'distributary', 'waterway_contact', 'transfer_source', 'transfer_destination', 'custom'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('side', ['left', 'right'])
def test_reference_kind_and_transfer_directions(kind, preset, side, worker, tmp_path):
    model = child_model('route', 'transfer' if kind.startswith('transfer_') else kind)
    model.branches[0].side = side
    if kind.startswith('transfer_'): model.branches[0].side_tributaries[0].transfer_role = kind.removeprefix('transfer_')
    assert_svg(model, preset, 'uniform', worker, tmp_path)


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('same_object', [False, True])
def test_equal_ids_and_shared_child_objects(preset, same_object, worker, tmp_path):
    model = child_model('route'); other = deepcopy(model.branches[0]); other.side = 'right'
    if same_object: other.side_tributaries[0] = model.branches[0].side_tributaries[0]
    else: other.side_tributaries[0].junction_km = 7.
    model.branches.append(other)
    assert_svg(model, preset, 'uniform', worker, tmp_path)


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('variant', ['unnamed_hidden', 'unnamed_shown', 'fish_hidden', 'parent_hidden'])
def test_child_visibility(variant, preset, worker, tmp_path):
    model = child_model('route'); p = model.branches[0]; child = p.side_tributaries[0]
    if variant.startswith('unnamed'): child.label = ''
    if variant == 'fish_hidden': child.waterway_type = 'fish_pass'
    if variant == 'parent_hidden': p.waterway_type = 'fish_pass'
    assert_svg(model, preset, 'uniform', worker, tmp_path,
               show_unnamed_tributaries=variant=='unnamed_shown', show_fish_passes=False)


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_full_native_svg_blocks_child_and_flow_helpers(preset, worker, monkeypatch, tmp_path):
    model = child_model('many'); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, legend=True)
    svg.render_svg(model, a, **opts)
    def forbidden(*a, **kw): raise AssertionError('Python child serializer executed')
    for name in ['_render_side_tributary_geometry_python', '_side_tributary_geometry_python',
                 '_horizontal_flow_indicator', '_vertical_flow_indicator', '_diagonal_flow_indicator']:
        monkeypatch.setattr(svg, name, forbidden)
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('failure', ['list', 'parent', 'child', 'boolean', 'missing', 'duplicate',
                                    'path', 'class', 'xml', 'element', 'nan', 'clip', 'compare'])
@pytest.mark.parametrize('preset', ['compact', 'metro'])
def test_invalid_child_preserves_file(failure, preset, worker, monkeypatch, tmp_path):
    model = child_model('route'); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); entries = value['side_tributary_geometry']; lines = entries[0][2]
            if failure == 'list': value['side_tributary_geometry'] = None
            if failure == 'parent': entries[0][0] = 999
            if failure == 'child': entries[0][1] = 999
            if failure == 'boolean': entries[0][1] = False
            if failure == 'missing': entries.clear()
            if failure == 'duplicate': entries.append(entries[0])
            if failure == 'path': lines[0] = lines[0].replace('branch-path-way-901', 'wrong')
            if failure == 'class': lines[0] = lines[0].replace('branch-side-tributary', 'wrong')
            if failure == 'xml': lines[0] = '<path '
            if failure == 'element': lines.append('<script/>')
            if failure == 'nan': lines[0] = lines[0].replace('M ', 'M nan ')
            if failure == 'clip': lines[-1] = lines[-1].replace('clip-path="url(#', 'clip-path="url(https://')
            if failure == 'compare': lines[-1] = lines[-1].replace('flow-indicator-branch', 'flow-indicator-main-stem')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, layout_preset=preset, backend='compare' if failure=='compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'
