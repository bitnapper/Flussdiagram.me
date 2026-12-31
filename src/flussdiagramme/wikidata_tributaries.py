"""Read-only Wikidata comparison and QuickStatements for direct tributaries."""
import argparse
import json
from collections import deque
from collections import defaultdict
from dataclasses import replace
from datetime import date
import math
import re
from pathlib import Path
from urllib.parse import urlsplit

from .detail_io import read_json
from .model import RiverBranch
from .model_io import load_river_model_file
from .wikidata_export_paths import _site_from_model_path, export_model_path, export_site
from .wikidata_waterbodies import load_import_model, relation_candidates
from .web_assets import DEFAULT_SITE_URL, _site_url
from .wikidata_gkz import QID, _write, fetch_entities
from .wikidata_descriptions import missing_descriptions, tributary_descriptions
from .wikidata_import import (OPENSTREETMAP, OSM_RELATION_ID, OSM_WAY_ID, SIDE_ITEMS,
                              orographic_side, osm_identity, _existing_wikidata_ids,
                              _quickstatements_reference, _quickstatements_value, _quickstatements_source_lines)


def source_date(value):
    if value is None:
        return None
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value or parsed > date.today():
        raise ValueError('Quelldatum muss YYYY-MM-DD sein und darf nicht in der Zukunft liegen')
    return value


def _direct_connections(model, source_coordinates=None):
    """Yield ordinary tributaries and the upstream branches of a formation."""
    sources = getattr(model, 'source_branches', ())
    source_ways = {way for source in sources for way in [source.way_id, *source.way_ids]}
    source_relations = {source.relation_id for source in sources if source.relation_id is not None}
    source_ids = {source.wikidata_id for source in sources if source.wikidata_id}
    for branch in model.branches:
        if branch.kind != 'tributary':
            continue
        if sources and branch.junction_node_id == model.source_node_id and (
            branch.relation_id in source_relations
            or branch.wikidata_id in source_ids
            or source_ways.intersection([branch.way_id, *branch.way_ids])
        ):
            continue
        yield branch, 'P974'
    if sources:
        lon, lat = source_coordinates or (None, None)
        for source in sources:
            yield RiverBranch(
                way_id=source.way_id, kind='source', label=source.name,
                junction_node_id=model.source_node_id, junction_km=model.main_length_km,
                side=source.side, way_ids=source.way_ids, relation_id=source.relation_id,
                wikidata_id=source.wikidata_id, waterway_type=source.waterway_type,
                junction_lon=lon, junction_lat=lat,
            ), 'P885'


def _connection_ids(model, branch):
    if branch.kind == 'source':
        # Wikidata on the confluence node describes the location, not the brook.
        branch = replace(branch, junction_node_id=None)
    return _existing_wikidata_ids(model, branch)


def identities(model):
    connections = [branch for branch, _ in _direct_connections(model)]
    connections.extend(getattr(model, 'outflows', ()))
    return {qid for branch in connections for qid in _connection_ids(model, branch) if QID.fullmatch(qid)}


def _source_coordinates(model, model_path, *, dist=None, protected_paths=(), require_source_branches=True):
    """Read a locally published source point, tied to this model by both ends."""
    if require_source_branches and not getattr(model, 'source_branches', ()):
        return None
    for name in (f'{model.wikidata_id}.geojson', 'river.geojson', Path(model_path).name):
        path = Path(model_path).with_name(name).resolve()
        if path in protected_paths:
            raise ValueError('Ausgabe kollidiert mit dem GeoJSON des Quellgewässers')
        if dist is not None and not path.is_relative_to(dist):
            continue
        try:
            data = read_json(path)
            stem = data.get('geojson', data)['features'][0]
            props = stem['properties']
            geometry = stem['geometry']
            if (props['feature_type'] == 'main_stem'
                    and (props.get('river_id') or props.get('wikidata_id')) == model.wikidata_id
                    and props['source_node_id'] == model.source_node_id
                    and props['mouth_node_id'] == model.mouth_node_id
                    and props['coordinate_order'] == 'source_to_mouth'
                    and geometry['type'] == 'LineString'):
                lon, lat = geometry['coordinates'][0]
                return lon, lat
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            continue
    return None


def _value(snak):
    return snak.get('datavalue', {}).get('value') if snak.get('snaktype') == 'value' else None


