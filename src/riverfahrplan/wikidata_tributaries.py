"""Read-only Wikidata comparison and QuickStatements for direct tributaries."""
import argparse
from collections import defaultdict
from datetime import date
import math
from pathlib import Path

from .pipeline import load_river_model_file
from .web_assets import DEFAULT_SITE_URL, _site_url
from .wikidata_gkz import QID, _write, fetch_entities
from .wikidata_import import (SIDE_ITEMS, _existing_wikidata_ids,
                              _quickstatements_reference, _quickstatements_value)


def source_date(value):
    if value is None:
        return None
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value or parsed > date.today():
        raise ValueError('Quelldatum muss YYYY-MM-DD sein und darf nicht in der Zukunft liegen')
    return value


def identities(model):
    return {qid for branch in model.branches if branch.kind == 'tributary'
            for qid in _existing_wikidata_ids(model, branch) if QID.fullmatch(qid)}


def _value(snak):
    return snak.get('datavalue', {}).get('value') if snak.get('snaktype') == 'value' else None


def _equal(actual, expected, unit=None):
    if unit:
        try:
            amount = float(actual['amount'])
            actual_unit = actual['unit'].rsplit('/', 1)[-1]
            if actual_unit == 'Q11573':  # metre
                amount /= 1000
            elif actual_unit != unit:
                return False
            return math.isclose(amount, expected, abs_tol=0.0005, rel_tol=0)
        except (KeyError, TypeError, ValueError):
            return False
    if isinstance(expected, dict):
        return (isinstance(actual, dict) and actual.get('globe') == 'http://www.wikidata.org/entity/Q2'
                and all(isinstance(actual.get(key), (int, float))
                        and math.isclose(actual[key], expected[key], abs_tol=1e-7, rel_tol=0)
                        for key in ('latitude', 'longitude')))
    return isinstance(actual, dict) and actual.get('id') == expected


def _reference_present(claim, expected):
    """All source snaks must be in one group; any valid retrieval date suffices.

    A later export must not add the same source again just to change P813.
    """
    required = [(item['property'], item['value']) for item in
                [expected.get('stated_in'), expected.get('osm_node_id'),
                 *expected.get('reference_urls', [])] if item]
    for reference in claim.get('references', []):
        snaks = reference.get('snaks', {})
        if not all(any(_equal(_value(snak), value)
                       if prop == 'P248' else _value(snak) == value
                       for snak in snaks.get(prop, [])) for prop, value in required):
            continue
        for snak in snaks.get('P813', []):
            value = _value(snak)
            if not isinstance(value, dict) or value.get('precision') != 11:
                continue
            try:
                if value.get('calendarmodel') != 'http://www.wikidata.org/entity/Q1985727':
                    continue
                source_date(value['time'][1:11])
                return True
            except (ValueError, KeyError):
                continue
    return False


def _existing(entity, prop, target, qualifiers, references):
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
    for prop_id, expected, unit in qualifiers:
        values = existing.get(prop_id, [])
        if not values:
            missing.append((prop_id, expected, unit))
        elif len(values) != 1 or not _equal(_value(values[0]), expected, unit):
            return 'review', f'{prop_id} weicht ab; vorhandene Aussage manuell prüfen ({matching[0].get("id", "ohne ID")})', [], []
    sources = [reference for reference in references if not _reference_present(matching[0], reference)]
    if missing or sources:
        return 'ready', 'Vorhandene Aussage ergänzen: ' + ', '.join(
            [prop for prop, _, _ in missing] + (['Quellen'] if sources else [])), missing, sources
    return 'existing', 'Aussage, Qualifikatoren und Quellen vorhanden', [], []


