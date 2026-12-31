"""Load standing-water inputs for the existing read-only Wikidata tools."""
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from .detail_io import read_json
from .model import RiverBranch, RiverModel


def load_import_model(path, dist=None, protected_paths=()):
    path = Path(path).resolve()
    data = read_json(path)
    if data.get('entity_kind') != 'waterbody':
        return RiverModel.from_dict(data)
    if 'ports' not in data.get('diagram', {}):
        raise ValueError('Wasserflächen-Anschlüsse fehlen; zuerst flussdiagramme-web-assets DIST --waterbody-diagrams ausführen')
    dist = Path(dist).resolve() if dist else path.parents[2]
    manifest = dist / 'manifest.json'
    entries = json.loads(manifest.read_text(encoding='utf-8')).get('rivers', []) if manifest.is_file() else []
    lookup = {}
    for entry in entries:
        identity = entry.get('river_id') or entry.get('wikidata_id')
        lookup.setdefault(identity, []).append(entry)
    model = SimpleNamespace(entity_kind='waterbody', wikidata_id=data.get('wikidata_id') or data['river_id'],
                            name=data['name'], metadata=deepcopy(data.get('metadata', {})), branches=[], outflows=[],
                            main_path=[], main_length_km=None, import_review_rows=[], import_input_paths={path})
    body_objects = {(r['object_type'], r['osm_id']) for r in model.metadata.get('osm_objects', [])}
    connected = {c['river_id'] for c in data.get('connections', [])}
    protected = {Path(p).resolve() for p in protected_paths}
    seen = set()
    for port in data['diagram']['ports']:
        identity = port['river_id']
        direction = port.get('direction')
        accepted = {'inflow': {'directed_boundary_crossing', 'mouth_receiver'},
                    'outflow': {'directed_boundary_crossing', 'source_waterbody'}}
        label = 'Abfluss' if direction == 'outflow' else 'Zufluss'
        if port.get('evidence') not in accepted.get(direction, ()):
            model.import_review_rows.append(dict(name=port.get('name') or identity, qid=identity, direction=label,
                                                 status='review', reason='Fließrichtung des Wasserflächen-Anschlusses nicht belegt'))
            continue
        branches = model.outflows if direction == 'outflow' else model.branches
        key = direction, identity
        matches = lookup.get(identity, [])
        if len(matches) > 1:
            raise ValueError(f'Mehrdeutiger Katalogeintrag: {identity}')
        relative = matches[0].get('artifacts', {}).get('river_json') if matches else None
        child_path = (dist / (relative or f'rivers/{identity}/river.json')).resolve()
        if not child_path.is_relative_to(dist) or child_path in protected:
            raise ValueError(f'Unsicherer/mit Ausgabe kollidierender Fluss-Artefaktpfad: {child_path}')
        try:
            child_data = read_json(child_path)
            child = RiverModel.from_dict(child_data)
            if child.wikidata_id != identity:
                raise ValueError('Flusskennung passt nicht zum Anschluss')
            if any(f.get('severity') == 'error' or f.get('code') in {'reversed_main_way','mixed_main_way_direction'}
                   for f in child.metadata.get('qa_findings', [])):
                raise ValueError('Hauptlauf-/Richtungs-QA des Zuflusses')
        except (OSError, ValueError, TypeError, KeyError) as error:
            model.import_review_rows.append(dict(name=port.get('name') or identity, qid=identity, direction=label,
                                                 status='review', reason=f'Zuflussmodell nicht prüfbar: {error}'))
            continue
        model.import_input_paths.add(child_path)
        if identity not in connected:
            raise ValueError(f'Anschluss {identity} fehlt in der Wasserflächen-Verbindungsliste')
        primary_objects = [r for r in child.metadata.get('osm_objects', []) if 'main' in r.get('roles', [])]
        ways = sorted({r['osm_id'] for r in primary_objects if r['object_type'] == 'way'})
        relations = sorted({r['osm_id'] for r in primary_objects if r['object_type'] == 'relation'})
        if not ways or len(relations) > 1 or key in seen:
            model.import_review_rows.append(dict(name=port.get('name') or identity, qid=identity, direction=label,
                                                 status='review', reason='Mehrere Anschlüsse/Relationen oder fehlende OSM-Way-Identität; manuell prüfen'))
            if key in seen:
                branches[:] = [b for b in branches if b.river_id != identity]
            continue
        seen.add(key)
        receiver = child.mouth_receiver
        terminal = direction == 'inflow' and receiver and (receiver.object_type, receiver.osm_id) in body_objects
        node, lon, lat = None, port.get('lon'), port.get('lat')
        if terminal:
            artifacts = matches[0].get('artifacts', {}) if matches else {}
            geo_relative = artifacts.get('river_json' if artifacts.get('browser_diagram') else 'geojson')
            geo_path = ((dist / geo_relative) if geo_relative else child_path.parent / f'{identity}.geojson').resolve()
            if not geo_path.is_relative_to(dist) or geo_path in protected:
                raise ValueError('Ausgabe kollidiert mit gelesenem GeoJSON')
            try:
                geojson = child_data if geo_path == child_path else read_json(geo_path)
                geojson = geojson.get('geojson', geojson)
                stems = [f for f in geojson['features'] if f.get('properties', {}).get('feature_type') == 'main_stem'
                         and f['properties'].get('coordinate_order') == 'source_to_mouth'
                         and f.get('geometry', {}).get('type') == 'LineString']
                if len(stems) == 1:
                    lon, lat = stems[0]['geometry']['coordinates'][-1][:2]
                    node = child.mouth_node_id
                    model.import_input_paths.add(geo_path)
            except (OSError, ValueError, KeyError, IndexError):
                pass  # area/way source remains valid; never invent a node
        branch = RiverBranch(way_id=ways[0], way_ids=ways, relation_id=relations[0] if relations else None,
                             kind='tributary', label=port.get('name') or child.name, river_id=identity,
                             wikidata_id=identity if identity.startswith('Q') else None,
                             junction_node_id=node, junction_km=None, junction_lon=lon, junction_lat=lat,
                             waterway_type=next((r.get('tags', {}).get('waterway') for r in primary_objects
                                                if r.get('tags', {}).get('waterway')), None))
        branch.waterbody_terminal = bool(terminal)
        branches.append(branch)
        model.metadata.setdefault('osm_objects', []).extend({**deepcopy(r), 'roles':['branch']} for r in primary_objects)
    return model


def relation_candidates(model):
    """Collect proven main and direct-inflow relations without guessing a way."""
    from .wikidata_import import _existing_wikidata_ids

    result = {}
    qid = model.wikidata_id
    result[qid] = {r['osm_id'] for r in model.metadata.get('osm_objects', [])
                   if r.get('object_type') == 'relation' and 'main' in r.get('roles', [])}
    for branch in model.branches:
        if (branch.kind == 'tributary' and branch.relation_id is not None and branch.wikidata_id
                and _existing_wikidata_ids(model, branch) == {branch.wikidata_id}):
            result.setdefault(branch.wikidata_id, set()).add(branch.relation_id)
    return {qid:ids for qid,ids in result.items() if ids}
