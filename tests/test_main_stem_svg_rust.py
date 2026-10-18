"""Native main-stem markup, underground intervals and contained chevrons."""
from copy import deepcopy

import pytest

from riverfahrplan import svg_renderer as svg
from riverfahrplan import river_render_plan_rust as native
from riverfahrplan.model import RiverModel
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_river_render_plan_rust import options


@pytest.mark.parametrize('case', reference.CASES)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_complete_svg_preserves_main_stem_bytes(case, preset, scale, worker, tmp_path):
    model = fixture_model(case)
    model.metadata['underground_main_sections'] = [[0., model.main_length_km / 3],
                                                  [model.main_length_km / 2, model.main_length_km]]
    a, b = tmp_path / 'python.svg', tmp_path / 'rust.svg'
    opts = dict(layout_preset=preset, vertical_scale=scale, debug=True, legend=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('length', [0., .0001, 2.])
def test_zero_length_and_underground_extrapolation(preset, length, worker):
    model = RiverModel('Q1', 'Fluss', 1, 2, length, [])
    model.metadata['underground_main_sections'] = [[-.1, length + .1], [0., 0.], [length, 0.]]
    layout = svg.SVG_LAYOUT_PRESETS[preset]
    expected = svg._build_render_plan_python(model, layout, **options())
    actual = svg._build_render_plan(model, layout, backend='compare', rust_command=worker, **options())
    assert actual.main_stem_layer == tuple(svg._render_main_stem_layer_python(model, expected))
    if length == 0:
        assert 'flow-main-stem' not in ''.join(actual.main_stem_layer)


def test_native_layer_uses_no_python_serializer_or_flow_math(worker, monkeypatch, tmp_path):
    model = fixture_model(reference.CASES[1])
    layout = svg.SVG_LAYOUT_PRESETS['metro']
    plan = svg._build_render_plan_python(model, layout, **options())
    expected = tuple(svg._render_main_stem_layer_python(model, plan))
    def forbidden(*a, **kw):
        raise AssertionError('Python main-stem renderer executed')
    for name in ('_render_main_stem_layer_python', '_diagonal_flow_indicator', '_vertical_flow_indicator'):
        monkeypatch.setattr(svg, name, forbidden)
    actual = svg._build_render_plan(model, layout, backend='rust', rust_command=worker, **options())
    assert actual.main_stem_layer == expected
    assert tuple(svg._render_main_stem_layer(model, actual)) == expected


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_complete_native_svg_blocks_python_main_layer(preset, worker, monkeypatch, tmp_path):
    model = fixture_model(reference.CASES[0])
    a, b = tmp_path / 'python.svg', tmp_path / 'rust.svg'
    svg.render_svg(model, a, layout_preset=preset)
    def forbidden(*a, **kw):
        raise AssertionError('Python main-stem layer executed')
    monkeypatch.setattr(svg, '_render_main_stem_layer_python', forbidden)
    svg.render_svg(model, b, layout_preset=preset, backend='rust', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('failure', ['schema', 'xml', 'identity', 'x', 'y', 'interval', 'element', 'compare'])
def test_invalid_main_layer_preserves_existing_svg(failure, worker, monkeypatch, tmp_path):
    model = fixture_model(reference.CASES[0])
    path = tmp_path / 'river.svg'
    path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope))
            lines = value['main_stem_layer']
            if failure == 'schema': value['main_stem_layer'] = True
            if failure == 'xml': lines[0] = '<g '
            if failure == 'identity': lines[0] = lines[0].replace('main-stem-layer', 'wrong')
            if failure == 'x': lines[1] = lines[1].replace('x1="400"', 'x1="401"')
            if failure == 'y': lines[1] = lines[1].replace('y1="100.00"', 'y1="nan"')
            if failure == 'interval': lines[1] = lines[1].replace('id="main-stem"', 'id="extra"')
            if failure == 'element': lines.insert(1, '<script/>')
            if failure == 'compare': lines[1] = lines[1].replace('y1="100.00"', 'y1="101.00"')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, backend='compare' if failure == 'compare' else 'rust', rust_command=worker)
    assert path.read_bytes() == b'previous'
