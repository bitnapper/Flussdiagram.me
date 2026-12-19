"""Native branch fish glyphs preserve placement, rotation and safe rejection."""
from copy import deepcopy
import pytest
from flussdiagramme import river_render_plan_rust as native
import native_test_api as svg
from flussdiagramme.model import RiverEvent
from test_graph_rust import worker
from test_branch_svg_rust import network, VARIANTS

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_native_complete_svg_never_calls_python_fish(preset, worker, monkeypatch, tmp_path):
    model = network('reverse')
    model.branches[0].waterway_type = 'fish_pass'
    model.events = [RiverEvent(42, 5.0, 'fish_pass', 'Fischpass')]
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    opts = dict(layout_preset=preset, show_fish_passes=True, legend=True)
    svg.render_svg(model, a, **opts)

    def forbidden(*a, **kw):
        raise AssertionError('Python fish serializer executed')
    pass
    svg.render_svg(model, b, backend='rust', rust_command=worker, **opts)
    assert a.read_bytes() == b.read_bytes()

@pytest.mark.parametrize('failure', ['missing', 'duplicate', 'identity', 'angle', 'tail', 'body', 'title', 'nan'])
@pytest.mark.parametrize('preset', ['compact', 'metro'])
def test_invalid_fish_preserves_output(failure, preset, worker, monkeypatch, tmp_path):
    model = network('reverse')
    model.branches[0].waterway_type = 'fish_pass'
    path = tmp_path / 'river.svg'
    path.write_bytes(b'previous')
    original = native._run

    def corrupted(command, mode, request, timeout, *, decoder):

        def corrupt(envelope):
            value = deepcopy(envelope.get('plan', envelope))
            lines = value['branch_geometry'][0][1]
            glyph = lines[-1]
            if failure == 'missing':
                lines.pop()
            if failure == 'duplicate':
                lines.append(glyph)
            if failure == 'identity':
                lines[-1] = glyph.replace('fish-pass-symbol-way-123', 'fish-pass-symbol-way-456')
            if failure == 'angle':
                lines[-1] = glyph.replace('rotate(', 'rotate(1')
            if failure == 'tail':
                lines[-1] = glyph.replace('href="#', 'href="#invalid-')
            if failure == 'body':
                lines[-1] = glyph.replace('width="28"', 'width="nan"')
            if failure == 'title':
                lines[-1] = glyph.replace('Fischpass', 'Wrong')
            if failure == 'nan':
                lines[-1] = glyph.replace('translate(', 'translate(nan ')
            return decoder({**envelope, 'plan': value} if 'plan' in envelope else value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    from flussdiagramme import river_document_rust
    monkeypatch.setattr(river_document_rust, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, path, layout_preset=preset, show_fish_passes=True, backend='rust', rust_command=worker)
    assert path.read_bytes() == b'previous'