def _coordinate_comparison(actual, expected):
    """Return distance/tolerance in metres; never accept coarse precision blindly."""
    if not isinstance(actual, dict) or actual.get('globe') != 'http://www.wikidata.org/entity/Q2':
        return None
    for value in (actual, expected):
        for key, limit in [('latitude', 90), ('longitude', 180)]:
            number = value.get(key)
            if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number) or abs(number) > limit:
                return None
    lat1, lat2 = map(math.radians, (actual['latitude'], expected['latitude']))
    dlat = lat2 - lat1
    dlon = math.radians(expected['longitude'] - actual['longitude'])
    a = math.sin(dlat / 2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(dlon / 2)**2
    distance = 6371008.8 * 2 * math.asin(math.sqrt(min(1, max(0, a))))
    precision = actual.get('precision')
    tolerance = 0.02
    if not isinstance(precision, bool) and isinstance(precision, (int, float)) and math.isfinite(precision) and precision > 0:
        # Half the diagonal of the stated angular rounding cell, capped at 5 m.
        tolerance = max(tolerance, min(5., 111195. * precision / 2 * math.sqrt(1 + math.cos(lat1)**2)))
    return distance, tolerance


def _equal(actual, expected, unit=None):
    if unit:
        try:
            amount = float(actual['amount'])
            actual_unit = actual['unit'].rsplit('/', 1)[-1]
            length_units = {'Q11573': 1, 'Q828224': 1000, 'Q3710': .3048}
            if actual_unit != unit:
                if actual_unit not in length_units or unit not in length_units:
                    return False
                amount *= length_units[actual_unit] / length_units[unit]
            return math.isclose(amount, expected, abs_tol=0.005 if unit == 'Q828224' else 1e-6, rel_tol=0)
        except (KeyError, TypeError, ValueError):
            return False
    if isinstance(expected, dict):
        comparison = _coordinate_comparison(actual, expected)
        return comparison is not None and comparison[0] <= comparison[1]
    return isinstance(actual, dict) and actual.get('id') == expected


def _reference_edits(snaks, expected):
    """Return edits to a matching reference, or None for a different source."""
    urls = [_value(snak) for snak in snaks.get('P854', [])]
    edits = []
    stated_in = expected.get('stated_in')
    sources = snaks.get('P248', [])
    same_source = not stated_in or any(
        _equal(_value(snak), stated_in['value']) for snak in sources)
    node = expected.get('osm_node_id')
    if node:
        node_id = node['value']
        node_ids = [_value(snak) for snak in snaks.get('P11693', [])]
        if not ((same_source or not sources) and node_id in node_ids):
            node_url = any(
                f'{scheme}://{host}/node/{node_id}{suffix}' in urls
                for scheme in ('https', 'http')
                for host in ('www.openstreetmap.org', 'openstreetmap.org')
                for suffix in ('', '/')
            )
            if node_ids or not node_url or (sources and not same_source):
                return None
            edits.append(f'OSM-Knoten {node_id}: P11693 am vorhandenen Beleg ergänzen')
    elif not same_source:
        return None
    for kind in ('relation', 'way'):
        obj = expected.get(f'osm_{kind}_id')
        if not obj:
            continue
        identifiers = [_value(snak) for snak in snaks.get(obj['property'], [])]
        if obj['value'] in identifiers:
            continue
        if identifiers or not any(
            isinstance(url, str) and urlsplit(url).hostname in {'openstreetmap.org', 'www.openstreetmap.org'}
            and urlsplit(url).path.strip('/') == f"{kind}/{obj['value']}" for url in urls
        ):
            return None
        edits.append(f"OSM-{kind} {obj['value']}: {obj['property']} am vorhandenen Beleg ergänzen")
    for item in expected.get('reference_urls', []):
        url = item['value']
        if url in urls:
            continue
        parts = urlsplit(url)
        if (parts.path == '/' and parts.fragment.startswith('wikidata=')
                and parts._replace(path='').geturl() in urls):
            edits.append(f'P854 am vorhandenen Beleg auf {url} korrigieren')
        else:
            return None
    retrieved = expected.get('retrieved')
    if retrieved and not any(_value(snak) is not None for snak in snaks.get('P813', [])):
        label = next((f"OSM-{kind} {expected[f'osm_{kind}_id']['value']}"
                      for kind in ('node', 'way', 'relation') if f'osm_{kind}_id' in expected),
                     ', '.join(item['value'] for item in expected.get('reference_urls', [])))
        edits.append(f'{label}: P813={retrieved["value"]} am vorhandenen Beleg ergänzen')
    return edits


def _verified_mouth(entity, target, coordinates):
    claims = entity['claims'].get('P403', [])
    if len(claims) != 1 or claims[0].get('rank') not in {'normal', 'preferred'} or not _equal(_value(claims[0].get('mainsnak', {})), target):
        return False
    values = claims[0].get('qualifiers', {}).get('P625', [])
    return len(values) == 1 and _equal(_value(values[0]), coordinates)


def _statement_url(claim):
    statement_id = claim.get('id', '')
    if isinstance(statement_id, str) and '$' in statement_id:
        owner, guid = statement_id.split('$', 1)
        if QID.fullmatch(owner):
            return f'https://www.wikidata.org/wiki/{owner}#{owner}-{guid}'
    return None


def _source_host(url):
    try:
        return (urlsplit(url).hostname or '').removeprefix('www.') if isinstance(url, str) else ''
    except ValueError:
        return ''


def _waterbody_flow_source_present(snaks, expected):
    hosts = {_source_host(_value(snak)) for snak in snaks.get('P854', [])}
    if expected.get('stated_in'):
        return ('openstreetmap.org' in hosts
                or any(_equal(_value(snak), OPENSTREETMAP) for snak in snaks.get('P248', []))
                or any(_value(snak) for prop in (OSM_RELATION_ID, OSM_WAY_ID, 'P11693')
                       for snak in snaks.get(prop, [])))
    expected_host = _source_host(expected['reference_urls'][0]['value'])
    return bool(hosts & {expected_host, 'flussdiagram.me'})


def _existing(entity, prop, target, qualifiers, references, *, junction_verified=False):
    claims = entity['claims'].get(prop, [])
    if any(_value(c.get('mainsnak', {})) is None for c in claims):
        return 'review', 'Unbekannte/Keine-Wert-Aussage vorhanden', [], []
    matching = [c for c in claims if _equal(_value(c.get('mainsnak', {})), target)]
    if prop == 'P403' and any(c not in matching for c in claims):
        return 'review', 'Abweichendes Mündungsgewässer vorhanden', [], []
    if not matching:
        return 'ready', 'Aussage fehlt', qualifiers, references
    if len(matching) != 1 or matching[0].get('rank') not in {'normal', 'preferred'}:
        return 'review', 'Mehrere passende oder verworfene Aussagen vorhanden', [], []
    existing = matching[0].get('qualifiers', {})
    missing = []
    conflicts = []
    for prop_id, expected, unit in qualifiers:
        values = existing.get(prop_id, [])
        if not values:
            missing.append((prop_id, expected, unit))
        elif len(values) != 1 or not _equal(_value(values[0]), expected, unit):
            actual = [_value(value) for value in values]
            detail = f'{prop_id} weicht ab: vorhanden={json.dumps(actual, ensure_ascii=False, sort_keys=True)}, berechnet={json.dumps(expected, ensure_ascii=False, sort_keys=True)}'
            if prop_id == 'P3871':
                bank_names = {value: key for key, value in SIDE_ITEMS.items()}
                bank_names.update({'Q27834918': 'right', 'Q25303600': 'left'})
                names = {'left': 'links', 'right': 'rechts'}
                old = ', '.join(names.get(bank_names.get(v.get('id')), str(v))
                                if isinstance(v, dict) else str(v) for v in actual)
                new = names.get(bank_names.get(expected), expected)
                detail += f'; orografische Seite: vorhanden {old}, erwartet {new} (stromabwärts); falschen P3871-Qualifikator nach Prüfung ersetzen, nicht zusätzlich ergänzen'
                if statement_url := _statement_url(matching[0]):
                    detail += f'; Aussage: {statement_url}'
            if prop_id == 'P625' and len(actual) == 1:
                comparison = _coordinate_comparison(actual[0], expected)
                if comparison is not None:
                    detail += f'; Abstand={comparison[0]:.2f} m; Toleranz={comparison[1]:.2f} m'
            conflicts.append((prop_id, detail))
    if conflicts:
        reason = '; '.join(detail for _, detail in conflicts) + f'; vorhandene Aussage manuell prüfen ({matching[0].get("id", "ohne ID")})'
        # References apply to the whole statement, including its conflicting side.
        # Only a missing distance can be added independently at a verified mouth.
        independent = [item for item in missing if item[0] == 'P2148']
        if prop in {'P974', 'P885'} and junction_verified and independent and {key for key, _ in conflicts} == {'P3871'}:
            return 'ready', 'Teilergänzung: nur P2148; Quellen zurückgehalten; ' + reason, independent, []
        return 'review', reason, [], []
    sources = []
    reference_edits = []
    for reference in references:
        reference_groups = [group.get('snaks', {}) for group in matching[0].get('references', [])]
        if prop in {'P200', 'P201'} and any(
                _waterbody_flow_source_present(snaks, reference) for snaks in reference_groups):
            continue
        candidates = (_reference_edits(snaks, reference) for snaks in reference_groups)
        edits = min((candidate for candidate in candidates if candidate is not None),
                    key=len, default=None)
        if edits is None:
            sources.append(reference)
        else:
            reference_edits.extend(edits)
    reference_note = '; '.join(reference_edits)
    if reference_note and (statement_url := _statement_url(matching[0])):
        reference_note += f'; Aussage: {statement_url}'
    if missing or sources:
        reason = 'Vorhandene Aussage ergänzen: ' + ', '.join(
            [prop for prop, _, _ in missing] + (['Quellen'] if sources else []))
        if reference_note:
            reason += '; ' + reference_note
        return 'ready', reason, missing, sources
    if reference_note:
        return 'review', reference_note, [], []
    return 'existing', 'Aussage, Qualifikatoren und Quellen vorhanden', [], []


def _osm_identity_export(name, qid, ids, kind, entities, retrieved):
    prop = OSM_RELATION_ID if kind == 'relation' else OSM_WAY_ID
    label = 'OSM-Relation' if kind == 'relation' else 'OSM-Weg'
    status, reason = 'ready', f'{label} fehlt'
    if len(ids) != 1 or any(type(ident) is not int or ident <= 0 for ident in ids):
        status, reason = 'review', f'Keine eindeutige gültige Kennung für {label}'
    elif not _usable_entity(entities, qid):
        status, reason = 'review', 'Wikidata-Objekt für OSM-Abgleich nicht prüfbar'
    else:
        target = str(next(iter(ids)))
        claims = entities[qid]['claims']
        statements = claims.get(prop, [])
        if kind == 'way' and claims.get(OSM_RELATION_ID):
            status, reason = 'review', 'Wikidata enthält eine Relationsangabe (P402). OSM-Relation prüfen.'
        elif statements:
            if all(_value(claim.get('mainsnak', {})) == target
                   and claim.get('rank') in {'normal', 'preferred'} for claim in statements):
                status, reason = 'existing', f'{label} bereits vorhanden'
            else:
                status, reason = 'review', f'Abweichende, unbekannte oder zurückgewiesene {prop}-Angabe'
    row = dict(name=name, qid=qid, direction=f'{qid} {prop} ← OSM {sorted(ids)}',
               property=prop, status=status, reason=reason)
    if status != 'ready':
        return [], row

    url = f'https://www.openstreetmap.org/{kind}/{target}'
    reference = {'stated_in': {'property': 'P248', 'value': OPENSTREETMAP},
                 'reference_urls': [{'property': 'P854', 'value': url}],
                 'retrieved': {'property': 'P813', 'value': retrieved}}
    row.update(osm={'object_type': kind, 'osm_id': int(target), 'url': url},
               added_references=[reference])
    return _quickstatements_source_lines([qid, prop, _quickstatements_value(target)], [reference]), row


def build_relation_export(model, entities, retrieved=None):
    """Export known OSM identities, with a single-way fallback for standing waters."""
    retrieved = source_date(retrieved) or date.today().isoformat()
    candidates = {qid: ('relation', ids) for qid, ids in relation_candidates(model).items()}
    qid = model.wikidata_id
    if getattr(model, 'entity_kind', None) == 'waterbody' and qid not in candidates:
        ways = {record['osm_id'] for record in model.metadata.get('osm_objects', [])
                if record['object_type'] == 'way' and 'main' in record.get('roles', [])}
        if ways:
            candidates[qid] = ('way', ways)
    lines, rows = [], []
    for qid, (kind, ids) in candidates.items():
        if isinstance(qid, str) and QID.fullmatch(qid):
            additions, row = _osm_identity_export(model.name, qid, ids, kind, entities, retrieved)
            lines.extend(additions)
            rows.append(row)
    return lines, rows


def _usable_entity(entities, qid):
    entity = entities.get(qid)
    return (isinstance(entity, dict) and entity.get('id') == qid and isinstance(entity.get('claims'), dict)
            and 'missing' not in entity and 'redirect' not in entity)


def _connection_review(model, branch, property_id, qids, reason):
    osm = osm_identity(branch)
    name = branch.label or f'OSM {osm["object_type"]}/{osm["osm_id"]}'
    role = {'P885': 'Quellgewässer von', 'P201': 'Abfluss von'}.get(property_id, 'Zufluss zu')
    relationship = f'{role} {model.name}'
    return dict(name=f'{name} – {relationship}', qid=', '.join(sorted(qids)),
                direction=f'{relationship} ({model.wikidata_id}, {property_id})',
                property=property_id, status='review', reason=reason, osm=osm,
                confluence_url=osm['confluence_url'])


def _missing_connection_identity(model, branch, property_id, qids):
    reason = ('Für dieses Gewässer ist im OSM-Modell kein Wikidata-Item verknüpft. '
              'Prüfe, ob es bereits ein passendes Item gibt.' if not qids else
              'Die Wikidata-Zuordnung dieses Gewässers ist nicht eindeutig. '
              'Prüfe die angegebenen Q-IDs am verlinkten OSM-Objekt.')
    return _connection_review(model, branch, property_id, qids, reason)


def _waterbody_flow_export(name, lake, river, prop, area, entities, origin, diagram_retrieved, osm_retrieved):
    row = dict(name=name, qid=river, direction=f'{lake} {prop} {river}', property=prop, status='review')
    if lake == river or not all(_usable_entity(entities, qid) for qid in (lake, river)):
        row['reason'] = 'Selbstverknüpfung oder Wikidata-Objekt nicht prüfbar'
        return [], row

    refs = [{'reference_urls': [{'property': 'P854', 'value': f'{origin}#wikidata={river}'}],
             'retrieved': {'property': 'P813', 'value': diagram_retrieved}}]
    if area:
        kind, ident = area
        refs.append({'stated_in': {'property': 'P248', 'value': OPENSTREETMAP},
                     f'osm_{kind}_id': {'property': OSM_RELATION_ID if kind == 'relation' else OSM_WAY_ID,
                                        'value': str(ident)},
                     'retrieved': {'property': 'P813', 'value': osm_retrieved}})
    status, reason, _, sources = _existing(entities[lake], prop, river, [], refs)
    if not area:
        reason += '. OSM-Kennung der Wasserfläche ist nicht eindeutig.'
        if status == 'existing':
            status = 'review'
    row.update(status=status, reason=reason, references=refs, added_references=sources)
    return (_quickstatements_source_lines([lake, prop, river], sources) if status == 'ready' else []), row


def _waterbody_area(candidates):
    for kind in ('relation', 'way'):
        ids = candidates.get(kind, set())
        if ids:
            if len(ids) == 1 and type(ident := next(iter(ids))) is int and ident > 0:
                return kind, ident
            break
    return None


def build_waterbody_export(model, entities, *, diagram_retrieved=None, osm_retrieved=None, site_url=DEFAULT_SITE_URL):
    main = model.wikidata_id
    if not isinstance(main, str) or not QID.fullmatch(main):
        raise ValueError('Stehendes Gewässer benötigt eine gültige Wikidata-ID')
    origin = _site_url(site_url)
    if any(char in origin for char in ('|','\n','\r')):
        raise ValueError('Site URL enthält ungültige QuickStatements-Zeichen')
    diagram_retrieved = source_date(diagram_retrieved) or date.today().isoformat()
    osm_retrieved = source_date(osm_retrieved) or date.today().isoformat()
    lines, rows = build_relation_export(model, entities, osm_retrieved)
    rows.extend(model.import_review_rows)
    body_urls = [f'https://www.openstreetmap.org/{r["object_type"]}/{r["osm_id"]}'
                 for r in model.metadata.get('osm_objects', []) if 'main' in r.get('roles', [])]
    body_candidates = defaultdict(set)
    for record in model.metadata.get('osm_objects', []):
        if 'main' in record.get('roles', []):
            body_candidates[record['object_type']].add(record['osm_id'])
    area = _waterbody_area(body_candidates)
    connections = [(branch, 'P200') for branch in model.branches]
    connections.extend((branch, 'P201') for branch in getattr(model, 'outflows', ()))
    for branch, flow_property in connections:
        ids = _existing_wikidata_ids(model, branch)
        if len(ids) != 1 or not all(QID.fullmatch(q) for q in ids):
            rows.append(_missing_connection_identity(model, branch, flow_property, ids))
            continue
        qid = next(iter(ids))
        flow_lines, flow_row = _waterbody_flow_export(
            branch.label, main, qid, flow_property, area, entities, origin, diagram_retrieved, osm_retrieved)
        lines.extend(flow_lines)
        rows.append(flow_row)
        if flow_property == 'P201' or qid == main or not all(_usable_entity(entities, q) for q in (main, qid)):
            continue
        refs = [{'reference_urls':[{'property':'P854','value':f'{origin}#wikidata={main}'}],
                 'retrieved':{'property':'P813','value':diagram_retrieved}},
                {'stated_in':{'property':'P248','value':'Q936'},
                 'reference_urls':[{'property':'P854','value':u} for u in body_urls],
                 'retrieved':{'property':'P813','value':osm_retrieved}}]
        if branch.junction_node_id is not None:
            refs[1]['osm_node_id']={'property':'P11693','value':str(branch.junction_node_id)}
            refs[1]['reference_urls']=[]
        else:
            typ = 'relation' if branch.relation_id else 'way'
            ident = branch.relation_id or branch.way_id
            refs[1]['reference_urls'].append({'property':'P854','value':f'https://www.openstreetmap.org/{typ}/{ident}'})
        specs = []
        if branch.waterbody_terminal:
            coords = {'latitude':branch.junction_lat,'longitude':branch.junction_lon}
            if all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in coords.values()) and -90<=coords['latitude']<=90 and -180<=coords['longitude']<=180:
                specs.append((qid,'P403',main,[('P625',coords,None)]))
            else:
                rows.append(dict(name=branch.label,qid=qid,direction=f'{qid} P403 {main}',status='review',reason='Mündungskoordinaten nicht prüfbar'))
        else:
            rows.append(dict(name=branch.label,qid=qid,direction=f'{qid} P403 {main}',status='review',reason='Gewässer endet nicht nachweislich hier; durchfließenden Fluss nicht umhängen'))
        for subject, prop, target, qualifiers in specs:
            status, reason, additions, sources = _existing(entities[subject],prop,target,qualifiers,refs)
            rows.append(dict(name=branch.label,qid=qid,direction=f'{subject} {prop} {target}',property=prop,status=status,reason=reason,
                             qualifiers=qualifiers,references=refs,added_qualifiers=additions,added_references=sources))
            if status == 'ready':
                fields = [subject,prop,target]
                for key,value,unit in additions:
                    fields.extend([key,_quickstatements_value(value,unit)])
                lines.extend(_quickstatements_source_lines(fields, sources))
    return list(dict.fromkeys(lines)), rows


