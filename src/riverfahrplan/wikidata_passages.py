"""Durchflossene Gewässer für Wikidata P469 prüfen und fehlende Aussagen exportieren."""

import argparse
from collections import Counter
from datetime import date
import json
import math
from pathlib import Path

import requests

from .model_io import load_river_model_file
from .wikidata_gkz import QID, _write, fetch_entities
from .wikidata_import import _quickstatements_source_lines
from .wikidata_tributaries import _usable_entity, _value

WATER_KINDS = {'lake', 'reservoir', 'pond', 'basin', 'water'}
OSM_API = 'https://api.openstreetmap.org/api/0.6'
OSM = 'https://www.openstreetmap.org'


def fetch_water_ways(ids, session):
    ways = {}
    ordered = sorted(set(ids))
    for offset in range(0, len(ordered), 50):
        batch = ordered[offset:offset + 50]
        response = session.get(f'{OSM_API}/ways.json', params={'ways': ','.join(map(str, batch))},
                               headers={'User-Agent': 'osm-river-fahrplan/0.1 (https://flussdiagram.me)'}, timeout=30)
        response.raise_for_status()
        for way in response.json()['elements']:
            if way['type'] == 'way' and way.get('visible', True):
                ways[way['id']] = way
    return ways


def water_qid(way):
    value = way.get('tags', {}).get('wikidata', '')
    return value if QID.fullmatch(value) else None


def pressure_outlet_ids(model):
    return {obj['osm_id'] for obj in model.metadata.get('osm_objects', [])
            if obj.get('object_type') == 'way' and 'main' in obj.get('roles', [])
            and obj.get('tags', {}).get('waterway') == 'pressurised'}


def pressure_outlet(main, ways, candidates, outlet, next_node):
    matches = []
    for ident in candidates:
        way = ways.get(ident, {})
        tags = way.get('tags', {})
        if (way.get('nodes', [])[:2] == [outlet, next_node]
                and tags.get('wikidata') == main
                and tags.get('waterway') == 'pressurised'
                and tags.get('location') == 'underground'
                and tags.get('usage') == 'penstock'
                and type(way.get('version')) is int and way['version'] > 0):
            matches.append(ident)
    return matches[0] if len(matches) == 1 else None


def passage_evidence(model, passage, way, position, repeated, findings, outlet_way):
    if passage.object_type != 'way':
        return 'Uferknoten von Multipolygon-Relationen werden in diesem Export noch nicht geprüft'
    if way is None:
        return 'OSM-Gewässerumriss fehlt oder ist nicht mehr sichtbar'
    tags = way.get('tags', {})
    nodes = way.get('nodes', [])
    if len(nodes) < 4 or nodes[0] != nodes[-1] or tags.get('area') == 'no' or not (
            tags.get('natural') == 'water' or tags.get('landuse') == 'reservoir'):
        return 'OSM-Weg ist kein eindeutig geschlossener Gewässerumriss'
    if not water_qid(way):
        return 'Keine eindeutige Wikidata-ID am OSM-Gewässerumriss'
    inlet, outlet = passage.upstream_node_id, passage.downstream_node_id
    if inlet not in nodes or (outlet not in nodes and outlet_way is None):
        return 'Ein- oder Auslaufknoten fehlt am OSM-Gewässerumriss'
    lower, upper = position.get(outlet, -1), position.get(inlet, -1)
    if (inlet in repeated or outlet in repeated or not 0 < lower < upper < len(model.main_path) - 1
            or not (math.isfinite(passage.downstream_km) and math.isfinite(passage.upstream_km)
                    and 0 < passage.downstream_km < passage.upstream_km < model.main_length_km)
            or passage.matched_node_ids != model.main_path[lower:upper + 1]):
        return 'Kein eindeutig durchgehender Hauptlauf zwischen zwei inneren Anschlüssen'
    if any(f.get('severity') == 'error' or (
            f.get('code') == 'standing_water_passage_leaves_water'
            and f.get('object_type') == passage.object_type and f.get('osm_id') == passage.osm_id
    ) for f in findings):
        return 'Hauptlauf oder Gewässerdurchfluss hat einen widersprüchlichen QA-Befund'
    if not isinstance(way.get('version'), int) or way['version'] < 1:
        return 'Version des OSM-Belegs fehlt'
    return None


