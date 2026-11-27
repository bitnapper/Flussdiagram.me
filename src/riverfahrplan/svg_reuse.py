"""Validate native SVG paint identities and local references; never render SVG."""
from hashlib import sha256
import re
from .shared_data import PAINT

_ORIGIN, _SIZE=PAINT['symbol_origin'],PAINT['symbol_size']
_USE_COORDINATES=dict(x=str(_ORIGIN),y=str(_ORIGIN),width=str(_SIZE),height=str(_SIZE))

def _symbol_hrefs():
    pictograms={'waterbody':f'<path class="symbol-water" d="{PAINT["waterbody_path"]}"/>',**PAINT['pictograms']}
    geometries={kind:(PAINT['symbol_backdrop']+path,' '.join(sorted(('event-symbol','event-'+kind)))) for kind,path in pictograms.items()}
    geometries['fish_pass']=(PAINT['symbol_backdrop']+PAINT['fish'],'event-symbol fish-pass-symbol')
    geometries.update({kind:(f'<circle r="{radius}"/>','') for kind,radius in PAINT['circle_radii'].items()})
    return {kind:'#rfp-symbol-'+sha256((css+'|'+geometry).encode()).hexdigest()[:16] for kind,(geometry,css) in geometries.items()}

_SYMBOL_HREFS=_symbol_hrefs()

def symbol_attributes(kind):
    return dict(href=_SYMBOL_HREFS.get(kind,_SYMBOL_HREFS['point']),**_USE_COORDINATES)

def known_symbol_attributes(attributes):
    return attributes.get('href') in _SYMBOL_HREFS.values() and attributes==dict(href=attributes['href'],**_USE_COORDINATES)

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