def _endpoint_elevations(model, node, *, spring=False):
    elevations = set()
    for record in model.metadata.get('osm_objects', []):
        if record.get('object_type') != 'node' or record.get('osm_id') != node:
            continue
        tags = record.get('tags', {})
        if spring and tags.get('natural') != 'spring':
            continue
        value = tags.get('ele', '')
        if isinstance(value, str) and re.fullmatch(r'[+-]?[0-9]+(?:[.,][0-9]+)?', value.strip()):
            amount = float(value.strip().replace(',', '.'))
            if math.isfinite(amount):
                elevations.add(amount)
    return elevations


def _endpoint_elevation_export(model, entity, retrieved, unsafe_main):
    lines, rows = [], []
    for prop, node, label in (
        ('P885', model.source_node_id, 'Quellhöhe'),
        ('P403', model.mouth_node_id, 'Mündungshöhe'),
    ):
        if type(node) is not int or node <= 0:
            continue
        elevations = _endpoint_elevations(model, node, spring=prop == 'P885')
        if not elevations:
            continue

        qid = model.wikidata_id
        reference = {'stated_in': {'property': 'P248', 'value': 'Q936'},
                     'osm_node_id': {'property': 'P11693', 'value': str(node)},
                     'retrieved': {'property': 'P813', 'value': retrieved}}
        claims = entity['claims'].get(prop, []) if entity else []
        target_value = _value(claims[0].get('mainsnak', {})) if len(claims) == 1 else None
        target = target_value.get('id') if isinstance(target_value, dict) else None
        receiver_id = getattr(model.mouth_receiver, 'wikidata_id', None) if prop == 'P403' else None
        problem = None
        if len(elevations) != 1:
            problem = 'Widersprüchliche Höhen am OSM-Knoten'
        elif (unsafe_main or len(model.main_path) < 2
              or node not in (model.main_path[0], model.main_path[-1])
              or model.source_node_id == model.mouth_node_id):
            problem = 'Endknoten oder Hauptlaufrichtung nicht eindeutig'
        elif not target or not QID.fullmatch(target) or target == qid:
            problem = f'Keine eindeutige bestehende Wikidata-Aussage {prop}'
        elif receiver_id and receiver_id != target:
            problem = 'Wikidata-Mündungsgewässer weicht vom OSM-Modell ab'
        qualifiers = [('P2044', next(iter(elevations)), 'Q11573')] if len(elevations) == 1 else []
        if problem:
            status, reason, additions, sources = 'review', problem, [], []
        else:
            status, reason, additions, sources = _existing(entity, prop, target, qualifiers, [reference])
        rows.append(dict(name=label, qid=qid, direction=f'{qid} {prop} {target or "–"}',
                         property=prop, status=status, reason=reason,
                         qualifiers=qualifiers, references=[reference],
                         added_qualifiers=additions, added_references=sources))
        if status == 'ready':
            fields = [qid, prop, target]
            for qualifier, value, unit in additions:
                fields.extend([qualifier, _quickstatements_value(value, unit, qualifier)])
            lines.extend(_quickstatements_source_lines(fields, sources))
    return lines, rows


