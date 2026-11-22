"""Validated native full-document serialization after native planning."""
from xml.etree import ElementTree
import math
import re
import os
import hashlib
from pathlib import Path
from .graph_rust import _run
from .river_render_plan_rust import packet


def _xml_text(value):
    return value.replace('\r\n', '\n').replace('\r', '\n')


def _xml_attribute(value):
    return _xml_text(value).replace('\n', ' ').replace('\t', ' ')


def validate(value, model, plan, *, embedded, mode, scale):
    if (type(value) is not dict or set(value) != {'schema_version', 'svg'}
            or type(value['schema_version']) is not int or value['schema_version'] != 1
            or type(value['svg']) is not str):
        raise ValueError('invalid native SVG document envelope')
    content = value['svg']
    if not content.startswith('<?xml version="1.0" encoding="UTF-8"?>\n') or not content.endswith('</svg>') or '<!' in content:
        raise ValueError('invalid native SVG document boundaries/declaration')
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as error:
        raise ValueError('invalid native SVG document XML') from error
    ns = '{http://www.w3.org/2000/svg}'
    identity = 'data-river-id' if model.wikidata_id.startswith(('R', 'W')) else 'data-wikidata-id'
    attrs = {'id': 'riverfahrplan', 'class': 'riverfahrplan', identity: _xml_attribute(model.wikidata_id),
             'data-embedded': str(bool(embedded)).lower(), 'data-waterway-link-mode': mode,
             'data-vertical-scale': scale, 'viewBox': f'0 0 {plan.width} {plan.height}'}
    if root.tag != ns+'svg' or root.attrib != attrs:
        raise ValueError('invalid native SVG document root')
    title = root.find(ns+'title')
    if (title is None or title.attrib != {'id': 'document-title'} or len(title)
            or (title.text or '') != _xml_text(model.name)):
        raise ValueError('invalid native SVG document title')
    allowed = {ns+tag for tag in ('g', 'text', 'tspan', 'a', 'title', 'style', 'rect', 'circle',
                                 'ellipse', 'path', 'line', 'clipPath', 'polygon', 'defs', 'pattern', 'symbol', 'use')}
    for element in root.iter():
        if element is root:
            continue
        if element.tag not in allowed or any(attr.lower().startswith('on') for attr in element.attrib):
            raise ValueError('invalid native SVG document element/attribute')
    number = r'[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?'
    for element in root.iter():
        for attr, value in element.attrib.items():
            if attr in {'x', 'y', 'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'r', 'rx', 'ry', 'width', 'height', 'dy'}:
                if value == '100%' and attr in {'width', 'height'}:
                    continue
                numeric = value.removesuffix('em') if attr == 'dy' else value
                if not re.fullmatch(number, numeric) or not math.isfinite(float(numeric)):
                    raise ValueError('invalid native SVG document coordinate')
            elif attr in {'d', 'points', 'transform'}:
                residual = re.sub(number, '', value)
                if attr == 'transform':
                    residual = residual.replace('translate', '').replace('rotate', '')
                    allowed_residual = r'[()\s,]*'
                elif attr == 'd':
                    allowed_residual = r'[MmZzLlHhVvCcSsQqTtAa\s,]*'
                else:
                    allowed_residual = r'[\s,]*'
                if not re.fullmatch(allowed_residual, residual):
                    raise ValueError('invalid native SVG document geometry')
                if any(not math.isfinite(float(token)) for token in re.findall(number, value)):
                    raise ValueError('invalid native SVG document geometry coordinate')
    from .svg_reuse import validate_references
    validate_references(root)
    layers = [(child.get('id'), child.get('class')) for child in root if child.tag == ns+'g']
    expected = [('branch-layer', 'svg-layer branch-layer'), ('passage-layer', 'svg-layer passage-layer'),
                ('main-stem-layer', 'svg-layer main-stem-layer'), ('event-layer', 'svg-layer event-layer')]
    # Main-stem IDs/classes are part of the established layer contract.
    if layers[:4] != expected:
        raise ValueError('invalid native SVG document layer order')
    return content


def render(model, layout, options, plan, command, *, mode, stylesheet, stylesheet_reference):
    request = {'schema_version': 1, 'plan_request': packet(model, layout, options),
               'waterway_link_mode': mode, 'component': 'document', 'stylesheet': stylesheet,
               'stylesheet_reference': None if stylesheet_reference is None else str(stylesheet_reference)}
    return _run(command, '--river-svg-document', request, 300,
                decoder=lambda value: validate(value, model, plan, embedded=options['embedded'],
                                               mode=mode, scale=options['vertical_scale']))


def _read_staged_svg(command, path, river_id, value):
    if (value['river_id'] != river_id or value['output_path'] != os.fspath(path)
            or type(value['bytes']) is not int or value['bytes'] <= 0):
        raise ValueError('invalid SVG file acknowledgement')
    if value['bytes'] > getattr(command, '_response_limit', 512 * 1024 * 1024):
        raise ValueError('SVG file byte limit exceeded')
    try:
        with Path(path).open('rb') as stream:
            content = stream.read(value['bytes'] + 1)
    except OSError as error:
        raise ValueError('cannot read staged SVG file') from error
    if len(content) != value['bytes']:
        raise ValueError('invalid SVG file byte count')
    try:
        return content.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError('invalid SVG file UTF-8') from error


def render_planned(model, layout, options, command, *, mode, stylesheet, stylesheet_reference, compare=False,
                   output_path=None, retained_model_key=None, native_publication=False):
    """Plan once in Rust and validate that plan alongside its complete document."""
    from .river_render_plan_rust import decode, equivalent
    if native_publication and (retained_model_key is None or compare):
        raise ValueError('native publication SVG requires its held model and native file path')
    if retained_model_key is not None:
        from .worker_session import RustWorkerSession
        if not isinstance(command, RustWorkerSession) or output_path is None:
            raise ValueError('retained SVG requires an output path and caller-owned worker session')
        from dataclasses import asdict
        plan_request = {'schema_version': 73, 'layout': asdict(layout), **options}
    else:
        plan_request = packet(model, layout, options)
    schema = 125 if native_publication else (121 if compare else 122) if retained_model_key is not None else (94 if output_path is None else 95)
    request = {'schema_version': schema, 'plan_request': plan_request,
               'waterway_link_mode': mode, 'component': 'document', 'stylesheet': stylesheet,
               'stylesheet_reference': None if stylesheet_reference is None else str(stylesheet_reference)}
    if output_path is not None:
        request['output_path'] = os.fspath(output_path)
    if retained_model_key is not None and not native_publication:
        from .river_render_plan_rust import object_tokens
        request.update(event_tokens=object_tokens(model.events), passage_tokens=object_tokens(model.passages))
    def decoder(value):
        if schema in (122, 125):
            from types import SimpleNamespace
            fields = {'schema_version', 'key', 'river_id', 'output_path', 'bytes', 'sha256', 'dimensions'}
            if (type(value) is not dict or set(value) != fields
                    or type(value['schema_version']) is not int or value['schema_version'] != schema
                    or value['key'] != retained_model_key
                    or type(value['sha256']) is not str or not re.fullmatch('[0-9a-f]{64}', value['sha256'])):
                raise ValueError('invalid compact SVG file acknowledgement')
            dimensions = value['dimensions']
            if (type(dimensions) is not dict or set(dimensions) != {'width', 'height'}
                    or type(dimensions['width']) is not int or dimensions['width'] < layout.width
                    or type(dimensions['height']) not in (int, float)
                    or not math.isfinite(dimensions['height']) or dimensions['height'] < 300
                    or not layout.diagonal and type(dimensions['height']) is not int):
                raise ValueError('invalid compact SVG dimensions')
            content = _read_staged_svg(command, output_path, model.wikidata_id, value)
            if hashlib.sha256(content.encode('utf-8')).hexdigest() != value['sha256']:
                raise ValueError('invalid compact SVG file hash')
            return validate({'schema_version': 1, 'svg': content}, model, SimpleNamespace(**dimensions),
                            embedded=options['embedded'], mode=mode, scale=options['vertical_scale'])
        fields = {'schema_version', 'plan', 'svg'} if schema == 94 else {
            'schema_version', 'plan', 'river_id', 'output_path', 'bytes'}
        if (type(value) is not dict or set(value) != fields
                or type(value['schema_version']) is not int or value['schema_version'] != schema):
            raise ValueError('invalid native planned SVG document envelope')
        validation_request = plan_request
        if retained_model_key is not None:
            from .river_render_plan_rust import queries
            validation_request = {**plan_request, 'y_queries': queries(model)}
        plan = decode(value['plan'], model, layout, options, command, validation_request)
        if compare:
            from .svg_renderer import _build_render_plan_python
            equivalent(plan, _build_render_plan_python(model, layout, **options), model)
        content = value['svg'] if schema == 94 else _read_staged_svg(command, output_path, model.wikidata_id, value)
        return validate({'schema_version': 1, 'svg': content}, model, plan,
                        embedded=options['embedded'], mode=mode, scale=options['vertical_scale'])
    if retained_model_key is not None:
        return decoder(command.model_svg_file(retained_model_key, model.wikidata_id, request))
    return _run(command, '--river-svg-document', request, 300, decoder=decoder)
