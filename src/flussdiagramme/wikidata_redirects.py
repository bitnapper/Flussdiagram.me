"""Confirmed Wikidata identity aliases and explicit, review-only OSM tag proposals."""
import re

QID = re.compile(r'Q[1-9][0-9]*\Z')


def canonical(qid, redirects):
    if not isinstance(qid, str) or not QID.fullmatch(qid):
        return None
    seen = set()
    while qid in redirects:
        if qid in seen:
            return None
        seen.add(qid)
        qid = redirects[qid]
        if not isinstance(qid, str) or not QID.fullmatch(qid):
            return None
    return qid


def osm_replacements(records, redirects):
    proposals = []
    for record in records:
        kind, osm_id = record.get('object_type'), record.get('osm_id')
        value = record.get('value', record.get('tags', {}).get('wikidata'))
        if kind not in {'node', 'way', 'relation'} or type(osm_id) is not int or osm_id <= 0 or not isinstance(value, str):
            continue
        ids = [part.strip() for part in value.split(';')]
        targets = [canonical(qid, redirects) for qid in ids]
        if not targets or any(target is None for target in targets) or ids == targets:
            continue
        proposal = dict(object_type=kind, osm_id=osm_id, key='wikidata', old_value=value,
                        new_value=';'.join(dict.fromkeys(targets)),
                        url=f'https://www.openstreetmap.org/{kind}/{osm_id}')
        if proposal not in proposals:
            proposals.append(proposal)
    return proposals