def _waterbody_passages(model):
    """Match complete traversals to the exact OSM area record in the local model."""
    if getattr(model, 'entity_kind', None) == 'waterbody':
        return
    metadata = getattr(model, 'metadata', {})
    terminals = {(item.object_type, item.osm_id) for item in
                 (getattr(model, 'source_waterbody', None), getattr(model, 'mouth_receiver', None)) if item}
    bad_geometry = {(f.get('object_type'), f.get('osm_id')) for f in metadata.get('qa_findings', [])
                    if f.get('code') == 'standing_water_passage_leaves_water'}
    records = defaultdict(set)
    for record in metadata.get('osm_objects', []):
        tag = record.get('tags', {}).get('wikidata') or ''
        records[record.get('object_type'), record.get('osm_id')].update(
            part.strip() for part in tag.split(';') if part.strip())
    for passage in getattr(model, 'passages', ()):
        key = passage.object_type, passage.osm_id
        if (passage.kind not in {'lake', 'pond', 'reservoir', 'basin', 'water'}
                or passage.object_type not in {'way', 'relation'} or passage.osm_id <= 0
                or key in terminals or passage.upstream_km <= passage.downstream_km
                or passage.downstream_node_id == getattr(model, 'mouth_node_id', None)
                or passage.upstream_node_id == getattr(model, 'source_node_id', None)):
            continue
        yield passage, records[key], key in bad_geometry


def _waterbody_endpoints(model):
    if any(f.get('severity') == 'error' or f.get('code') in {'reversed_main_way', 'mixed_main_way_direction'}
           for f in getattr(model, 'metadata', {}).get('qa_findings', [])):
        return
    for field, prop in (('mouth_receiver', 'P200'), ('source_waterbody', 'P201')):
        area = getattr(model, field, None)
        if (area and area.kind in {'lake', 'pond', 'reservoir', 'basin', 'water'}
                and area.object_type in {'way', 'relation'} and type(area.osm_id) is int and area.osm_id > 0
                and QID.fullmatch(area.wikidata_id or '') and area.wikidata_id != model.wikidata_id):
            yield area, prop


def passage_identities(model):
    result = {qid for _, qids, bad_geometry in _waterbody_passages(model) if not bad_geometry
              for qid in qids if len(qids) == 1 and QID.fullmatch(qid)}
    result.update(area.wikidata_id for area, _ in _waterbody_endpoints(model))
    return result


def build_passage_export(model, entities, *, diagram_retrieved, osm_retrieved,
                         site_url=DEFAULT_SITE_URL):
    main = model.wikidata_id
    lines, rows = [], []
    seen_objects, exported = set(), set()
    identities_by_target = defaultdict(lambda: defaultdict(set))
    names = {}
    for passage, qids, bad_geometry in sorted(_waterbody_passages(model), key=lambda item: (
        item[0].object_type != 'relation', item[0].osm_id)):
        kind, ident = passage.object_type, passage.osm_id
        if (kind, ident) in seen_objects:
            continue
        seen_objects.add((kind, ident))
        osm = {'object_type': kind, 'osm_id': ident, 'url': f'https://www.openstreetmap.org/{kind}/{ident}'}
        target = next(iter(qids)) if len(qids) == 1 else ''
        row = dict(name=passage.label or f'OSM {kind}/{ident}', qid=', '.join(sorted(qids)),
                   direction=f'{main} P469 {target}'.rstrip(), property='P469', osm=osm, status='review')
        if not bad_geometry and QID.fullmatch(target) and target != main:
            identities_by_target[target][kind].add(ident)
            names.setdefault(target, row['name'])
        if bad_geometry:
            row['reason'] = 'Der erkannte Durchfluss verlässt die Wasserfläche. Geometrie prüfen.'
        elif not QID.fullmatch(target) or target == main:
            row['reason'] = 'Keine eindeutige Wikidata-ID für die durchflossene Wasserfläche.'
        elif not _usable_entity(entities, main) or not _usable_entity(entities, target):
            row['reason'] = 'Fluss oder Wasserfläche in Wikidata nicht eindeutig verfügbar.'
        elif target in exported:
            continue
        else:
            exported.add(target)
            references = [
                {'reference_urls': [{'property': 'P854', 'value': f'{_site_url(site_url)}#wikidata={main}'}],
                 'retrieved': {'property': 'P813', 'value': diagram_retrieved}},
                {'stated_in': {'property': 'P248', 'value': OPENSTREETMAP},
                 f'osm_{kind}_id': {'property': OSM_RELATION_ID if kind == 'relation' else OSM_WAY_ID,
                                    'value': str(ident)},
                 'retrieved': {'property': 'P813', 'value': osm_retrieved}},
            ]
            status, reason, _, sources = _existing(entities[main], 'P469', target, [], references)
            row.update(status=status, reason=reason, references=references, added_references=sources)
            if status == 'ready':
                lines.extend(_quickstatements_source_lines([main, 'P469', target], sources))
        rows.append(row)
    origin = _site_url(site_url)
    connections = {}
    for target, candidates in identities_by_target.items():
        kind = 'relation' if candidates.get('relation') else 'way'
        additions, row = _osm_identity_export(names[target], target, candidates[kind], kind,
                                              entities, osm_retrieved)
        lines.extend(additions)
        rows.append(row)
        if target in exported:
            for prop in ('P200', 'P201'):
                connections[target, prop] = names[target], _waterbody_area(candidates)
    for endpoint, prop in _waterbody_endpoints(model):
        connections.setdefault((endpoint.wikidata_id, prop),
                               (endpoint.name or endpoint.wikidata_id, (endpoint.object_type, endpoint.osm_id)))
    for (target, prop), (name, area) in connections.items():
        flow_lines, flow_row = _waterbody_flow_export(
            name, target, main, prop, area, entities, origin, diagram_retrieved, osm_retrieved)
        lines.extend(flow_lines)
        rows.append(flow_row)
    return lines, rows


