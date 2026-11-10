"""Native radial layout, wrapping, byte parity and staged publication."""
from copy import deepcopy
import json
import random
from pathlib import Path
from xml.etree import ElementTree

import pytest
from riverfahrplan import waterbody_radial as radial
from riverfahrplan import radial_svg_rust as native
from test_graph_rust import worker


def body(count=1):
    return {'name': 'See', 'river_id': 'W1', 'center': [10., 51.], 'area_m2': 100,
            'waterbody_kind': 'lake', 'ports': [
                {'name': f'Gewässer {i}', 'river_id': f'R{i+1}', 'direction': 'unknown',
                 'lon': 10 + i * .003, 'lat': 51 + (i % 3) * .002} for i in range(count)]}


def parity(data, worker, primary=None, embedded=True, backend='compare'):
    expected = radial.render_radial_python(data, primary, allow_unresolved=True, embedded=embedded)
    actual = radial.render_radial(data, primary, allow_unresolved=True, embedded=embedded,
                                 backend=backend, rust_command=worker)
    assert actual.encode() == expected.encode()
    ElementTree.fromstring(actual)
    return actual


@pytest.mark.parametrize('fixture,primary', [('oderteich', 'Q445057'), ('eckertalsperre', 'Q1281562')])
@pytest.mark.parametrize('embedded', [True, False])
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_real_reference_bytes(fixture, primary, embedded, backend, worker):
    data = json.loads((Path(__file__).parent / 'fixtures' / f'{fixture}_radial_connections.json').read_text())
    parity(data, worker, primary, embedded, backend)


@pytest.mark.parametrize('count', [0, 1, 2, 3, 4, 7, 12, 24, 37, 80])
@pytest.mark.parametrize('embedded', [True, False])
def test_counts_collision_bounds_and_roles(count, embedded, worker):
    data = body(count)
    for i, port in enumerate(data['ports']):
        port['name'] = f'Verbundenes Gewässer mit langem Namen {i}'
        port['direction'] = ['inflow', 'outflow', 'unknown'][i % 3]
    parity(data, worker, embedded=embedded)


@pytest.mark.parametrize('name', ['', '  ', 'A&B <"See">\'s', 'Hühnerbrühe-Graben',
    'Wasserfläche mit\tTabulator\nund\rZeilen', 'goof-ball -- use the -b option!',
    'Deutsch-deutscher-Python-kompatibler Bindestrich-Umbruch',
    'x' * 120, '漢字日本語水源' * 12, 'Mündung 😀 🦕 🐈' * 8,
    '123-456-789 foo--bar foo---bar', 'a-b-c-d-e-f-gh-ij-klmnop',
    '\u00a0\u2007\u202f', 'abcd\u00a0efghi ' * 10, 'µ²-abcd ١٢٣-abc ___-def', 'aa\u0345-bb-cc ' * 10,
    '  leading spaces    and     internal spacing         and trailing   '])
def test_python_compatible_wrapping_and_xml_escaping(name, worker):
    data = body(5)
    data['name'] = name
    for port in data['ports']:
        port['name'] = name
    parity(data, worker)


@pytest.mark.parametrize('area', [None, 0, -1, False, 100, 1234567, 1000000,
    10000, 10000.000000000002, 9999.999999999998, 1e-20, 1e20, 1e25,
    123456789012345678901234567890, float('nan'), float('inf'), '123'])
def test_decimal_area_rounding(area, worker):
    data = body(3)
    data['area_m2'] = area
    parity(data, worker)


def test_primary_selection_preserves_duplicate_identity_roles(worker):
    data = body(4)
    for port in data['ports']:
        port['river_id'] = 'Q2'
    data['ports'][0]['direction'] = 'outflow'
    data['ports'][1]['direction'] = 'inflow'
    parity(data, worker, 'Q2')
    data['ports'][2]['direction'] = 'outflow'
    parity(data, worker, 'Q2')
    with pytest.raises(ValueError):
        radial.render_radial(data, 'Q2', backend='rust', rust_command=worker)


def test_generated_text_wraps_and_layout(worker):
    rng = random.Random(55)
    alphabet = 'aüZ09_-\t\n\r &<>"\'漢😀\u00a0'
    for _ in range(12):
        data = body(rng.randrange(1, 35))
        data['center'] = [rng.uniform(-180, 180), rng.uniform(-89, 89)]
        for port in data['ports']:
            port.update(name=''.join(rng.choices(alphabet, k=rng.randrange(0, 180))),
                        lon=rng.uniform(-180, 180), lat=rng.uniform(-89, 89))
        parity(data, worker, embedded=rng.choice([True, False]))


