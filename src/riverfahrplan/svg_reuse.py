"""Direct reusable SVG paint: fragments contain references, never expanded glyphs.

The immutable symbol catalogue is built once per process. Document assembly
includes only referenced definitions; it does not rewrite render fragments.
"""
from hashlib import sha256
from functools import lru_cache
import math
import re

from .svg_contract import WATERBODY_EVENT_PATH

_PICTOGRAMS = {'waterbody': f'<path class="symbol-water" d="{WATERBODY_EVENT_PATH}"/>',
 'waterfall': '<path class="symbol-line" d="M -9 -6 H 9 M -6 -3 V 4 M 0 -3 V 7 M 6 -3 V 4"/><path '
              'class="symbol-water" d="M -9 8 H 9"/>',
 'weir': '<path class="symbol-line" d="M -9 -5 H 9 V -1 L 5 3 L 1 -1 L -3 3 L -7 -1 L -9 1 '
         'Z"/><path class="symbol-water" d="M -8 7 H 8"/>',
 'ford': '<path class="symbol-water" d="M -9 -6 H 9 M -9 6 H 9"/><circle class="symbol-stone" '
         'cx="-6" cy="1" r="1.6"/><circle class="symbol-stone" cx="0" cy="-1" r="1.6"/><circle '
         'class="symbol-stone" cx="6" cy="1" r="1.6"/>',
 'bridge': '<path class="symbol-line" d="M -10 -5 H 10 M -9 -5 V 6 M 9 -5 V 6 M -9 6 Q 0 -4 9 6"/>',
 'dam': '<path class="symbol-solid" d="M -9 -6 H 9 L 7 6 H -7 Z"/><path class="symbol-spill" d="M '
        '0 -4 V 4"/>',
 'aqueduct': '<path class="symbol-line" d="M -10 -6 V 0 H 10 V -6 M -9 7 Q 0 -4 9 7 M -9 0 V 7 M 9 '
             '0 V 7"/><path class="symbol-water" d="M -8 -3 Q -5 -5 -2 -3 T 4 -3 T 10 -3"/>',
 'air_shaft': '<path class="symbol-line" d="M -6 7 V -3 H 6 V 7 M -9 -3 H 9 M -4 -7 V -11 M 0 -7 V '
              '-12 M 4 -7 V -11"/>',
 'mine_shaft': '<path class="symbol-line" d="M -6 7 V -3 H 6 V 7 M -9 -3 H 9 M -5 -7 H 5"/>'}

_FISH = ('<path class="fish-pass-symbol-tail" d="M -7 0 L -13 -6 L -13 6 Z"/>'
         '<ellipse class="fish-pass-symbol-body" cx="1" cy="0" rx="9" ry="5"/>'
         '<circle class="fish-pass-symbol-eye" cx="5" cy="-1.5" r="1"/>')
_USE = ' x="-14" y="-14" width="28" height="28"'
_REFERENCES = re.compile(r'(?:href="#|fill="url\(#)(rfp-(?:symbol|chevron)-[^"\)]+)')
_PATTERN = re.compile(r'rfp-chevron-([0-9]+)p([0-9]{2})')


def _catalogue():
    by_kind, definitions, hrefs = {}, {}, {}
    geometries = {kind: ('<circle class="symbol-backdrop" r="12"/>'+path,
                         ' '.join(sorted(('event-symbol', 'event-'+kind))))
                  for kind, path in _PICTOGRAMS.items()}
    geometries['fish_pass'] = (_FISH, 'fish-pass-symbol')
    for kind, radius in [('source',7),('formation',7),('mouth',9),('point',5)]:
        geometries[kind] = (f'<circle r="{radius}"/>', '')
    for kind, (geometry, css) in geometries.items():
        ident = 'rfp-symbol-'+sha256((css+'|'+geometry).encode()).hexdigest()[:16]
        style = f' class="{css}"' if css else ''
        definitions[ident] = (f'<symbol id="{ident}"{style} viewBox="-14 -14 28 28" '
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
                x='-14', y='-14', width='28', height='28')


def known_symbol_attributes(attributes):
    return (attributes.get('href') in _SYMBOL_HREFS.values() and attributes ==
            dict(href=attributes['href'], x='-14', y='-14', width='28', height='28'))


def pattern_band(length, line_width, phase=0):
    """Constant-size band, independent of the number of visible chevrons."""
    height = f'{line_width:.2f}'
    ident = 'rfp-chevron-'+height.replace('.', 'p')
    # Keep the established centi-unit phase rounding across connected segments.
    first = float(f'{-12-phase:.2f}')
    phase = (8-first) % 20
    if abs(phase) < .005 or abs(phase-20) < .005:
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
    tip = half*math.tan(math.radians(35))
    points = ' '.join(f'{x:.2f},{v:.2f}' for x,v in
        ((8,-half),(8+tip,0),(8,half),(12,half),(12+tip,0),(12,-half)))
    return (f'<pattern id="{ident}" patternUnits="userSpaceOnUse" '
            f'x="0" y="{y}" width="20" height="{height}" viewBox="0 {y} 20 {height}">'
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