def build_export(model, entities, *, diagram_retrieved=None, osm_retrieved=None,
                 site_url=DEFAULT_SITE_URL, source_coordinates=None, _include_basins=True):
    """Return QS lines and review entries; never mutate claims or the model."""
    if getattr(model, "entity_kind", None) == "waterbody":
        lines, rows = build_waterbody_export(model, entities, diagram_retrieved=diagram_retrieved, osm_retrieved=osm_retrieved, site_url=site_url)
        if _include_basins:
            from .wikidata_basins import basin_export
            extra, review = basin_export([model], entities, source_date(diagram_retrieved) or date.today().isoformat())
            lines.extend(extra)
            rows.extend(review)
        return lines, rows
    diagram_retrieved = source_date(diagram_retrieved) or date.today().isoformat()
    osm_retrieved = source_date(osm_retrieved) or date.today().isoformat()
    origin = _site_url(site_url)
    if any(char in origin for char in ('|', '\n', '\r')):
        raise ValueError('Site URL enthält ungültige QuickStatements-Zeichen')
    main = model.wikidata_id
    if not isinstance(main, str) or not QID.fullmatch(main):
        raise ValueError('Hauptgewässer benötigt eine gültige Wikidata-ID')
    grouped = defaultdict(list)
    rows, lines = [], []
    for branch, receiver_property in _direct_connections(model, source_coordinates):
        ids = _connection_ids(model, branch)
        if len(ids) != 1 or any(not QID.fullmatch(qid) for qid in ids):
            rows.append(_missing_connection_identity(model, branch, receiver_property, ids))
        else:
            grouped[next(iter(ids))].append((branch, receiver_property))
    findings = model.metadata.get('qa_findings', [])
    unsafe_main = any(f.get('code') in {'reversed_main_way', 'mixed_main_way_direction'}
                      or f.get('severity') == 'error' for f in findings)
    elevation_lines, elevation_rows = _endpoint_elevation_export(
        model, entities[main] if _usable_entity(entities, main) else None, osm_retrieved, unsafe_main)
    lines.extend(elevation_lines)
    rows.extend(elevation_rows)
    for qid, connections in grouped.items():
        branch, receiver_property = connections[0]
        source = receiver_property == 'P885'
        branches = [item for item, _ in connections]
        problem = None
        if qid == main:
            problem = 'Selbstverknüpfung ausgeschlossen'
        elif any(prop != receiver_property for _, prop in connections):
            problem = 'Gewässer sowohl als Quellgewässer als auch als Nebenfluss erfasst'
        elif branch.junction_node_id not in model.main_path:
            problem = 'Anschluss liegt nicht auf dem Hauptlauf'
        elif source and (len(model.main_path) < 2
                         or branch.junction_node_id == model.mouth_node_id
                         or branch.junction_node_id not in (model.main_path[0], model.main_path[-1])):
            problem = 'Quellknoten liegt nicht am Ende des Hauptlaufs'
        elif len({b.junction_node_id for b in branches}) != 1:
            problem = 'Mehrere unterschiedliche Anschlüsse: manuell prüfen'
        elif any((b.side, b.junction_km, b.junction_lon, b.junction_lat) !=
                 (branch.side, branch.junction_km, branch.junction_lon, branch.junction_lat)
                 for b in branches):
            problem = 'Widersprüchliche Anschlussdaten'
        elif any(not isinstance(entities.get(item), dict)
                 or entities[item].get('missing') is not None
                 or entities[item].get('redirect') is not None
                 or entities[item].get('id') != item
                 or not isinstance(entities[item].get('claims'), dict) for item in (main, qid)):
            problem = 'Wikidata-Objekt fehlt, ist umgeleitet oder enthält keine prüfbaren Aussagen'
        if problem:
            rows.append(_connection_review(model, branch, receiver_property, {qid}, problem))
            continue
        node = branch.junction_node_id
        coordinates = {'latitude': branch.junction_lat, 'longitude': branch.junction_lon}
        valid_coords = all(not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) for v in coordinates.values())
        valid_coords = valid_coords and -90 <= coordinates['latitude'] <= 90 and -180 <= coordinates['longitude'] <= 180
        valid_km = (not isinstance(branch.junction_km, bool) and isinstance(branch.junction_km, (int, float)) and math.isfinite(branch.junction_km)
                    and 0 <= branch.junction_km <= model.main_length_km)
        references = [
            {'reference_urls': [{'property': 'P854', 'value': f'{origin}#wikidata={main}'}],
             'retrieved': {'property': 'P813', 'value': diagram_retrieved}},
            {'stated_in': {'property': 'P248', 'value': 'Q936'},
             'osm_node_id': {'property': 'P11693', 'value': str(node)},
             'retrieved': {'property': 'P813', 'value': osm_retrieved}},
        ]
        # Stationing belongs to the receiving river's P974 or P885 statement.
        bank = orographic_side(model, branch)
        metric_problem = (
            'Hauptlauf-/Richtungs-QA: Kilometer und Seite prüfen' if unsafe_main or branch.qa_flags else
            'Seite oder Hauptlaufrichtung unbekannt' if bank is None else
            'Ungültige Hauptlauf-Entfernung' if not valid_km else None)
        node_problem = ('Verbindungsnode/Koordinaten fehlen oder sind ungültig'
                        if (not source and not valid_coords) or isinstance(node, bool)
                        or not isinstance(node, int) or node <= 0 else None)
        metric_qualifiers = []
        if not metric_problem:
            metric_qualifiers += [('P2148', round(branch.junction_km, 2), 'Q828224'),
                           ('P3871', SIDE_ITEMS[bank], None)]
        if source:
            for claim in entities[main]['claims'].get('P974', []):
                if _equal(_value(claim.get('mainsnak', {})), qid):
                    reason = 'Vorhandenes P974 für dieses Quellgewässer prüfen'
                    if statement_url := _statement_url(claim):
                        reason += f'; Aussage: {statement_url}'
                    rows.append(dict(name=branch.label, qid=qid, direction=f'{main} P974 {qid}',
                                     property='P974', status='review', reason=reason))
        mouth_qualifiers = [('P625', coordinates, None)] if valid_coords else []
        specs = [(main, receiver_property, qid, node_problem or (None if source else metric_problem)),
                 (qid, 'P403', main, node_problem)]
        for subject, prop, target, blocked in specs:
            if prop == receiver_property and not blocked and entities[qid]['claims'].get('P403'):
                mouth_status, mouth_reason, _, _ = _existing(
                    entities[qid], 'P403', main, mouth_qualifiers, [])
                if mouth_status == 'review':
                    blocked = 'Mündungsabgleich der Gegenrichtung: ' + mouth_reason
            qualifiers = (mouth_qualifiers +
                          [item for item in metric_qualifiers if item[0] != 'P2148']
                          if prop == 'P403' else metric_qualifiers)
            if blocked:
                status, reason, additions, sources = 'review', blocked, [], []
            else:
                status, reason, additions, sources = _existing(
                    entities[subject], prop, target, qualifiers, references,
                        junction_verified=valid_coords and _verified_mouth(entities[qid], main, coordinates))
            row = dict(name=branch.label, qid=qid, direction=f'{subject} {prop} {target}',
                       status=status, reason=reason, qualifiers=qualifiers,
                       references=references, added_qualifiers=additions,
                       added_references=sources)
            row['confluence_url'] = f'https://www.openstreetmap.org/node/{node}'
            warnings = []
            if metric_problem and (prop == 'P403' or source):
                warnings.append(metric_problem)
                if prop == 'P403':
                    warnings.append('P3871 nicht exportiert')
            if source and not valid_coords and prop == 'P403':
                warnings.append('Quellknoten ohne prüfbare GeoJSON-Koordinaten; P625 nicht exportiert')
            if warnings:
                row['warning'] = '; '.join(warnings)
            rows.append(row)
            if status == 'ready':
                fields = [subject, prop, target]
                for qualifier, value, unit in additions:
                    fields.extend([qualifier, _quickstatements_value(value, unit, qualifier)])
                lines.extend(_quickstatements_source_lines(fields, sources))
            if (prop == 'P403' and not source and status in {'ready', 'existing'}
                    and not unsafe_main and not branch.qa_flags
                    and branch.waterway_type in {None, 'river', 'stream'}):
                # If an existing P974 conflicts with our side, don't describe a
                # particular bank, even if the mouth itself is unambiguous.
                desc_bank = bank
                if bank and _existing(entities[main], 'P974', qid,
                                      [('P3871', SIDE_ITEMS[bank], None)], [])[0] == 'review':
                    desc_bank = None
                proposed = tributary_descriptions(model.name, entities[main], desc_bank)
                for lang, description in missing_descriptions(entities[qid], proposed).items():
                    field = f'D{lang}'
                    lines.append(f'{qid}|{field}|{json.dumps(description, ensure_ascii=False)}')
                    rows.append(dict(name=branch.label, qid=qid,
                                     direction=f'{qid} {field}', property=field,
                                     status='ready', reason=description))
    relation_lines, relation_rows = build_relation_export(model, entities, osm_retrieved)
    passage_lines, passage_rows = build_passage_export(
        model, entities, diagram_retrieved=diagram_retrieved, osm_retrieved=osm_retrieved, site_url=origin)
    lines.extend(passage_lines)
    rows.extend(passage_rows)
    if _include_basins:
        from .wikidata_basins import basin_export
        basin_lines, basin_rows = basin_export([model], entities, diagram_retrieved)
        lines.extend(basin_lines)
        rows.extend(basin_rows)
    return list(dict.fromkeys([*lines,*relation_lines])), [*rows,*relation_rows]