def test_native_render_and_write_never_call_python_renderer(worker, monkeypatch, tmp_path):
    data = body(24)
    expected = radial.render_radial_python(data, allow_unresolved=True)
    def forbidden(*args, **kwargs):
        raise AssertionError('Python renderer executed')
    monkeypatch.setattr(radial, 'render_radial_python', forbidden)
    monkeypatch.setattr(radial, 'wrap', forbidden)
    monkeypatch.setattr(radial, '_arranged_ports', forbidden)
    assert radial.render_radial(data, allow_unresolved=True, backend='rust', rust_command=worker) == expected
    target = tmp_path / 'lake.svg'
    native.write(data, None, target, allow_unresolved=True, backend='rust', rust_command=worker)
    assert target.read_text() == expected


@pytest.mark.parametrize('failure', ['schema', 'size', 'xml', 'identity', 'ports', 'bounds', 'timeout', 'compare'])
def test_failed_staged_write_preserves_previous_svg(failure, worker, monkeypatch, tmp_path):
    data = body(3)
    target = tmp_path / 'lake.svg'
    target.write_text('previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        if failure == 'timeout':
            raise ValueError('worker timeout')
        def decode(response):
            response = deepcopy(response)
            path = Path(request['output_path'])
            if failure == 'schema': response['schema_version'] = True
            if failure == 'size': response['bytes'] += 1
            if failure in {'xml', 'identity', 'ports', 'bounds'}:
                svg = path.read_text()
                if failure == 'xml': svg = '<svg '
                if failure == 'identity': svg = svg.replace('See – Anschlussdiagramm', 'Wrong')
                if failure == 'ports': svg = svg.replace('data-river-id="R1"', 'data-river-id="R999"')
                if failure == 'bounds': svg = svg.replace('viewBox="0 ', 'viewBox="nan ')
                path.write_text(svg)
                response['bytes'] = path.stat().st_size
            return decoder(response)
        return original(command, mode, request, timeout, decoder=decode)
    monkeypatch.setattr(native, '_run', corrupted)
    if failure == 'compare':
        monkeypatch.setattr(radial, 'render_radial_python', lambda *a, **k: 'different')
    with pytest.raises(ValueError):
        native.write(data, None, target, allow_unresolved=True,
                     backend='compare' if failure == 'compare' else 'rust', rust_command=worker)
    assert target.read_text() == 'previous'
    assert not list(tmp_path.glob('.riverfahrplan-*'))


def test_boolean_positive_area_is_rejected_like_decimal_reference(worker):
    data = body(3)
    data['area_m2'] = True
    with pytest.raises(Exception):
        radial.render_radial_python(data, allow_unresolved=True)
    with pytest.raises(ValueError):
        radial.render_radial(data, allow_unresolved=True, backend='rust', rust_command=worker)


@pytest.mark.parametrize('control', ['\x00', '\x0b', '\x0c', '\x1f'])
def test_invalid_xml_text_cannot_replace_existing_svg(control, worker, tmp_path):
    data = body(1)
    data['name'] = 'See' + control
    path = tmp_path / 'lake.svg'
    path.write_text('previous')
    with pytest.raises(ValueError):
        native.write(data, None, path, allow_unresolved=True, backend='rust', rust_command=worker)
    assert path.read_text() == 'previous'


def test_regional_native_build_and_refresh_do_not_use_python_renderer(worker, monkeypatch, tmp_path):
    from riverfahrplan.regional import build_regional_site
    from riverfahrplan.connected_waterbodies import refresh_waterbody_diagrams
    from riverfahrplan.resources import default_web_dir
    from test_connected_waterbodies import fixture
    def forbidden(*args, **kwargs):
        raise AssertionError('Python radial renderer executed')
    monkeypatch.setattr(radial, 'render_radial_python', forbidden)
    monkeypatch.setattr(radial, 'wrap', forbidden)
    root = tmp_path / 'site'
    report = build_regional_site(fixture(), root, default_web_dir(), wikidata_ids=['Q1'],
                                model_backend='rust', rust_command=worker, standalone_svg=True)
    assert report['connected_waterbodies']['published'] == 1
    before = {p.name: p.read_bytes() for p in (root / 'waterbodies/Q2').glob('*.svg')}
    assert len(before) == 2
    assert refresh_waterbody_diagrams(root, backend='rust', rust_command=worker) == 1
    assert {p.name: p.read_bytes() for p in (root / 'waterbodies/Q2').glob('*.svg')} == before


@pytest.mark.parametrize('embedded', [True, False])
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_staged_svg_preserves_literal_carriage_returns(worker, tmp_path, embedded, backend):
    data = body(2)
    data['name'] = 'See\r\nmit\rZeilen'
    data['ports'][0]['name'] = 'Bach\r\nund\rQuelle'
    expected = radial.render_radial_python(data, allow_unresolved=True, embedded=embedded).encode()
    path = tmp_path / 'lake.svg'
    native.write(data, None, path, allow_unresolved=True, embedded=embedded,
                 backend=backend, rust_command=worker)
    assert path.read_bytes() == expected
