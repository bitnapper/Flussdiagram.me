"""Native branch fish glyphs preserve placement, rotation and safe rejection."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_render_plan_rust as native
from riverfahrplan.model import RiverEvent
from test_graph_rust import worker
from test_branch_svg_rust import network, VARIANTS


@pytest.mark.parametrize('variant', VARIANTS)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('side', ['left', 'right'])
def test_branch_fish_complete_svg(variant, preset, scale, side, worker, tmp_path):
    model = network(variant)
    model.branches[0].waterway_type = 'fish_pass'
    model.branches[0].side = side
    opts = dict(layout_preset=preset, vertical_scale=scale, show_fish_passes=True,
                debug=variant != 'unknown', legend=True)
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()
    assert f'fish-pass-symbol-way-{model.branches[0].way_id}' in b.read_text()


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_native_complete_svg_never_calls_python_fish(preset, worker, monkeypatch, tmp_path):
    model = network('reverse'); model.branches[0].waterway_type = 'fish_pass'
    model.events = [RiverEvent(42, 5., 'fish_pass', 'Fischpass')]
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, show_fish_passes=True, legend=True)
    svg.render_svg(model, a, **opts)
    def forbidden(*a, **kw): raise AssertionError('Python fish serializer executed')
    monkeypatch.setattr(svg, '_fish_pass_symbol', forbidden)
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('failure', ['missing', 'duplicate', 'identity', 'angle', 'tail', 'body', 'title', 'nan'])
@pytest.mark.parametrize('preset', ['compact', 'metro'])
def test_invalid_fish_preserves_output(failure, preset, worker, monkeypatch, tmp_path):
    model = network('reverse'); model.branches[0].waterway_type = 'fish_pass'
    path = tmp_path/'river.svg'; path.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope)); lines = value['branch_geometry'][0][1]
            glyph = lines[-1]
            if failure == 'missing': lines.pop()
            if failure == 'duplicate': lines.append(glyph)
            if failure == 'identity': lines[-1] = glyph.replace('fish-pass-symbol-way-123', 'fish-pass-symbol-way-456')
            if failure == 'angle': lines[-1] = glyph.replace('rotate(', 'rotate(1')
            if failure == 'tail': lines[-1] = glyph.replace('L -13 6 Z', 'L -12 6 Z')
            if failure == 'body': lines[-1] = glyph.replace('rx="9"', 'rx="nan"')
            if failure == 'title': lines[-1] = glyph.replace('Fischpass', 'Wrong')
            if failure == 'nan': lines[-1] = glyph.replace('translate(', 'translate(nan ')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from riverfahrplan import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, layout_preset=preset, show_fish_passes=True,
                       backend='rust', rust_command=worker)
    assert path.read_bytes() == b'previous'


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_equal_way_ids_keep_fish_positions_distinct(preset, worker, tmp_path):
    model = network('fish')
    other = deepcopy(model.branches[0]); other.side = 'right'; other.junction_km = 8.
    model.branches.append(other)
    a, b = tmp_path/'python.svg', tmp_path/'rust.svg'
    opts = dict(layout_preset=preset, show_fish_passes=True)
    svg.render_svg(model, a, **opts)
    svg.render_svg(model, b, backend='compare', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()
    assert b.read_text().count('id="fish-pass-symbol-way-123"') == 2


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_hidden_branch_fish_emits_no_glyph(preset, worker, tmp_path):
    model = network('fish'); path = tmp_path/'river.svg'
    svg.render_svg(model, path, layout_preset=preset, show_fish_passes=False,
                   backend='compare', rust_command=worker)
    assert 'fish-pass-symbol-way-123' not in path.read_text()