def recursive_models(root, root_path, dist, protected_paths=(), *, source_coordinates=None):
    """Walk locally available tributaries and source branches."""
    dist = Path(dist).resolve()
    manifest_path = dist / 'manifest.json'
    entries = json.loads(manifest_path.read_text(encoding='utf-8')).get('rivers', []) if manifest_path.is_file() else []
    if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
        raise ValueError('Ungültige Gewässerliste im Manifest')
    lookup = defaultdict(list)
    for entry in entries:
        if entry.get('entity_kind') == 'waterbody':
            continue
        identity = entry.get('river_id') or entry.get('wikidata_id')
        if identity:
            lookup[identity].append(entry)
    protected = {Path(path).resolve() for path in protected_paths}
    queue = deque([(root, Path(root_path).resolve())])
    visited = {root.wikidata_id}
    inputs, models, rows = set(), [], []
    while queue:
        model, path = queue.popleft()
        inputs.add(path)
        models.append(model)
        if source_coordinates is not None:
            source_coordinates[model.wikidata_id] = _source_coordinates(
                model, path, dist=dist, protected_paths=protected)
        for branch, property_id in _direct_connections(model):
            ids = _connection_ids(model, branch)
            if len(ids) > 1 or any(not QID.fullmatch(qid) for qid in ids):
                continue  # existing export produces the identity review entry
            identity = next(iter(ids), None) or branch.river_id or (
                f'R{branch.relation_id}' if branch.relation_id is not None else f'W{branch.way_id}')
            if identity in visited:
                continue
            visited.add(identity)
            reason = None
            matches = lookup.get(identity, [])
            if len(matches) > 1:
                reason = 'Mehrdeutiger Katalogeintrag; Rekursion nicht fortgesetzt'
            else:
                artifact = (matches[0].get('artifacts', {}).get('river_json') if matches else None)
                child_path = (dist / (artifact or f'rivers/{identity}/river.json')).resolve()
                if not child_path.is_relative_to(dist):
                    reason = 'River-JSON liegt außerhalb des Build-Verzeichnisses'
                elif child_path in protected:
                    raise ValueError('Eine Ausgabedatei ist zugleich ein rekursiv gelesenes River-JSON')
                elif child_path in inputs:
                    continue
                elif not child_path.is_file():
                    reason = f'River-JSON fehlt: {child_path}; Rekursion nicht fortgesetzt'
                else:
                    try:
                        child = load_river_model_file(child_path)
                        if child.wikidata_id != identity:
                            reason = f'River-JSON-Kennung {child.wikidata_id} passt nicht zu {identity}'
                        else:
                            queue.append((child, child_path))
                    except (ValueError, OSError, KeyError, TypeError) as error:
                        reason = f'River-JSON nicht lesbar: {child_path}: {error}'
            if reason:
                row = _connection_review(model, branch, property_id, {identity}, reason)
                rows.append({**row, 'direction': 'Rekursion'})
    return models, rows


def export_models(models, entities, *, source_coordinates=None, **options):
    receivers = defaultdict(set)
    for model in models:
        if not isinstance(model.wikidata_id, str) or not QID.fullmatch(model.wikidata_id):
            continue
        terminal_ids = identities(model) if getattr(model, 'entity_kind', None) != 'waterbody' else {b.wikidata_id for b in model.branches if b.waterbody_terminal and b.wikidata_id}
        for qid in terminal_ids:
            receivers[qid].add(model.wikidata_id)
    ambiguous = {qid for qid, parents in receivers.items() if len(parents) > 1}
    lines, rows = [], []
    for model in models:
        if not isinstance(model.wikidata_id, str) or not QID.fullmatch(model.wikidata_id):
            rows.append(dict(name=model.name, qid=model.wikidata_id, direction='Rekursion',
                             status='review', reason='Keine Wikidata-ID für dieses aufnehmende Gewässer; dessen Nebenflüsse werden trotzdem weiter untersucht'))
            continue
        current_lines, current_rows = build_export(
            model, entities, _include_basins=False,
            source_coordinates=(source_coordinates or {}).get(model.wikidata_id), **options)
        for line in current_lines:
            subject, prop, target = line.split('|')[:3]
            if (prop in {'P403', 'Dde', 'Den'} and subject in ambiguous) or (prop in {'P974','P885'} and target in ambiguous):
                continue
            lines.append(line)
        for row in current_rows:
            if row['qid'] in ambiguous and row.get('property') not in {OSM_RELATION_ID, OSM_WAY_ID, 'P469', 'P200', 'P201'}:
                row = {**row, 'status': 'review',
                       'reason': 'Mehrere aufnehmende Gewässer in den lokalen Modellen: ' + ', '.join(sorted(receivers[row['qid']]))}
            rows.append({**row, 'checked_model': model.name, 'checked_model_qid': model.wikidata_id})
    from .wikidata_basins import basin_export
    basin_lines, basin_rows = basin_export(models, entities, source_date(options.get('diagram_retrieved')) or date.today().isoformat())
    return list(dict.fromkeys([*lines, *basin_lines])), [*rows, *basin_rows]


