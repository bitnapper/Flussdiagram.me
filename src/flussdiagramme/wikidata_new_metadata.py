"""Source-backed metadata for newly confirmed tributaries."""
from collections import Counter
import math
from pathlib import Path
import re
from urllib.parse import quote

from .detail_io import detail_path
from .model_io import load_river_model_file
from .wikidata_gkz import GKZ, _codes, _confirmed, fetch_code_owners, load_audit_candidates, load_candidates
from .wikidata_import import KILOMETRE, _reference, statement

RIVER_SOURCE = 'Q7376362'
METRE = 'Q11573'


def _add(entry, subject, prop, value, reference, *, qualifiers=(), unit=None):
    operation = {'action': 'add_statement', **statement(subject, prop, value, list(qualifiers), reference)}
    if unit is not None:
        operation['unit'] = unit
    entry['operations'].append(operation)


def _child_metadata(entry, subject, parent_id, site, protected, site_url, retrieved, diagram_retrieved):
    from .wikidata_tributaries import _endpoint_elevations, _source_coordinates

    osm = entry['osm']
    if not re.fullmatch(r'[RW][1-9][0-9]*', identity := entry.get('river_id') or ''):
        return
    path = detail_path(site / 'rivers' / identity / 'river.json').resolve()
    if not path.is_relative_to(site):
        return
    if path in protected:
        raise ValueError('Ausgabedatei kollidiert mit dem River-JSON des Zuflusses')
    try:
        child = load_river_model_file(path)
    except (OSError, ValueError, TypeError, KeyError):
        return
    if child.wikidata_id != identity or not any(
        record.get('object_type') == osm['object_type'] and record.get('osm_id') == osm['osm_id']
        and 'main' in record.get('roles', []) for record in child.metadata.get('osm_objects', [])
    ):
        return
    source, mouth = child.source_node_id, child.mouth_node_id
    receiver = getattr(child.mouth_receiver, 'wikidata_id', None)
    if (type(source) is not int or type(mouth) is not int or min(source, mouth) <= 0
            or source == mouth or mouth != osm['confluence_node_id'] or len(child.main_path) < 2
            or {child.main_path[0], child.main_path[-1]} != {source, mouth}
            or (receiver and receiver != parent_id)
            or any(f.get('severity') == 'error' or f.get('code') in {'reversed_main_way', 'mixed_main_way_direction'}
                   for f in child.metadata.get('qa_findings', []))):
        return

    if any(record.get('object_type') == 'node' and record.get('osm_id') == source
           and record.get('tags', {}).get('natural') == 'spring'
           for record in child.metadata.get('osm_objects', [])):
        source_ref = _reference(retrieved, node_id=source)
        source_part = [{'property': 'P518', 'value': RIVER_SOURCE}]
        coords = _source_coordinates(child, path, dist=site, protected_paths=protected, require_source_branches=False)
        if coords:
            lon, lat = coords
            if (all(type(v) in (float, int) and math.isfinite(v) for v in coords)
                    and -180 <= lon <= 180 and -90 <= lat <= 90):
                _add(entry, subject, 'P625', {'latitude': lat, 'longitude': lon},
                     source_ref, qualifiers=source_part)
        elevations = _endpoint_elevations(child, source, spring=True)
        if len(elevations) == 1:
            _add(entry, subject, 'P2044', elevations.pop(), source_ref, qualifiers=source_part, unit=METRE)

    elevations = _endpoint_elevations(child, mouth)
    if len(elevations) == 1:
        mouth_statement = next(op for op in entry['operations'] if op.get('property') == 'P403')
        mouth_statement['qualifiers'].append({'property': 'P2044', 'value': elevations.pop(), 'unit': METRE})

    length = child.main_length_km
    if (type(length) in (int, float) and math.isfinite(length) and length >= 0.005
            and all(getattr(endpoint, 'connection_kind', None) != 'continuation'
                    for endpoint in (child.source_donor, child.mouth_receiver))):
        identity_ref = quote(f"{osm['object_type']}/{osm['osm_id']}", safe='')
        reference = {
            'reference_urls': [{'property': 'P854', 'value': f'{site_url}#osm={identity_ref}'}],
            'retrieved': {'property': 'P813', 'value': diagram_retrieved},
        }
        _add(entry, subject, 'P2043', length, reference, unit=KILOMETRE)


def _add_official_codes(entries, site, protected, parent_id):
    eligible = []
    for entry, subject in entries:
        records = entry['source_objects']
        codes = _codes(records)
        if len(codes) == 1 and GKZ.fullmatch(codes[0]):
            osm = entry['osm']
            object_key = f"{osm['object_type']}/{osm['osm_id']}"
            exact_objects = {f"{r['object_type']}/{r['osm_id']}" for r in records}
            eligible.append((entry, subject, codes[0], object_key, exact_objects))
    if not eligible:
        return
    audit = site / 'catchments-report.json'
    index = site / 'catchments-index.json'
    if any(path.resolve() in protected for path in (audit, index)):
        raise ValueError('Ausgabedatei kollidiert mit dem Einzugsgebietsbericht oder -index')
    candidates = []
    for path, load in ((audit, lambda: load_audit_candidates(audit)),
                       (index, lambda: load_candidates(site))):
        if path.is_file() and path.resolve().is_relative_to(site):
            try:
                candidates.extend(load())
            except (OSError, ValueError, TypeError, KeyError):
                continue
    codes = Counter(code for _, _, code, _, _ in eligible)
    confirmed = {}
    for entry, subject, code, object_key, exact_objects in eligible:
        if codes[code] != 1:
            continue
        sources = {(c['source']['record_url'], c['source']['retrieved']) for c in candidates
                   if c.get('gkz') == code and c.get('river_id') in {parent_id, entry.get('river_id')}
                   and not c.get('wikidata_id') and not c.get('osm_wikidata_ids') and _confirmed(c)
                   and object_key in c['osm_objects'] and set(c['osm_objects']) <= exact_objects}
        if len({url for url, _ in sources}) == 1:
            confirmed[code] = (entry, subject, max(sources, key=lambda source: source[1]))
    owners = fetch_code_owners(confirmed) if confirmed else {}
    for code, (entry, subject, (url, retrieved)) in confirmed.items():
        if owners.get(code):
            continue
        _add(entry, subject, 'P3866', code, {
            'reference_urls': [{'property': 'P854', 'value': url}],
            'retrieved': {'property': 'P813', 'value': retrieved},
        })


def enrich_new_tributaries(proposal, site, protected_paths, site_url, diagram_retrieved):
    if site is None:
        return
    site = Path(site).resolve()
    protected = {Path(path).resolve() for path in protected_paths}
    entries = [(entry, next(op['temporary_id'] for op in entry['operations'] if op['action'] == 'create_item'))
               for entry in proposal['tributaries'] if entry['duplicate_check']['status'] == 'confirmed_missing']
    parent_id = proposal['river']['wikidata_id']
    for entry, subject in entries:
        _child_metadata(entry, subject, parent_id, site, protected, site_url,
                        proposal['retrieved'], diagram_retrieved)
    _add_official_codes(entries, site, protected, parent_id)
