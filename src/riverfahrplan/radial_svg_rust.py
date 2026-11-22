"""Native radial layout/SVG; stage artifacts before validated publication."""
import math
import os
from pathlib import Path
from xml.etree import ElementTree

from .artifact_writes import staged_artifact
from .backend_selection import validate_backend
from .graph_rust import _run


def _request(data, primary, allow_unresolved, embedded):
    area = data.get('area_m2')
    decimal = str(area) if isinstance(area, (int, float)) and math.isfinite(area) and area > 0 else None
    return {'schema_version': 55, 'data': {
        'name': data['name'], 'river_id': data['river_id'], 'center': data['center'],
        'waterbody_kind': data.get('waterbody_kind'),
        'ports': [{**{k: p[k] for k in ('name', 'river_id', 'direction', 'lon', 'lat')},
                   'shore_order': p.get('shore_order')} for p in data['ports']],
    }, 'primary_outflow': primary, 'allow_unresolved': allow_unresolved,
        'embedded': embedded, 'area_decimal': decimal, 'output_path': None}


def _validate_svg(svg, data, embedded):
    if type(svg) is not str or not svg.startswith('<svg ') or '<!DOCTYPE' in svg or '<!ENTITY' in svg:
        raise ValueError('invalid native radial SVG')
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as error:
        raise ValueError('invalid native radial XML') from error
    ns = '{http://www.w3.org/2000/svg}'
    if (root.tag != ns + 'svg' or root.get('class') != 'waterbody-diagram'
            or root.get('data-embedded') != str(embedded).lower()
            or root.findtext(ns + 'title') != data['name'].replace('\r\n', '\n').replace('\r', '\n') + ' – Anschlussdiagramm'):
        raise ValueError('invalid native radial SVG identity')
    if sorted(a.get('data-river-id') for a in root.findall(ns + 'a')) != sorted(p['river_id'] for p in data['ports']):
        raise ValueError('invalid native radial SVG connections')
    try:
        bounds = [float(v) for v in root.attrib['viewBox'].split()]
        if (len(bounds) != 4 or any(not math.isfinite(v) for v in bounds)
                or bounds[0] != 0 or bounds[2] <= 0 or bounds[3] <= 0
                or float(root.attrib['width']) != bounds[2] or float(root.attrib['height']) != bounds[3]):
            raise ValueError('invalid native radial SVG bounds')
    except (KeyError, TypeError) as error:
        raise ValueError('invalid native radial SVG bounds') from error
    from .svg_reuse import validate_references
    validate_references(root)
    return svg


def _native(data, primary, allow_unresolved, embedded, command, path=None):
    request = _request(data, primary, allow_unresolved, embedded)
    if path is not None:
        request['output_path'] = os.fspath(path)
    def decode(result):
        field = 'bytes' if path is not None else 'svg'
        if (type(result) is not dict or set(result) != {'schema_version', field}
                or type(result['schema_version']) is not int or result['schema_version'] != 1):
            raise ValueError('invalid native radial SVG response')
        if path is not None:
            if type(result['bytes']) is not int or result['bytes'] != path.stat().st_size:
                raise ValueError('invalid native radial SVG size')
            svg = path.read_bytes().decode('utf-8')
        else:
            svg = result['svg']
        return _validate_svg(svg, data, embedded)
    return _run(command, '--radial-svg', request, 300, decoder=decode)


def render(data, primary=None, *, allow_unresolved=False, embedded=True, backend, rust_command):
    validate_backend(backend, rust_command)
    svg = _native(data, primary, allow_unresolved, embedded, rust_command)
    if backend == 'compare':
        from .waterbody_radial import render_radial_python
        if svg != render_radial_python(data, primary, allow_unresolved=allow_unresolved, embedded=embedded):
            raise ValueError('Rust/Python radial SVG byte mismatch')
    return svg


def write(data, primary, path, *, allow_unresolved=False, embedded=True, backend='python', rust_command=None):
    validate_backend(backend, rust_command)
    path = Path(path)
    with staged_artifact(path) as staged:
        if backend == 'python':
            from .waterbody_radial import render_radial_python
            staged.write_text(render_radial_python(data, primary, allow_unresolved=allow_unresolved, embedded=embedded), encoding='utf-8')
        else:
            svg = _native(data, primary, allow_unresolved, embedded, rust_command, staged)
            if backend == 'compare':
                from .waterbody_radial import render_radial_python
                if svg != render_radial_python(data, primary, allow_unresolved=allow_unresolved, embedded=embedded):
                    raise ValueError('Rust/Python radial SVG byte mismatch')
    return path