def _review_missing_osm_tags(rows):
    from .wikidata_relations import fetch_owners

    candidates = {'relation': defaultdict(list), 'way': defaultdict(list)}
    for row in rows:
        osm = row.get('osm') or {}
        kind, ident = osm.get('object_type'), osm.get('osm_id')
        if (row['qid'] or row.get('property') not in {'P974', 'P885', 'P200', 'P201'}
                or kind not in candidates or type(ident) is not int or ident <= 0):
            continue
        if kind == 'way' and osm['way_ids'] != [ident]:
            continue
        candidates[kind][str(ident)].append(row)

    matched = set()
    for kind, prop in (('relation', 'P402'), ('way', 'P10689')):
        grouped = candidates[kind]
        if not grouped:
            continue
        owners = fetch_owners(grouped, property_id=prop)
        for ident, matches in grouped.items():
            qids = sorted(owners.get(ident, ()))
            if qids:
                matched.add((kind, int(ident)))
            for row in matches:
                if not qids:
                    row['reason'] = f'Kein Wikidata-Treffer für {prop}={ident}. Prüfe, ob es bereits ein passendes Item gibt.'
                else:
                    row['qid'] = ', '.join(qids)
                    if len(qids) == 1:
                        row['reason'] = (f'Wikidata-Treffer über {prop}={ident}. Prüfe das Item und ergänze '
                                         f'bei Übereinstimmung wikidata={qids[0]} am verlinkten OSM-Objekt.')
                    else:
                        row['reason'] = f'Mehrere Wikidata-Treffer für {prop}={ident}. Zuordnung manuell prüfen.'

    return matched


def review_markdown(rows):
    def escape(value):
        return str(value).replace('|', '\\|').replace('\n', ' ')
    text = ['# Nebenfluss-Export: Prüfliste', '',
            'Kilometer: aus OSM berechnete Entfernung zur Mündung entlang des Hauptlaufs, keine amtliche Stationierung. Auf 0,001 km gerundet. Seite in Fließrichtung.', '',
            '| Gewässer | Wikidata | Aussage | Status | Grund / Sollwerte und Quellen |',
            '|---|---|---|---|---|']
    for row in rows:
        detail = row['reason']
        for prop, value, unit in row.get('qualifiers', []):
            detail += f'; {prop}={value}' + ({'Q11573': ' m', 'Q828224': ' km'}.get(unit, ''))
        if row.get('warning'):
            detail += '; ' + row['warning']
        osm = row.get('osm') or {}
        if osm.get('url'):
            detail += '; OSM: ' + osm['url']
        confluence_url = row.get('confluence_url') or osm.get('confluence_url')
        if confluence_url:
            label = 'Anschluss' if row.get('property') == 'P885' else 'Mündung'
            detail += f'; {label}: {confluence_url}'
        for ref in row.get('added_references', []):
            for key in ('stated_in', 'osm_node_id', 'osm_way_id', 'osm_relation_id'):
                if ref.get(key):
                    detail += f"; {ref[key]['property']}={ref[key]['value']}"
            for url in ref.get('reference_urls', []):
                detail += '; ' + url['value']
            detail += '; Datum=' + str(ref.get('retrieved', {}).get('value', 'nicht angegeben'))
        text.append('| ' + ' | '.join(escape(v) for v in (row['name'], row['qid'], row['direction'], row['status'], detail)) + ' |')
    return '\n'.join(text) + '\n'


def _existing_country_source(claim, relation_ids):
    for reference in claim.get('references', []):
        snaks = reference.get('snaks', {})
        if not any(_equal(_value(snak), 'Q936') for snak in snaks.get('P248', [])):
            continue
        if any(str(_value(snak)) in relation_ids for snak in snaks.get('P402', [])):
            return True
        for snak in snaks.get('P854', []):
            url = urlsplit(_value(snak) or '')
            if url.hostname in {'www.openstreetmap.org', 'openstreetmap.org'}:
                kind, _, ident = url.path.strip('/').partition('/')
                if kind == 'relation' and ident in relation_ids:
                    return True
    return False


def existing_tributary_countries(models, entities, *, osm_retrieved=None, maxlag=None):
    from .wikidata_basins import verified_confluence
    from .wikidata_import import _countries_at_confluences, _country_areas, _country_reference, _country_review_reason

    connections = defaultdict(dict)
    for model in models:
        for branch in model.branches:
            if branch.kind != 'tributary' or not verified_confluence(model, branch):
                continue
            ids = _connection_ids(model, branch)
            if len(ids) != 1:
                continue
            qid = next(iter(ids))
            if qid != model.wikidata_id and _usable_entity(entities, qid):
                connections[qid][(model.wikidata_id, branch.junction_node_id)] = branch

    branches = {qid: next(iter(matches.values())) for qid, matches in connections.items() if len(matches) == 1}
    areas = {qid: _country_areas(branch.junction_areas) for qid, branch in branches.items()}
    countries = _countries_at_confluences(areas, maxlag=maxlag)
    retrieved = source_date(osm_retrieved) or date.today().isoformat()
    lines, rows = [], []
    for qid, branch in branches.items():
        claims = entities[qid]['claims'].get('P17', [])
        osm = osm_identity(branch)
        if qid not in countries:
            if not claims:
                rows.append(dict(name=branch.label or osm['url'], qid=qid, property='P17', status='review',
                                 direction=f'{qid} P17', reason=_country_review_reason(areas[qid]), osm=osm))
            continue
        country, relation_ids = countries[qid]
        status, reason = 'ready', 'Staat (P17) fehlt'
        if claims:
            claim = claims[0]
            if (len(claims) != 1 or claim.get('rank') not in {'normal', 'preferred'}
                    or claim.get('qualifiers') or not _equal(_value(claim.get('mainsnak', {})), country)):
                status, reason = 'review', 'Vorhandene P17-Aussagen weichen ab oder sind mehrdeutig. Bitte prüfen.'
            elif _existing_country_source(claim, {str(ident) for ident in relation_ids}):
                status, reason = 'existing', 'Staat (P17) und OSM-Beleg vorhanden'
            else:
                reason = 'OSM-Beleg für vorhandenen Staat (P17) fehlt'
        if status == 'ready':
            reference = _country_reference(retrieved, min(relation_ids))
            lines.append('|'.join([qid, 'P17', country, *_quickstatements_reference(reference)]))
        osm = osm_identity(branch)
        rows.append(dict(name=branch.label or osm['url'], qid=qid, property='P17', status=status,
                         direction=f'{qid} P17 {country}', reason=reason, osm=osm))
    return lines, rows