def build_export(model, entities, *, diagram_retrieved=None, osm_retrieved=None,
                 site_url=DEFAULT_SITE_URL):
    """Return QS lines and review entries; never mutate claims or the model."""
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
    for branch in model.branches:
        if branch.kind != 'tributary':
            continue
        ids = _existing_wikidata_ids(model, branch)
        if len(ids) != 1 or any(not QID.fullmatch(qid) for qid in ids):
            rows.append(dict(name=branch.label, qid=', '.join(sorted(ids)), direction='–',
                             status='review', reason='Keine eindeutige gültige bestehende Wikidata-ID'))
        else:
            grouped[next(iter(ids))].append(branch)
    findings = model.metadata.get('qa_findings', [])
    unsafe_main = any(f.get('code') in {'reversed_main_way', 'mixed_main_way_direction'}
                      or f.get('severity') == 'error' for f in findings)
    for qid, branches in grouped.items():
        branch = branches[0]
        problem = None
        if qid == main:
            problem = 'Selbstverknüpfung ausgeschlossen'
        elif branch.junction_node_id not in model.main_path:
            problem = 'Anschluss liegt nicht auf dem Hauptlauf'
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
            rows.append(dict(name=branch.label, qid=qid, direction='–', status='review', reason=problem))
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
             'reference_urls': [{'property': 'P854', 'value': f'https://www.openstreetmap.org/node/{node}'}],
             'retrieved': {'property': 'P813', 'value': osm_retrieved}},
        ]
        # Both directions describe the same junction. P2148 always measures
        # distance to the RECEIVING main river's mouth, never tributary length.
        metric_problem = (
            'Hauptlauf-/Richtungs-QA: Kilometer und Seite prüfen' if unsafe_main or branch.qa_flags else
            'Seite unbekannt' if branch.side not in SIDE_ITEMS else
            'Ungültige Hauptlauf-Entfernung' if not valid_km else None)
        node_problem = ('Verbindungsnode/Koordinaten fehlen oder sind ungültig'
                        if not valid_coords or isinstance(node, bool)
                        or not isinstance(node, int) or node <= 0 else None)
        qualifiers = [('P625', coordinates, None)]
        if not metric_problem:
            qualifiers += [('P2148', round(branch.junction_km, 3), 'Q828224'),
                           ('P3871', SIDE_ITEMS[branch.side], None)]
        specs = [(main, 'P974', qid, node_problem or metric_problem),
                 (qid, 'P403', main, node_problem)]
        for subject, prop, target, blocked in specs:
            if blocked:
                status, reason, additions, sources = 'review', blocked, [], []
            else:
                status, reason, additions, sources = _existing(
                    entities[subject], prop, target, qualifiers, references)
            row = dict(name=branch.label, qid=qid, direction=f'{subject} {prop} {target}',
                       status=status, reason=reason, qualifiers=qualifiers,
                       references=references, added_qualifiers=additions,
                       added_references=sources)
            if metric_problem and prop == 'P403':
                row['warning'] = metric_problem + '; P2148/P3871 nicht exportiert'
            rows.append(row)
            if status == 'ready':
                fields = [subject, prop, target]
                for qualifier, value, unit in additions:
                    fields.extend([qualifier, _quickstatements_value(value, unit)])
                for index, reference in enumerate(sources):
                    reference_fields = _quickstatements_reference(reference)
                    if index:
                        reference_fields[0] = '!' + reference_fields[0]
                    fields.extend(reference_fields)
                lines.append('|'.join(fields))
    return lines, rows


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
            detail += f'; {prop}={value}' + (' km' if unit else '')
        if row.get('warning'):
            detail += '; ' + row['warning']
        for ref in row.get('references', []):
            for key in ('stated_in', 'osm_node_id'):
                if ref.get(key):
                    detail += f"; {ref[key]['property']}={ref[key]['value']}"
            for url in ref.get('reference_urls', []):
                detail += '; ' + url['value']
            detail += '; Datum=' + str(ref.get('retrieved', {}).get('value', 'nicht angegeben'))
        text.append('| ' + ' | '.join(escape(v) for v in (row['name'], row['qid'], row['direction'], row['status'], detail)) + ' |')
    return '\n'.join(text) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--river-json', required=True, type=Path)
    parser.add_argument('--quickstatements', required=True, type=Path)
    parser.add_argument('--review', required=True, type=Path)
    parser.add_argument('--diagram-retrieved', help='P813 für die Diagrammquelle (YYYY-MM-DD; Standard: Exportdatum)')
    parser.add_argument('--osm-retrieved', help='P813 für die OSM-Quelle (YYYY-MM-DD; Standard: Exportdatum)')
    parser.add_argument('--site-url', default=DEFAULT_SITE_URL)
    parser.add_argument('--maxlag', type=int)
    args = parser.parse_args(argv)
    try:
        paths = [p.resolve() for p in (args.river_json, args.quickstatements, args.review)]
        if len(set(paths)) != 3:
            raise ValueError('Eingabe und beide Ausgaben müssen unterschiedliche Dateien sein')
        source_date(args.diagram_retrieved)
        source_date(args.osm_retrieved)
        _site_url(args.site_url)
        model = load_river_model_file(args.river_json)
        if not isinstance(model.wikidata_id, str) or not QID.fullmatch(model.wikidata_id):
            raise ValueError('Hauptgewässer benötigt eine gültige Wikidata-ID')
        entities = fetch_entities(identities(model) | {model.wikidata_id}, maxlag=args.maxlag)
        lines, rows = build_export(model, entities, diagram_retrieved=args.diagram_retrieved,
                                  osm_retrieved=args.osm_retrieved, site_url=args.site_url)
        _write(args.quickstatements, '\n'.join(lines) + ('\n' if lines else ''))
        _write(args.review, review_markdown(rows))
    except (ValueError, OSError) as exc:
        parser.exit(1, f'Fehler: {exc}\n')
    print(f'{len(lines)} QuickStatements; {sum(row["status"] == "review" for row in rows)} Prüfhinweise. Prüfliste: {args.review}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
