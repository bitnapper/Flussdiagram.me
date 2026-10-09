"""Publish connected standing waters as detail views, without a river model."""
import json
import math
import warnings
import re
from pathlib import Path

from shapely.errors import GEOSException
from shapely.geometry import Polygon, box, mapping, shape
from shapely.geometry.polygon import orient
from shapely.strtree import STRtree
from shapely.ops import unary_union

from .areas import _relation_polygon
from .graph import GEOD

KINDS = {'lake', 'pond', 'reservoir', 'basin', 'water'}


def _kind(tags):
    if tags.get('waterway') == 'riverbank':
        return None
    if tags.get('natural') != 'water' and tags.get('landuse') != 'reservoir':
        return None
    kind = tags.get('water') or ('reservoir' if tags.get('landuse') == 'reservoir' else 'water')
    return kind if kind in KINDS else None


def _area(geometry):
    parts = geometry.geoms if geometry.geom_type == 'MultiPolygon' else [geometry]
    return sum(abs(GEOD.geometry_area_perimeter(orient(p, sign=1))[0]) for p in parts)


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')


def publish_connected_waterbodies(dataset, catalogue, manifest, output_dir, successful_ids, *, findings=None):
    """Use indexed river envelopes, then exact intersections/shared OSM nodes.

    A geometric boundary tangency without a shared node is not a connection.
    Incomplete area boundaries are omitted instead of inventing a surface.
    """
    findings = findings if findings is not None else []

    def note(object_type, obj, code, message):
        findings.append({'code': code, 'object_type': object_type, 'osm_id': obj.osm_id,
                         'name': obj.tags.get('name'), 'detail': message})

    rivers = [f for f in catalogue['features'] if
              (f['properties'].get('river_id') or f['properties'].get('wikidata_id')) in successful_ids
              and f.get('geometry')]
    if not rivers:
        return 0
    lines = [shape(f['geometry']) for f in rivers]
    index = STRtree(lines)
    node_sets = {}
    members = set()
    candidates = []
    for relation in dataset.relations.values():
        kind = _kind(relation.tags)
        if kind and relation.tags.get('type') == 'multipolygon':
            ids = {int(m['ref']) for m in relation.members if m.get('type') == 'way'}
            members.update(ids)
            candidates.append(('relation', relation, ids, kind))
    for way in dataset.ways.values():
        kind = _kind(way.tags)
        if kind and way.osm_id not in members and len(way.node_ids) >= 4 and way.node_ids[0] == way.node_ids[-1]:
            candidates.append(('way', way, {way.osm_id}, kind))
    groups = {}
    for object_type, obj, way_ids, kind in candidates:
        if not way_ids or any(w not in dataset.ways for w in way_ids):
            continue
        nodes = {n for w in way_ids for n in dataset.ways[w].node_ids}
        if not nodes or any(n not in dataset.nodes for n in nodes):
            continue
        if any(not math.isfinite(value) for n in nodes
               for value in (dataset.nodes[n].lon, dataset.nodes[n].lat)):
            note(object_type, obj, 'nonfinite_waterbody_coordinates',
                 'Wasserfläche übersprungen: nicht endliche Knotenkoordinaten')
            continue
        bounds = (min(dataset.nodes[n].lon for n in nodes), min(dataset.nodes[n].lat for n in nodes),
                  max(dataset.nodes[n].lon for n in nodes), max(dataset.nodes[n].lat for n in nodes))
        nearby = index.query(box(*bounds))
        if not len(nearby):
            continue
        # Warnings alone do not establish that a GEOS result is unusable.
        # Record the exact OSM object, then retain the existing validity check.
        with warnings.catch_warnings(record=True) as geometry_warnings:
            warnings.simplefilter('always', RuntimeWarning)
            try:
                polygon = (_relation_polygon(dataset, obj) if object_type == 'relation' else
                           Polygon([(dataset.nodes[n].lon, dataset.nodes[n].lat) for n in obj.node_ids]))
            except GEOSException as error:
                polygon = None
                note(object_type, obj, 'waterbody_geometry_error', str(error))
        for warning in geometry_warnings:
            note(object_type, obj, 'waterbody_geometry_warning',
                 f'{warning.category.__name__}: {warning.message}')
        if polygon is None or polygon.is_empty or not polygon.is_valid or polygon.geom_type not in {'Polygon', 'MultiPolygon'}:
            continue
        connections = {}
        for position in nearby:
            position = int(position)
            intersection = polygon.intersection(lines[position])
            if intersection.is_empty:
                continue
            river = rivers[position]
            if position not in node_sets:
                node_sets[position] = {n for w in river['properties'].get('osm_way_ids', [])
                                       if w in dataset.ways for n in dataset.ways[w].node_ids}
            if intersection.length <= 0 and not nodes & node_sets[position]:
                continue
            river_id = river['properties'].get('river_id') or river['properties']['wikidata_id']
            connections[river_id] = {'river_id': river_id, 'name': river['properties'].get('name') or river_id}
        if not connections:
            continue
        value = obj.tags.get('wikidata', '')
        qid = value if re.fullmatch(r'Q[1-9][0-9]*', value) else None
        identity = qid if qid and qid not in successful_ids else ('R' if object_type == 'relation' else 'W') + str(obj.osm_id)
        group = groups.setdefault(identity, {'wikidata_id': qid, 'kind': kind, 'name': obj.tags.get('name') or obj.tags.get('name:de') or f'{kind} ({object_type}/{obj.osm_id})',
                                             'polygons': [], 'objects': [], 'connections': {}})
        group['polygons'].append(polygon)
        group['objects'].append({'object_type': object_type, 'osm_id': obj.osm_id, 'tags': obj.tags, 'roles': ['main']})
        group['connections'].update(connections)
    output_dir = Path(output_dir)
    for identity, group in sorted(groups.items()):
        polygon = unary_union(group.pop('polygons'))
        objects = group['objects']
        connections = sorted(group['connections'].values(), key=lambda c: c['river_id'])
        bbox = list(polygon.bounds)
        model = {'entity_kind': 'waterbody', 'river_id': identity, 'wikidata_id': group['wikidata_id'],
                 'name': group['name'], 'waterbody_kind': group['kind'], 'area_m2': _area(polygon),
                 'connections': connections, 'metadata': {'osm_objects': objects},
                 'events': [], 'branches': [], 'passages': [], 'source_branches': []}
        properties = {'entity_kind': 'waterbody', 'feature_type': 'waterbody', 'river_id': identity,
                      'wikidata_id': group['wikidata_id'], 'name': group['name'], 'diagram_available': False, 'detail_available': True,
                      'geometry_complete': True, 'waterway_types': [group['kind']],
                      'osm_relation_ids': sorted(o['osm_id'] for o in objects if o['object_type'] == 'relation'),
                      'osm_way_ids': sorted(o['osm_id'] for o in objects if o['object_type'] == 'way')}
        feature = {'type': 'Feature', 'id': identity, 'bbox': bbox, 'geometry': mapping(polygon), 'properties': properties}
        geojson = {'type': 'FeatureCollection', 'schema_version': 2, 'bbox': bbox, 'features': [feature]}
        directory = output_dir / 'waterbodies' / identity
        _write(directory / 'waterbody.json', model)
        _write(directory / f'{identity}.geojson', geojson)
        manifest['rivers'].append({**properties, 'bbox': bbox, 'lawa_ids': [],
                                  'connected_river_ids': [c['river_id'] for c in connections],
                                  'artifacts': {'river_json': f'waterbodies/{identity}/waterbody.json',
                                                'geojson': f'waterbodies/{identity}/{identity}.geojson'}})
        catalogue['features'].append(feature)
    _write(output_dir / 'manifest.json', manifest)
    if groups:
        bounds = [f['bbox'] for f in catalogue['features'] if f.get('bbox')]
        catalogue['bbox'] = [min(b[0] for b in bounds), min(b[1] for b in bounds), max(b[2] for b in bounds), max(b[3] for b in bounds)]
        _write(output_dir / 'catalogue.geojson', catalogue)
    return len(groups)
