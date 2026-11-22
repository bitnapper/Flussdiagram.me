"""Compact generated SVG paint into local, deterministic reusable definitions.

This operates on our serializer's fixed markup, after fragment validation. It
leaves instance IDs, titles, links and all positioning attributes intact.
"""
from hashlib import sha256
import math
import re

_GROUP = re.compile(r'<g(?P<attrs>[^>]*)>(?P<body>(?:<title>[^<]*</title>|<(?:path|circle|ellipse|polygon|rect)\b[^>]*/>)*)</g>')
_ATTR = re.compile(r'([\w:-]+)="([^"]*)"')
_TITLE = re.compile(r'<title>[^<]*</title>')
_CIRCLE = re.compile(r'<circle(?P<attrs>[^>]*)/>')
_CLIP = re.compile(r'<clipPath id="([^"]+)"><rect x="0" y="([^"]+)" width="([^"]+)" height="([^"]+)"/></clipPath>')
_BANDS = re.compile(r'<g clip-path="url\(#([^"]+)\)">((?:<polygon class="flow-chevron" points="[^"]+"/>)+)</g>')
_POLYGON = re.compile(r'<polygon class="flow-chevron" points="([^"]+)"/>')
_USE = ' x="-14" y="-14" width="28" height="28"'


def compact_svg(document):
    definitions = {}

    def symbol(geometry, css):
        key = sha256((css + '|' + geometry).encode()).hexdigest()[:16]
        ident = 'rfp-symbol-' + key
        style = f' class="{css}"' if css else ''
        definitions[ident] = (f'<symbol id="{ident}"{style} viewBox="-14 -14 28 28" '
                              f'overflow="visible">{geometry}</symbol>')
        return f'<use href="#{ident}"{_USE}/>'

    def group(match):
        attrs, body = match['attrs'], match['body']
        classes = dict(_ATTR.findall(attrs)).get('class', '').split()
        if not ({'event-symbol', 'fish-pass-symbol'} & set(classes)):
            return match[0]
        geometry = _TITLE.sub('', body)
        if not geometry:
            return match[0]
        css = ('fish-pass-symbol' if 'fish-pass-symbol' in classes else
               ' '.join(sorted(set(c for c in classes if c == 'event-symbol' or c.startswith('event-')))))
        return '<g' + attrs + '>' + ''.join(_TITLE.findall(body)) + symbol(geometry, css) + '</g>'

    result = _GROUP.sub(group, document)

    def circle(match):
        attrs = dict(_ATTR.findall(match['attrs']))
        if 'event-symbol' not in attrs.get('class', '').split() or not {'cx', 'cy', 'r'} <= attrs.keys():
            return match[0]
        # The definition inherits per-event fill/stroke from its use instance.
        geometry = f'<circle r="{attrs["r"]}"/>'
        retained = ''.join(f' {key}="{value}"' for key, value in attrs.items() if key not in {'cx', 'cy', 'r'})
        return (f'<g{retained} transform="translate({attrs["cx"]} {attrs["cy"]})">'
                + symbol(geometry, '') + '</g>')

    result = _CIRCLE.sub(circle, result)
    clips = {ident: (y, width, height) for ident, y, width, height in _CLIP.findall(result)}

    def bands(match):
        if match[1] not in clips:
            return match[0]
        y, width, height = clips[match[1]]
        # Legacy bands differ only by a 20-unit translation. Keep one unit cell
        # and let SVG repeat it, independent of total river/segment length.
        numbers = [float(v) for v in re.split(r'[ ,]+', _POLYGON.search(match[2])[1])]
        first = numbers[0]
        half = float(height) / 2
        tip = half * math.tan(math.radians(35))
        unit = ((8, -half), (8 + tip, 0), (8, half),
                (12, half), (12 + tip, 0), (12, -half))
        points = ' '.join(f'{x:.2f},{y:.2f}' for x, y in unit)
        geometry = f'<polygon class="flow-chevron" points="{points}"/>'
        key = sha256((height + '|' + geometry).encode()).hexdigest()[:16]
        ident = 'rfp-chevron-' + key
        definitions[ident] = (f'<pattern id="{ident}" patternUnits="userSpaceOnUse" '
                              f'x="0" y="{y}" width="20" height="{height}" viewBox="0 {y} 20 {height}">{geometry}</pattern>')
        phase = (8 - first) % 20
        if abs(phase) < .005 or abs(phase - 20) < .005:
            phase = 0.
        transform = f' transform="translate({-phase:.2f} 0)"' if phase else ''
        return (f'<g clip-path="url(#{match[1]})"><rect class="flow-pattern" '
                f'x="{phase:.2f}" y="{y}" width="{width}" height="{height}"'
                f'{transform} fill="url(#{ident})"/></g>')

    result = _BANDS.sub(bands, result)
    if not definitions:
        return result
    start = result.find('<svg ')
    end = result.find('>', start)
    if start < 0 or end < 0:
        raise ValueError('Reusable SVG definitions require a document root')
    content = ''.join(definitions[key] for key in sorted(definitions))
    return result[:end+1] + '<defs>' + content + '</defs>' + result[end+1:]


def validate_references(root):
    """Only local, existing targets of the right kind may paint/use geometry."""
    ns = '{http://www.w3.org/2000/svg}'
    elements = list(root.iter())
    # Keep the established occurrence-ID contract (some models deliberately
    # repeat an OSM event). Reusable definitions themselves must be unique.
    ids = [e.get('id') for e in elements if (e.get('id') or '').startswith('rfp-')]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate SVG identity')
    targets = {e.get('id'): e for e in elements if e.get('id')}
    for element in elements:
        if element.tag == ns+'use':
            if not set(element.attrib) <= {'href', 'x', 'y', 'width', 'height'}:
                raise ValueError('Invalid SVG use attributes')
            href = element.get('href', '')
            if not href.startswith('#rfp-symbol-') or href[1:] not in targets or targets[href[1:]].tag != ns+'symbol':
                raise ValueError('Invalid SVG symbol reference')
        if element.tag in {ns+'symbol', ns+'pattern'}:
            if any(name.endswith('href') for name in element.attrib):
                raise ValueError('External SVG definition reference')
            if any(child.tag == ns+'use' for child in element.iter()):
                raise ValueError('Nested SVG symbol reference')
        if element.get('class') == 'flow-pattern':
            fill = element.get('fill', '')
            match = re.fullmatch(r'url\(#(rfp-chevron-[a-f0-9]+)\)', fill)
            if not match or match[1] not in targets or targets[match[1]].tag != ns+'pattern':
                raise ValueError('Invalid SVG pattern reference')
