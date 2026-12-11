"""Read-only P402 review and source-backed QuickStatements export."""
import json
import re
from datetime import date
from pathlib import Path
from .wikidata_redirects import canonical, osm_replacements

import requests

RELATION = re.compile(r'relation/([1-9][0-9]*)')
FIELDS = ('river_id', 'name', 'wikidata_id', 'relation_ids', 'existing_values',
          'status', 'reason', 'code_owners', 'source_url', 'checked_at', 'action',
          'explanation', 'canonical_wikidata_id', 'wikidata_redirects', 'osm_replacements')


def targets(candidates, output):
    """Use exact candidate objects, checking identity against stored OSM tags."""
    result, models = [], {}
    root = Path(output).resolve()
    for c in candidates:
        rid = c['river_id']
        if not re.fullmatch(r'[QRW][1-9][0-9]*', rid):
            raise ValueError('Invalid river identity')
        ids = sorted({m.group(1) for key in c.get('osm_objects', [])
                      if isinstance(key, str) and (m := RELATION.fullmatch(key))})
        t = {**c, 'relation_ids':ids, 'relation_reason':''}
        if not ids:
            t['relation_reason'] = 'no_osm_relation'
        else:
            if rid not in models:
                path = root / 'rivers' / rid / 'river.json'
                if not path.resolve().is_relative_to(root):
                    raise ValueError('River path escapes build directory')
                try:
                    models[rid] = json.loads(path.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    models[rid] = None
            model = models[rid]
            if not isinstance(model, dict):
                t['relation_reason'] = 'osm_evidence_unavailable'
            else:
                records = model.get('metadata', {}).get('osm_objects', [])
                selected = [r for r in records if r.get('object_type') == 'relation'
                            and str(r.get('osm_id')) in ids]
                t['osm_wikidata_tags'] = [dict(object_type='relation', osm_id=r['osm_id'], value=r.get('tags', {}).get('wikidata', '')) for r in selected]
                if len(ids) != 1 or len(selected) != 1:
                    t['relation_reason'] = 'ambiguous_osm_relation'
                elif selected[0].get('tags', {}).get('wikidata') != c.get('wikidata_id'):
                    t['relation_reason'] = 'unconfirmed_osm_wikidata_link'
                elif c.get('reason') == 'conflicting_osm_wikidata_identity':
                    t['relation_reason'] = 'conflicting_osm_wikidata_identity'
        result.append(t)
    return result


def fetch_owners(ids, session=None, *, property_id="P402"):
    if property_id not in {"P402", "P10689"}:
        raise ValueError("Invalid OSM identity property")
    from .wikidata_gkz import QUERY, _read_json, QID
    session = session or requests.Session()
    result = {}
    ids = sorted(set(ids))
    if any(not re.fullmatch(r'[1-9][0-9]*', v) for v in ids):
        raise ValueError('Invalid OSM relation ID')
    for offset in range(0, len(ids), 50):
        batch = ids[offset:offset + 50]
        query = ('SELECT DISTINCT ?item ?code WHERE { VALUES ?code { ' +
                 ' '.join(json.dumps(v) for v in batch) +
                 f' }} ?item <http://www.wikidata.org/prop/{property_id}>/<http://www.wikidata.org/prop/statement/{property_id}> ?code . }}')
        data = _read_json(session, QUERY, {'query':query, 'format':'json'})
        bindings = data.get('results', {}).get('bindings')
        if not isinstance(bindings, list):
            raise ValueError('Incomplete Wikidata relation ownership response')
        for binding in bindings:
            code = binding.get('code', {}).get('value')
            item = binding.get('item', {}).get('value', '')
            qid = item.removeprefix('http://www.wikidata.org/entity/')
            if code not in batch or not item.startswith('http://www.wikidata.org/entity/') or not QID.fullmatch(qid):
                raise ValueError('Invalid Wikidata relation ownership binding')
            result.setdefault(code, set()).add(qid)
    return result


def review(targets, entities, owners, checked_at=None, *, redirects=None):
    from .wikidata_gkz import QID
    checked_at = checked_at or date.today().isoformat()
    redirects = redirects or {}
    assignments = {}
    for t in targets:
        qid = t.get('wikidata_id')
        if isinstance(qid, str) and QID.fullmatch(qid):
            for rid in t['relation_ids']:
                assignments.setdefault(rid, set()).add(qid)
    rows, lines, emitted = [], [], set()
    for t in targets:
        qid = t.get('wikidata_id') or ''
        ids = t['relation_ids']
        target = canonical(qid, redirects)
        related = {qid, *t.get('osm_wikidata_ids', [])}
        for rid in ids:
            related.update(assignments.get(rid, set()) | owners.get(rid, set()))
        related.update(part.strip() for record in t.get('osm_wikidata_tags', []) for part in record.get('value', '').split(';') if part.strip())
        changes = {item: canonical(item, redirects) for item in sorted(related, key=str)
                   if canonical(item, redirects) and canonical(item, redirects) != item}
        canonical_entity = entities.get(target, {})
        canonical_claims = canonical_entity.get('claims', {}).get('P402', []) if isinstance(canonical_entity.get('claims'), dict) else None
        redirect_warning = (len(ids) == 1 and changes and target
            and t['relation_reason'] in {'', 'conflicting_osm_wikidata_identity', 'unconfirmed_osm_wikidata_link'}
            and (t['relation_reason'] != 'unconfirmed_osm_wikidata_link'
                 or any(r.get('value', '').strip() for r in t.get('osm_wikidata_tags', [])))
            and {canonical(item, redirects) for item in related} == {target}
            and canonical_entity.get('id') == target and 'missing' not in canonical_entity and 'redirect' not in canonical_entity
            and isinstance(canonical_claims, list)
            and all(isinstance(c, dict) and c.get('rank') != 'deprecated'
                    and c.get('mainsnak', {}).get('snaktype') == 'value'
                    and c.get('mainsnak', {}).get('datavalue', {}).get('value') == ids[0] for c in canonical_claims))
        row = dict(river_id=t['river_id'], name=t.get('name', ''), wikidata_id=qid,
                   relation_ids=';'.join(ids), existing_values='', status='review',
                   reason=t['relation_reason'], code_owners=';'.join(sorted(set().union(*(owners.get(v, set()) for v in ids)))),
                   source_url=f'https://www.openstreetmap.org/relation/{ids[0]}' if len(ids) == 1 else '',
                   checked_at=checked_at, action='OSM-Relation und Wikidata-Identität prüfen; keine automatische Änderung.',
                   explanation='', canonical_wikidata_id=target or '',
                   wikidata_redirects=json.dumps(changes, ensure_ascii=False) if changes else '',
                   osm_replacements=json.dumps(osm_replacements(t.get('osm_wikidata_tags', []), redirects), ensure_ascii=False))
        entity = entities.get(qid, {})
        claims = entity.get('claims', {}).get('P402', []) if isinstance(entity.get('claims'), dict) else []
        if not isinstance(claims, list):
            raise ValueError(f'Invalid P402 statements for {qid}')
        values = [s.get('mainsnak', {}).get('datavalue', {}).get('value') for s in claims]
        row['existing_values'] = ';'.join(str(v) if v is not None else '<unknown/no value>' for v in values)
        if not QID.fullmatch(qid):
            row.update(status='no_wikidata', reason='no_valid_wikidata_identity')
        elif redirect_warning:
            row.update(status='warning', reason='wikidata_redirect',
                explanation='Bestätigte Wikidata-Weiterleitung: ' + '; '.join(f'{old} → {new}' for old, new in sorted(changes.items())) + '.')
            proposals = json.loads(row['osm_replacements'])
            row['action'] = ' '.join(f'OSM-Relation {p["osm_id"]}: wikidata={p["old_value"]} durch wikidata={p["new_value"]} ersetzen.' for p in proposals)
            row['action'] += ' OSM-Verweise auf die Weiterleitungsziele prüfen, lokale Gewässerdaten aktualisieren und danach erneut abgleichen; keine automatische P402-Ergänzung.'
        elif t['relation_reason']:
            if t['relation_reason'] == 'no_osm_relation':
                row.update(status='not_applicable', action='Keine OSM-Relation vorhanden; Ways werden nicht als P402 exportiert.')
        elif entity.get('id') != qid or 'missing' in entity or 'redirect' in entity or not isinstance(entity.get('claims'), dict):
            row.update(status='unavailable', reason='missing_redirected_or_incomplete_entity')
        elif len(assignments.get(ids[0], set())) > 1 or owners.get(ids[0], set()) - {qid}:
            row.update(status='conflict', reason='relation_assigned_to_other_item')
        elif claims:
            if all(v == ids[0] and s.get('rank') != 'deprecated' and s.get('mainsnak', {}).get('snaktype') == 'value'
                   for s, v in zip(claims, values)):
                row.update(status='existing', reason='same_relation_already_present', action='Relationsverknüpfung bereits vorhanden.')
            else:
                row.update(status='conflict', reason='different_unknown_or_deprecated_relation')
        elif (qid, ids[0]) in emitted:
            row.update(status='duplicate', reason='already_exported')
        else:
            row.update(status='ready', reason='confirmed_missing_relation', action='Vorbereitete P402-Ergänzung prüfen und importieren.')
            lines.append('|'.join([qid, 'P402', json.dumps(ids[0]), 'S854', json.dumps(row['source_url']),
                                   'S813', f'+{checked_at}T00:00:00Z/11']))
            emitted.add((qid, ids[0]))
        rows.append(row)
    return rows, '\n'.join(lines) + ('\n' if lines else '')


def review_csv(rows):
    import csv
    import io
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer, fieldnames=FIELDS)
    writer.writeheader()
    for row in rows:
        writer.writerow({k:("'" + str(v) if str(v).lstrip().startswith(('=', '+', '-', '@')) else v)
                         for k, v in row.items()})
    return buffer.getvalue()