def _new_tributary_export(model, confirmed, *, osm_retrieved, diagram_retrieved, site_url,
                          entities=None, dist=None, protected_paths=(), maxlag=None):
    from .wikidata_import import (
        _add_confirmed_tributary_countries, _confirm_missing_tributaries, build_import_proposal,
        proposal_to_quickstatements,
    )
    from .wikidata_new_metadata import RIVER_SOURCE, enrich_new_tributaries

    proposal = build_import_proposal(
        model, source_date(osm_retrieved) or date.today(),
        entities=entities,
        include_existing=False,
        site_url=_site_url(site_url),
        diagram_retrieved=source_date(diagram_retrieved) or date.today().isoformat(),
    )
    if confirmed:
        _confirm_missing_tributaries(proposal, set(confirmed))
        _add_confirmed_tributary_countries(proposal, maxlag=maxlag)
        enrich_new_tributaries(proposal, dist, protected_paths, _site_url(site_url),
                              source_date(diagram_retrieved) or date.today().isoformat())
    rows = []
    for entry in proposal['tributaries']:
        osm = entry['osm']
        key = f'{osm["object_type"]}/{osm["osm_id"]}'
        operation = next(op for op in entry['operations'] if op['action'] == 'create_item')
        check = entry['duplicate_check']
        ready = check['status'] == 'confirmed_missing' and operation['status'] == 'ready'
        if check['status'] == 'existing':
            reason = 'Vorhandene Wikidata-Items: ' + ', '.join(check['wikidata_candidates'])
        elif check['status'] == 'ambiguous':
            reason = 'OSM-Identität ist mehreren Zuflüssen im Modell zugeordnet'
        elif operation['status'] != 'ready':
            reasons = [warning['code'] for warning in proposal['warnings']
                       if warning.get('subject') == operation['temporary_id']]
            reasons = ['Kein eindeutiges name=* am OSM-Objekt' if reason == 'missing_label_for_new_item'
                       else reason for reason in reasons]
            reason = 'Anlage blockiert: ' + (', '.join(reasons) or 'Vorschlag nicht freigegeben')
        elif ready:
            reason = 'Geprüfte Neuanlage in QuickStatements enthalten'
            country = next((op["value"] for op in entry["operations"] if op.get("property") == "P17"), None)
            if country:
                reason += f' · Land an der Mündung (P17): {country}'
            elif entry.get('country_review_reason'):
                reason += ' · P17: ' + entry['country_review_reason']
            basin = next((op["value"] for op in entry["operations"] if op.get("property") == "P4614"), None)
            if basin:
                reason += f' · Einzugsgebiet (P4614): {basin}'
            elif entry.get('basin_review_reason'):
                reason += ' · P4614: ' + entry['basin_review_reason']
            metadata = {'P2043': 'Flusslänge', 'P2044': 'Quellhöhe', 'P3866': 'amtliche Gewässerkennzahl'}
            fields = []
            for added in entry['operations']:
                prop = added.get('property')
                qualifiers = {q['property']: q['value'] for q in added.get('qualifiers', [])}
                if prop in metadata:
                    fields.append(metadata[prop])
                elif prop == 'P625' and qualifiers.get('P518') == RIVER_SOURCE:
                    fields.append('Quellkoordinaten')
                elif prop == 'P403' and 'P2044' in qualifiers:
                    fields.append('Mündungshöhe')
            if fields:
                reason += ' · ' + ', '.join(fields)
        else:
            reason = f'Mit --confirm-missing vorschlagen oder einzeln mit --confirm-missing {key} auswählen'
        rows.append(dict(name=entry['name'] or key, qid=', '.join(check.get('wikidata_candidates', [])),
                         direction=f'Neues Item · Zufluss zu {model.name} · {key}', status='ready' if ready else 'review',
                         reason=reason, osm=osm, duplicate_check=check))
    return proposal_to_quickstatements(proposal).splitlines(), rows


def main(argv=None):
    from .wikidata_import import add_confirm_missing_argument

    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('qid', nargs='?', help='Wikidata-ID im lokalen Build, z. B. Q701512')
    inputs.add_argument('--river-json', type=Path)
    parser.add_argument('--recursive', action='store_true', help='Direkte Nebenflüsse rekursiv aus lokalen River-JSONs prüfen')
    parser.add_argument('--dist', type=Path, help='Build-Verzeichnis; Standard bei QID: BUILD_OUTPUT')
    parser.add_argument('--quickstatements', type=Path, help='Standard bei QID: <QID>-system.qs')
    parser.add_argument('--review', type=Path, help='Standard bei QID: <QID>-system-review.md')
    parser.add_argument('--review-json', type=Path, help='Zusätzliche maschinenlesbare Prüftabelle für die lokale Verwaltung')
    parser.add_argument('--diagram-retrieved', help='P813 für die Diagrammquelle (YYYY-MM-DD; Standard: Exportdatum)')
    parser.add_argument('--osm-retrieved', help='P813 für die OSM-Quelle (YYYY-MM-DD; Standard: Exportdatum)')
    parser.add_argument('--site-url', default=DEFAULT_SITE_URL)
    parser.add_argument('--maxlag', type=int)
    add_confirm_missing_argument(parser)
    args = parser.parse_args(argv)
    try:
        if args.qid:
            if not QID.fullmatch(args.qid):
                raise ValueError(f'Ungültige Wikidata-ID: {args.qid}')
            args.dist = export_site(args.dist)
            args.river_json = export_model_path(args.dist, args.qid)
            args.quickstatements = args.quickstatements or Path(f'{args.qid}-system.qs')
            args.review = args.review or Path(f'{args.qid}-system-review.md')
        else:
            if args.quickstatements is None or args.review is None:
                parser.error('--river-json benötigt --quickstatements und --review')
            if args.recursive and args.dist is None:
                raise ValueError('--recursive und --dist müssen gemeinsam angegeben werden')
            if args.dist is not None:
                args.dist = export_site(args.dist)
        if args.dist is not None and not args.dist.is_dir():
            raise ValueError(f'Build-Verzeichnis existiert nicht: {args.dist}')
        paths = [p.resolve() for p in (args.river_json, args.quickstatements, args.review, args.review_json) if p is not None]
        if len(set(paths)) != len(paths):
            raise ValueError('Eingabe und Ausgaben müssen unterschiedliche Dateien sein')
        if args.qid and (args.dist / 'manifest.json').resolve() in paths[1:]:
            raise ValueError('Ausgaben dürfen das Build-Manifest nicht überschreiben')
        source_date(args.diagram_retrieved)
        source_date(args.osm_retrieved)
        _site_url(args.site_url)
        model = load_import_model(args.river_json, args.dist, protected_paths=paths[1:])
        if args.qid and model.wikidata_id != args.qid:
            raise ValueError(f'River-JSON-Kennung {model.wikidata_id} passt nicht zu {args.qid}')
        if not args.qid and args.dist is not None and not args.recursive and getattr(model, "entity_kind", None) != "waterbody":
            raise ValueError("--recursive und --dist müssen für Fließgewässer gemeinsam angegeben werden")
        if not isinstance(model.wikidata_id, str) or not QID.fullmatch(model.wikidata_id):
            raise ValueError('Hauptgewässer benötigt eine gültige Wikidata-ID')
        models, traversal_rows = ([model], [])
        coordinates = {}
        if args.recursive:
            models, traversal_rows = recursive_models(model, args.river_json, args.dist,
                protected_paths=paths[1:], source_coordinates=coordinates)
        else:
            coordinates[model.wikidata_id] = _source_coordinates(
                model, args.river_json, dist=args.dist, protected_paths=paths[1:])
        qids = {qid for item in models for qid in identities(item) | passage_identities(item)}
        qids.update(item.wikidata_id for item in models
                    if isinstance(item.wikidata_id, str) and QID.fullmatch(item.wikidata_id))
        qids.update(qid for item in models for qid in relation_candidates(item) if isinstance(qid,str) and QID.fullmatch(qid))
        entities = fetch_entities(qids, maxlag=args.maxlag)
        options = dict(diagram_retrieved=args.diagram_retrieved,
                       osm_retrieved=args.osm_retrieved, site_url=args.site_url)
        if args.recursive:
            lines, rows = export_models(models, entities, source_coordinates=coordinates, **options)
            rows.extend(traversal_rows)
        else:
            lines, rows = build_export(model, entities, source_coordinates=coordinates[model.wikidata_id], **options)
        country_lines, country_rows = existing_tributary_countries(
            models, entities, osm_retrieved=args.osm_retrieved, maxlag=args.maxlag)
        lines.extend(country_lines)
        rows.extend(country_rows)
        matched_osm = _review_missing_osm_tags(rows)
        if args.confirm_missing and not _usable_entity(entities, model.wikidata_id):
            raise ValueError('Aufnehmendes Wikidata-Item für die Neuanlage nicht eindeutig verfügbar')
        new_lines, new_rows = _new_tributary_export(
            model, args.confirm_missing, entities=entities, dist=args.dist or _site_from_model_path(args.river_json),
            protected_paths=paths[1:], maxlag=args.maxlag, **options)
        lines.extend(new_lines)
        rows.extend(row for row in new_rows
                    if (row['osm']['object_type'], row['osm']['osm_id']) not in matched_osm
                    or row['duplicate_check']['status'] not in {'required', 'existing'})
        _write(args.quickstatements, '\n'.join(lines) + ('\n' if lines else ''))
        _write(args.review, review_markdown(rows))
        if args.review_json is not None:
            _write(args.review_json, json.dumps({'schema_version': 1, 'rows': rows}, ensure_ascii=False, indent=2) + '\n')
    except (ValueError, OSError) as exc:
        parser.exit(1, f'Fehler: {exc}\n')
    print(f'{len(models)} Gewässermodelle geprüft; {len(lines)} QuickStatements; {sum(row["status"] == "review" for row in rows)} Prüfhinweise. Prüfliste: {args.review}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
