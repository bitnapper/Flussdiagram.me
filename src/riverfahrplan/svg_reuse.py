"""Direct reusable SVG paint: fragments contain references, never expanded glyphs.

The immutable symbol catalogue is built once per process. Document assembly
includes only referenced definitions; it does not rewrite render fragments.
"""
from hashlib import sha256
from functools import lru_cache
import math
import re

from .shared_data import PAINT

_PITCH = PAINT["pattern"]["pitch"]
_START = PAINT["pattern"]["start"]
_THICKNESS = PAINT["pattern"]["thickness"]

_PICTOGRAMS = {'waterbody': f'<path class="symbol-water" d="{PAINT["waterbody_path"]}"/>', **PAINT['pictograms']}

_FISH = PAINT['fish']
_ORIGIN, _SIZE = PAINT['symbol_origin'], PAINT['symbol_size']
_USE_COORDINATES = dict(x=str(_ORIGIN), y=str(_ORIGIN), width=str(_SIZE), height=str(_SIZE))
_USE = ''.join(f' {key}="{value}"' for key,value in _USE_COORDINATES.items())
_REFERENCES = re.compile(r'(?:href="#|fill="url\(#)(rfp-(?:symbol|chevron)-[^"\)]+)')
_PATTERN = re.compile(r'rfp-chevron-([0-9]+)p([0-9]{2})')


def _catalogue():
    by_kind, definitions, hrefs = {}, {}, {}
    geometries = {kind: (PAINT['symbol_backdrop']+path,
                         ' '.join(sorted(('event-symbol', 'event-'+kind))))
                  for kind, path in _PICTOGRAMS.items()}
    geometries['fish_pass'] = (_FISH, 'fish-pass-symbol')
    for kind, radius in PAINT['circle_radii'].items():
        geometries[kind] = (f'<circle r="{radius}"/>', '')
    for kind, (geometry, css) in geometries.items():
        ident = 'rfp-symbol-'+sha256((css+'|'+geometry).encode()).hexdigest()[:16]
        style = f' class="{css}"' if css else ''
        definitions[ident] = (f'<symbol id="{ident}"{style} viewBox="{_ORIGIN} {_ORIGIN} {_SIZE} {_SIZE}" '
                              f'overflow="visible">{geometry}</symbol>')
        by_kind[kind] = f'<use href="#{ident}"{_USE}/>'
        hrefs[kind] = '#'+ident
    return by_kind, definitions, hrefs


_SYMBOL_USES, _SYMBOL_DEFINITIONS, _SYMBOL_HREFS = _catalogue()


def is_pictogram(kind):
    return kind in _PICTOGRAMS


def symbol_use(kind):
    return _SYMBOL_USES.get(kind, _SYMBOL_USES['point'])


def symbol_attributes(kind):
    return dict(href=_SYMBOL_HREFS.get(kind, _SYMBOL_HREFS['point']),
                **_USE_COORDINATES)


def known_symbol_attributes(attributes):
    return (attributes.get('href') in _SYMBOL_HREFS.values() and attributes ==
            dict(href=attributes['href'], **_USE_COORDINATES))


def pattern_band(length, line_width, phase=0):
    """Constant-size band, independent of the number of visible chevrons."""
    height = f'{line_width:.2f}'
    ident = 'rfp-chevron-'+height.replace('.', 'p')
    # Keep the established centi-unit phase rounding across connected segments.
    first = float(f'{_START-_PITCH-phase:.2f}')
    phase = (_START-first) % _PITCH
    if abs(phase) < .005 or abs(phase-_PITCH) < .005:
        phase = 0.
    transform = f' transform="translate({-phase:.2f} 0)"' if phase else ''
    return (f'<rect class="flow-pattern" x="{phase:.2f}" y="{-line_width/2:.2f}" '
            f'width="{length:.2f}" height="{height}"{transform} fill="url(#{ident})"/>')


@lru_cache(maxsize=128)
def _pattern_definition(ident):
    match = _PATTERN.fullmatch(ident)
    if match is None:
        raise ValueError('Unknown SVG pattern reference')
    height = match[1]+'.'+match[2]
    width = float(height)
    if not math.isfinite(width) or width <= 0:
        raise ValueError('Invalid SVG pattern width')
    half = width/2
    y = f'{-half:.2f}'
    tip = half*math.tan(math.radians(PAINT['pattern']['angle_degrees']))
    points = ' '.join(f'{x:.2f},{v:.2f}' for x,v in
        ((_START,-half),(_START+tip,0),(_START,half),(_START+_THICKNESS,half),(_START+tip+_THICKNESS,0),(_START+_THICKNESS,-half)))
    return (f'<pattern id="{ident}" patternUnits="userSpaceOnUse" '
            f'x="0" y="{y}" width="{_PITCH}" height="{height}" viewBox="0 {y} {_PITCH} {height}">'
            f'<polygon class="flow-chevron" points="{points}"/></pattern>')


def complete_svg(document):
    """Assemble used catalogue definitions without transforming body geometry."""
    definitions = []
    for ident in sorted(set(_REFERENCES.findall(document))):
        if f'id="{ident}"' in document:
            continue
        definition = (_pattern_definition(ident) if ident.startswith('rfp-chevron-') else
                      _SYMBOL_DEFINITIONS.get(ident))
        if definition is None:
            raise ValueError('Unknown SVG symbol reference')
        definitions.append(definition)
    if not definitions:
        return document
    start = document.find('<svg ')
    end = document.find('>', start)
    if start < 0 or end < 0:
        raise ValueError('Reusable SVG definitions require a document root')
    return document[:end+1]+'<defs>'+''.join(definitions)+'</defs>'+document[end+1:]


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
            match = re.fullmatch(r'url\(#(rfp-chevron-(?:[a-f0-9]+|[0-9]+p[0-9]{2}))\)', fill)
            if not match or match[1] not in targets or targets[match[1]].tag != ns+'pattern':
                raise ValueError('Invalid SVG pattern reference')
