"""Look up newly exported items and prepare a local OsmChange for review."""
from collections import Counter
import re
from xml.etree import ElementTree as ET

import requests

from .wikidata_gkz import fetch_entities
from .wikidata_import import OSM_RELATION_ID, OSM_WAY_ID
from .wikidata_relations import fetch_owners


PROPERTIES = {'relation': OSM_RELATION_ID, 'way': OSM_WAY_ID}
CREATED_ID = re.compile(r'LAST\|(P402|P10689)\|"([1-9][0-9]*)"(?:\||$)')
POSITIVE_ID = re.compile(r'[1-9][0-9]*')
OSM_API = 'https://api.openstreetmap.org/api/0.6/'
USER_AGENT = 'Flussdiagram.me (https://github.com/bitnapper/Flussdiagram.me)'


def created_osm_objects(statements):
    """Read the identity emitted on LAST in each CREATE block."""
    by_property = {prop: kind for kind, prop in PROPERTIES.items()}
    blocks = []
    for line in statements.split('\n'):
        if line.strip() == 'CREATE':
            blocks.append(set())
        elif blocks and (match := CREATED_ID.match(line)):
            prop, ident = match.groups()
            blocks[-1].add((by_property[prop], ident))
    if any(len(block) != 1 for block in blocks):
        raise ValueError('Ein CREATE-Block enthält keine eindeutige OSM-Kennung.')
    targets = [next(iter(block)) for block in blocks]
    if len(set(targets)) != len(targets):
        raise ValueError('Eine OSM-Kennung gehört zu mehreren CREATE-Blöcken.')
    return targets


def fetch_osm_objects(targets, session):
    objects = {}
    for kind in PROPERTIES:
        ids = [ident for item_kind, ident in targets if item_kind == kind]
        plural = kind + 's'
        for offset in range(0, len(ids), 50):
            batch = ids[offset:offset + 50]
            response = session.get(OSM_API + plural, params={plural: ','.join(batch)},
                                   headers={'User-Agent': USER_AGENT}, timeout=30)
            if response.status_code == 404:
                # A missing ID can fail the entire multi-fetch.
                for ident in batch:
                    response = session.get(f'{OSM_API}{kind}/{ident}',
                                           headers={'User-Agent': USER_AGENT}, timeout=30)
                    if response.status_code not in {404, 410}:
                        objects.update(osm_response(response, kind, [ident]))
            else:
                objects.update(osm_response(response, kind, batch))
    return objects


def osm_response(response, kind, ids):
    response.raise_for_status()
    try:
        root = ET.fromstring(response.content)
    except ET.ParseError as exc:
        raise ValueError('Ungültige XML-Antwort von OpenStreetMap.') from exc
    if root.tag != 'osm' or root.find('error') is not None:
        raise ValueError('Unvollständige Antwort von OpenStreetMap.')
    objects = {}
    for element in root.findall(kind):
        ident = element.get('id')
        if ident not in ids or (kind, ident) in objects or not POSITIVE_ID.fullmatch(element.get('version', '')):
            raise ValueError('Unerwartetes OSM-Objekt in der API-Antwort.')
        objects[kind, ident] = element
    return objects


def has_current_claim(entity, qid, prop, ident):
    return entity.get('id') == qid and 'missing' not in entity and 'redirect' not in entity and any(
        claim.get('rank') in {'normal', 'preferred'}
        and claim.get('mainsnak', {}).get('snaktype') == 'value'
        and claim.get('mainsnak', {}).get('datavalue', {}).get('value') == ident
        for claim in entity.get('claims', {}).get(prop, [])
    )


def prepare_osm_change(statements):
    targets = created_osm_objects(statements)
    with requests.Session() as session:
        owners = {}
        for kind, prop in PROPERTIES.items():
            ids = [ident for item_kind, ident in targets if item_kind == kind]
            if ids:
                owners[kind] = fetch_owners(ids, session=session, property_id=prop)
        matches = {target: sorted(owners[target[0]].get(target[1], ())) for target in targets}
        unique = {target: qids[0] for target, qids in matches.items() if len(qids) == 1}
        counts = Counter(unique.values())
        entities = fetch_entities(unique.values(), session=session, maxlag=5) if unique else {}
        verified = {target: qid for target, qid in unique.items()
                    if counts[qid] == 1 and has_current_claim(entities[qid], qid, PROPERTIES[target[0]], target[1])}
        objects = fetch_osm_objects(verified, session)

    root = ET.Element('osmChange', version='0.6', generator='Flussdiagram.me')
    modify = ET.SubElement(root, 'modify')
    rows = []
    for target, qids in matches.items():
        kind, ident = target
        element = objects.get(target)
        qid = verified.get(target)
        tags = [] if element is None else element.findall("tag[@k='wikidata']")
        if not qids:
            message = 'Noch kein Wikidata-Treffer. QuickStatements oder Indexierung können noch laufen.'
        elif qid is None:
            message = 'Wikidata-Zuordnung ist mehrdeutig oder nicht aktiv. Bitte prüfen.'
        elif element is None or element.get('visible') == 'false':
            message = 'OSM-Objekt ist nicht mehr verfügbar.'
        elif tags:
            old_values = ', '.join(tag.get('v') or '(leer)' for tag in tags)
            message = ('Bereits in OSM eingetragen.' if len(tags) == 1 and old_values == qid else
                       f'Vorhandenes wikidata-Tag in OSM: {old_values}. Bitte prüfen.')
        else:
            ET.SubElement(element, 'tag', k='wikidata', v=qid)
            modify.append(element)
            message = 'In der .osc-Datei enthalten.'
        rows.append(dict(object_type=kind, osm_id=ident, qids=qids, message=message))
    ET.indent(root)
    return dict(rows=rows, count=len(modify),
                osc=ET.tostring(root, encoding='unicode', xml_declaration=True) if len(modify) else None)