def build_passage_export(model, ways, entities, *, retrieved):
    counts = Counter(model.main_path)
    repeated = {node for node, count in counts.items() if count > 1}
    position = {node: index for index, node in enumerate(model.main_path)}
    findings = model.metadata.get('qa_findings', [])
    pressure_ids = pressure_outlet_ids(model)
    main = model.wikidata_id
    if not isinstance(main, str) or not QID.fullmatch(main):
        raise ValueError('Flussmodell benötigt eine Wikidata-ID')
    claims = entities[main]['claims'] if _usable_entity(entities, main) else {}
    existing = claims.get('P469', [])
    values = [_value(claim.get('mainsnak', {})) for claim in existing]
    mouths = [_value(claim.get('mainsnak', {})) for claim in claims.get('P403', [])
              if claim.get('rank') != 'deprecated']
    commands, rows = [], []
    for passage in model.passages:
        if passage.kind not in WATER_KINDS:
            continue
        way = ways.get(passage.osm_id) if passage.object_type == 'way' else None
        target = water_qid(way) if way is not None else None
        outlet_way = None
        outlet = passage.downstream_node_id
        downstream = position.get(outlet, 0)
        if way and downstream > 0 and outlet not in way.get('nodes', []):
            outlet_way = pressure_outlet(main, ways, pressure_ids, outlet, model.main_path[downstream - 1])
        reason = passage_evidence(model, passage, way, position, repeated, findings, outlet_way)
        status = 'review'
        sources = []
        matching = [claim for claim, value in zip(existing, values)
                    if target and isinstance(value, dict) and value.get('id') == target]
        if reason is None:
            if target == main or not all(_usable_entity(entities, qid) for qid in (main, target)):
                reason = 'Wikidata-Identität fehlt, ist umgeleitet oder verweist auf den Fluss selbst'
            else:
                if any(isinstance(value, dict) and value.get('id') == target for value in mouths):
                    reason = 'Wikidata führt das Gewässer als Mündung (P403)'
                elif any(not isinstance(value, dict) or not isinstance(value.get('id'), str)
                         or not QID.fullmatch(value['id']) for value in values):
                    reason = 'P469 enthält eine unbekannte oder ungültige Aussage'
                elif len(matching) == 1 and matching[0].get('rank') in {'normal', 'preferred'}:
                    status, reason = 'existing', 'Durchflossenes Gewässer bereits eingetragen'
                elif matching:
                    reason = 'P469 enthält doppelte oder verworfene Aussagen für dieses Gewässer'
                else:
                    status, reason = 'ready', 'P469 fehlt und der Hauptlauf durchquert den OSM-Umriss'
                    sources = [{
                        'stated_in': {'property': 'P248', 'value': 'Q936'},
                        'reference_urls': [{'property': 'P854',
                                            'value': f'{OSM}/way/{passage.osm_id}/history/{way["version"]}'}],
                        'retrieved': {'property': 'P813', 'value': retrieved},
                    }]
                    if outlet_way is not None:
                        reason = 'P469 fehlt; der Hauptlauf verlässt den Stausee über eine belegte Druckleitung'
                        sources[0]['reference_urls'].append({
                            'property': 'P854', 'value': f'{OSM}/way/{outlet_way}/history/{ways[outlet_way]["version"]}',
                        })
                    commands.extend(_quickstatements_source_lines([main, 'P469', target], sources))
        rows.append(dict(
            river_id=main, target_wikidata_id=target, property='P469',
            name=passage.label or f'OSM-{passage.object_type} {passage.osm_id}',
            status=status, reason=reason, references=sources,
            wikidata_p469_ranks=[claim.get('rank') for claim in matching],
            osm_objects=[f'{passage.object_type}/{passage.osm_id}']
            + ([f'way/{outlet_way}'] if outlet_way is not None else []),
            osm_node_ids=[passage.upstream_node_id, passage.downstream_node_id],
            upstream_km=passage.upstream_km, downstream_km=passage.downstream_km,
        ))
    return list(dict.fromkeys(commands)), rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('river_json', type=Path)
    parser.add_argument('--review-json', type=Path, required=True)
    parser.add_argument('--quickstatements', type=Path, required=True)
    args = parser.parse_args(argv)
    if len({p.resolve() for p in (args.river_json, args.review_json, args.quickstatements)}) != 3:
        parser.error('Eingabe und Ausgaben müssen unterschiedliche Dateien sein')
    try:
        model = load_river_model_file(args.river_json)
        if not isinstance(model.wikidata_id, str) or not QID.fullmatch(model.wikidata_id):
            raise ValueError('Flussmodell benötigt eine Wikidata-ID')
        with requests.Session() as session:
            water_ids = {p.osm_id for p in model.passages if p.object_type == 'way' and p.kind in WATER_KINDS}
            ways = fetch_water_ways(water_ids | pressure_outlet_ids(model), session)
            entities = fetch_entities({model.wikidata_id} | {qid for ident in water_ids
                                      if ident in ways and (qid := water_qid(ways[ident]))},
                                      session=session, maxlag=5)
        lines, rows = build_passage_export(model, ways, entities, retrieved=date.today().isoformat())
        _write(args.review_json, json.dumps({'schema_version': 1, 'rows': rows}, ensure_ascii=False, indent=2) + '\n')
        _write(args.quickstatements, '\n'.join(lines) + ('\n' if lines else ''))
    except (ValueError, OSError, requests.RequestException) as exc:
        parser.exit(1, f'Export fehlgeschlagen: {exc}\n')
    print(f'{len(rows)} Durchflüsse geprüft, {len(lines)} QuickStatements.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
