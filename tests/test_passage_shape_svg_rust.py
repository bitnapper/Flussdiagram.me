"""Native passage surfaces follow final ordered placements and retain byte parity."""
from copy import deepcopy
from xml.etree import ElementTree
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from riverfahrplan.model import RiverModel, RiverPassage
from test_graph_rust import worker
from test_river_render_plan_rust import options

VARIANTS = ['plain', 'zero', 'tiny', 'reversed', 'outside', 'nested', 'equal_span', 'touching', 'huge', 'same_id']


def passage_model(variant='plain', kind='lake'):
    p = RiverPassage('way', 123, kind, 'Gewässer MW 🦕 & <Name>', 1, 2, 2., 8.)
    model = RiverModel('Q1', 'Passagen', 1, 2, 10., [], passages=[p])
    if variant == 'zero': p.upstream_km = p.downstream_km
    if variant == 'tiny': p.upstream_km = p.downstream_km + .00001
    if variant == 'reversed': p.upstream_km, p.downstream_km = p.downstream_km, p.upstream_km
    if variant == 'outside': p.downstream_km = -2.; p.upstream_km = 12.
    if variant == 'nested':
        for i in range(7):
            other = deepcopy(p); other.osm_id += i+1
            other.downstream_km += (i+1)*.2; other.upstream_km -= (i+1)*.2
            other.label += ' sehr langer Name ' * 3; model.passages.append(other)
    if variant == 'equal_span':
        other = deepcopy(p); other.osm_id = 99; other.object_type = 'relation'; model.passages.append(other)
    if variant == 'touching':
        other = deepcopy(p); other.osm_id = 99; other.downstream_km = 0.; other.upstream_km = 2.; model.passages.append(other)
    if variant == 'huge': p.osm_id = 2**90; p.object_type = 'relation'
    if variant == 'same_id':
        other = deepcopy(p); other.downstream_km = 3.; other.upstream_km = 5.; other.kind = 'pond'; model.passages.append(other)
    return model


@pytest.mark.parametrize('variant', VARIANTS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('embedded', [False, True])
def test_complete_passage_surfaces(variant, preset, scale, embedded, worker, tmp_path):
    model = passage_model(variant); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, embedded=embedded, debug=True, legend=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('kind', [*svg.PASSAGE_TITLES, 'custom_passage'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_passage_kinds(kind, preset, worker, tmp_path):
    model = passage_model(kind=kind); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    svg.render_svg(model, a, layout_preset=preset, legend=True)
    svg.render_svg(model, b, layout_preset=preset, legend=True, backend='compare', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('same_object', [False, True])
def test_shared_passages_and_duplicate_ids(preset, same_object, worker, tmp_path):
    model = passage_model('same_id')
    if same_object: model.passages.append(model.passages[0])
    else: model.passages.append(deepcopy(model.passages[0]))
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    svg.render_svg(model, a, layout_preset=preset)
    svg.render_svg(model, b, layout_preset=preset, backend='compare', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_complete_native_svg_blocks_passage_shape_helper(preset, worker, monkeypatch, tmp_path):
    model = passage_model('nested'); a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    svg.render_svg(model, a, layout_preset=preset, legend=True)
    def forbidden(*a, **kw): raise AssertionError('Python passage shape serializer executed')
    monkeypatch.setattr(svg, '_passage_shape_python', forbidden)
    svg.render_svg(model, b, layout_preset=preset, legend=True, backend='rust', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()


def test_surface_minimum_height_and_depth_width(worker):
    model = passage_model('nested'); opts = options()
    plan = svg._build_render_plan(model, svg.SVG_LAYOUT_PRESETS['compact'], backend='compare', rust_command=worker, **opts)
    widths = [float(ElementTree.fromstring(s).get('width')) for s in plan.passage_shapes]
    assert widths == [74., 60., 46., 34., 34., 34., 34., 34.]
    model = passage_model('reversed')
    plan = svg._build_render_plan(model, svg.SVG_LAYOUT_PRESETS['compact'], backend='compare', rust_command=worker, **opts)
    shape = ElementTree.fromstring(plan.passage_shapes[0])
    assert (shape.get('height'), shape.get('rx')) == ('1.00', '0.50')


@pytest.mark.parametrize('failure', ['list', 'index', 'boolean', 'missing', 'duplicate', 'xml', 'element', 'class',
                                    'attribute', 'nan', 'width', 'height', 'radius', 'compare'])
@pytest.mark.parametrize('preset', ['compact', 'metro'])
def test_invalid_surface_preserves_file(failure, preset, worker, monkeypatch, tmp_path):
    model = passage_model(); path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); shapes = value['passage_shapes']
            if failure == 'list': value['passage_shapes'] = None
            if failure == 'index': shapes[0][0] = 999
            if failure == 'boolean': shapes[0][0] = False
            if failure == 'missing': shapes.clear()
            if failure == 'duplicate': shapes.append(shapes[0])
            if failure == 'xml': shapes[0][1] = '<rect '
            if failure == 'element': shapes[0][1] = shapes[0][1].replace('rect', 'script')
            if failure == 'class': shapes[0][1] = shapes[0][1].replace('passage-shape-lake', 'wrong')
            if failure == 'attribute': shapes[0][1] = shapes[0][1].replace('/>', ' onclick="bad"/>')
            if failure == 'nan': shapes[0][1] = shapes[0][1].replace('width="74.00"', 'width="nan"')
            if failure == 'width': shapes[0][1] = shapes[0][1].replace('width="74.00"', 'width="-74.00"')
            if failure == 'height': shapes[0][1] = shapes[0][1].replace('height="', 'height="-')
            if failure == 'radius': shapes[0][1] = shapes[0][1].replace('rx="18.00"', 'rx="19.00"')
            if failure == 'compare': shapes[0][1] = shapes[0][1].replace('width="74.00"', 'width="75.00"')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, layout_preset=preset, backend='compare' if failure=='compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'


@pytest.mark.parametrize("preset", ["compact", "metro"])
@pytest.mark.parametrize("debug", [False, True])
def test_unnamed_passages_and_terminals_match_native(preset, debug, worker, tmp_path):
    from test_svg_renderer import unnamed_water_area_model

    model = unnamed_water_area_model()
    opts = dict(layout_preset=preset, debug=debug, legend=True, embedded=True)
    reference, native_svg = tmp_path / "reference.svg", tmp_path / "native.svg"
    svg.render_svg(model, reference, **opts)
    svg.render_svg(model, native_svg, backend="compare", rust_command=worker, **opts)
    assert native_svg.read_bytes() == reference.read_bytes()
