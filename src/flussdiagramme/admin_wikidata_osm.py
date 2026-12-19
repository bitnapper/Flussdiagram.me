"""Look up newly exported items and prepare a local OsmChange for review."""
from collections import Counter
import re
from xml.etree import ElementTree as ET

import requests

from .wikidata_gkz import API, QID, _read_json, fetch_entities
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


def search_osm_claims(targets, session):
    """Use Wikidata's separate search index for IDs absent from WDQS."""
    qids = set()
    for offset in range(0, len(targets), 12):
        terms = '|'.join(f'{PROPERTIES[kind]}={ident}' for kind, ident in targets[offset:offset + 12])
        params = dict(action='query', list='search', srnamespace=0, srprop='', srlimit=50,
                      srsearch='haswbstatement:' + terms, format='json', maxlag=5)
        while True:
            result = _read_json(session, API, params)
            hits = result.get('query', {}).get('search')
            if not isinstance(hits, list):
                raise ValueError('Unvollständige Wikidata-Suchantwort.')
            qids.update(hit['title'] for hit in hits if QID.fullmatch(hit.get('title', '')))
            continuation = result.get('continue')
            if not continuation:
                break
            next_offset = continuation.get('sroffset')
            if type(next_offset) is not int or next_offset <= params.get('sroffset', -1):
                raise ValueError('Ungültige Fortsetzung der Wikidata-Suche.')
            params.update(continuation)
    return qids


def prepare_osm_change(statements, qids=None):
    if qids is not None and (not isinstance(qids, list) or not 1 <= len(qids) <= 250
                            or any(not isinstance(qid, str) or not QID.fullmatch(qid) for qid in qids)):
        raise ValueError('Bitte 1 bis 250 Wikidata-QIDs im Format Q123 angeben.')
    targets = created_osm_objects(statements)
    with requests.Session() as session:
        matches = {target: set() for target in targets}
        if qids is None:
            for kind, prop in PROPERTIES.items():
                ids = [ident for item_kind, ident in targets if item_kind == kind]
                if ids:
                    owners = fetch_owners(ids, session=session, property_id=prop)
                    for ident in ids:
                        matches[kind, ident].update(owners.get(ident, ()))
            missing = [target for target, owners in matches.items() if not owners]
            candidates = search_osm_claims(missing, session)
        else:
            missing = targets
            candidates = set(qids)
        candidate_ids = candidates.union(*matches.values())
        entities = fetch_entities(candidate_ids, session=session, maxlag=5) if candidate_ids else {}
        for kind, ident in missing:
            matches[kind, ident].update(
                qid for qid in candidates if has_current_claim(entities[qid], qid, PROPERTIES[kind], ident)
            )
        unique = {target: next(iter(owners)) for target, owners in matches.items() if len(owners) == 1}
        counts = Counter(unique.values())
        verified = {target: qid for target, qid in unique.items()
                    if counts[qid] == 1 and has_current_claim(entities[qid], qid, PROPERTIES[target[0]], target[1])}
        objects = fetch_osm_objects(verified, session)

    root = ET.Element('osmChange', version='0.6', generator='Flussdiagram.me')
    modify = ET.SubElement(root, 'modify')
    rows = []
    for target, matched_qids in matches.items():
        kind, ident = target
        element = objects.get(target)
        qid = verified.get(target)
        tags = [] if element is None else element.findall("tag[@k='wikidata']")
        if not matched_qids:
            message = ('Keines der angegebenen Items hat diese aktive OSM-Kennung.' if qids is not None else
                       'In beiden Wikidata-Suchindizes fehlt ein Treffer. Bekannte QIDs kannst du direkt prüfen.')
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
        rows.append(dict(object_type=kind, osm_id=ident, qids=sorted(matched_qids), message=message))
    ET.indent(root)
    return dict(rows=rows, count=len(modify), unmatched_qids=sorted(set(qids or ()) - set().union(*matches.values())),
                osc=ET.tostring(root, encoding='unicode', xml_declaration=True) if len(modify) else None)
