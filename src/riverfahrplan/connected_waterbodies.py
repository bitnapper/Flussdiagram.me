"""Publish connected standing waters with detail data and radial diagrams."""
import json
import math
import warnings
import re
from pathlib import Path

from shapely.errors import GEOSException
from shapely.geometry import Polygon, box, mapping, shape
from shapely.geometry.polygon import orient
from shapely.strtree import STRtree
from shapely.ops import unary_union, nearest_points

from .areas import _relation_polygon
from .graph import GEOD
from .manifest import osm_search_names
from .waterbody_radial import connection_ports, choose_primary_outflow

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


def _perimeter(geometry):
    """Geodesic length of all shoreline rings, including islands."""
    return GEOD.geometry_length(geometry.boundary)


def _write(path, value, *, backend="python", rust_command=None):
    from .json_writer_rust import write_json
    write_json(value, path, backend=backend, rust_command=rust_command, newline=True)


def _artifact(output_dir, relative):
    path = (Path(output_dir) / relative).resolve()
    if not path.is_relative_to(Path(output_dir).resolve()):
        raise ValueError(f'Gewässerartefakt außerhalb des Ausgabeordners: {relative}')
    return path


def diagram_data_python(model, geometry, rivers, fallback_geometries):
    data = connection_ports(model, geometry, rivers)
    # A proved catalogue connection can involve a side path rather than the
    # published main stem. Retain it, explicitly without inferred direction.
    polygon = shape(geometry)
    for connection, river, geojson in rivers:
        if any(p['river_id'] == connection['river_id'] for p in data['ports']):
            continue
        geometries = [shape(f['geometry']) for f in geojson['features']
                      if f.get('geometry') and f.get('properties', {}).get('feature_type') == 'main_stem']
        fallback = fallback_geometries.get(connection['river_id'])
        if fallback:
            geometries.append(shape(fallback))
        point = nearest_points(polygon.boundary, unary_union(geometries))[0] if geometries else polygon.boundary.interpolate(0)
        data['ports'].append({**connection, 'direction':'unknown', 'evidence':'connected_catalogue_without_directed_port',
                              'lon':point.x, 'lat':point.y, 'shore_order':None})
    primary, reason = choose_primary_outflow(data)
    return data, primary, reason


def write_waterbody_diagram(model, geometry, output_dir, entries, *, fallback_geometries=None, standalone_svg=False, backend="python", rust_command=None):
    """Read existing river artifacts; never construct a new main path for a lake."""
    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    rivers = []
    unavailable = []
    fallback_geometries = fallback_geometries or {}
    for connection in model['connections']:
        identity = connection['river_id']
        artifacts = entries.get(identity, {}).get('artifacts', {})
        try:
            river = json.loads(_artifact(output_dir, artifacts.get('river_json', f'rivers/{identity}/river.json')).read_text(encoding='utf-8'))
            geojson = json.loads(_artifact(output_dir, artifacts.get('geojson', f'rivers/{identity}/{identity}.geojson')).read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            unavailable.append(identity)
            river = {}
            fallback = fallback_geometries.get(identity)
            parts = ([fallback] if fallback and fallback['type'] == 'LineString' else
                     [{'type':'LineString', 'coordinates':coords} for coords in fallback.get('coordinates', [])]
                     if fallback and fallback['type'] == 'MultiLineString' else [])
            geojson = {'features':[{'properties':{'feature_type':'main_stem'}, 'geometry':part} for part in parts]}
        rivers.append((connection, river, geojson))
    if backend == "python":
        data, primary, reason = diagram_data_python(model, geometry, rivers, fallback_geometries)
    else:
        from .connected_waterbodies_rust import ports
        data, primary, reason = ports(model, geometry, rivers, fallback_geometries, backend=backend,
                                      rust_command=rust_command,
                                      reference=lambda: diagram_data_python(model, geometry, rivers, fallback_geometries))
    data['primary_selection'] = reason
    model['diagram'] = {'kind':'radial', 'ports':data['ports'], 'primary_outflow_id':primary,
                        'primary_selection':reason, 'unavailable_river_artifacts':unavailable}
    identity = model['river_id']
    directory = Path(output_dir) / 'waterbodies' / identity
    directory.mkdir(parents=True, exist_ok=True)
    from .radial_svg_rust import write as write_radial
    write_radial(data, primary, directory / f'{identity}.svg', allow_unresolved=True, backend=backend, rust_command=rust_command)
    standalone = directory / f'{identity}-standalone.svg'
    if standalone_svg:
        write_radial(data, primary, standalone, allow_unresolved=True, embedded=False, backend=backend, rust_command=rust_command)
    else:
        standalone.unlink(missing_ok=True)
    return f'waterbodies/{identity}/{identity}.svg'


def _update_waterbody_search(entry, model):
    primary = model["diagram"]["primary_outflow_id"]
    receiver = next((c["name"] for c in model["connections"] if c["river_id"] == primary), None)
    entry.pop("mouth_receiver_name", None)
    if receiver:
        entry["mouth_receiver_name"] = receiver
    entry.pop("search_names", None)
    if names := osm_search_names(model):
        entry["search_names"] = names


def refresh_waterbody_diagrams(output_dir, *, backend="python", rust_command=None):
    """Regenerate lake diagrams from a finished build, without loading a PBF."""
    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    output_dir = Path(output_dir)
    manifest = json.loads((output_dir / 'manifest.json').read_text(encoding='utf-8'))
    catalogue = json.loads((output_dir / 'catalogue.geojson').read_text(encoding='utf-8'))
    entries = {e.get('river_id') or e['wikidata_id']:e for e in manifest['rivers']}
    features = {f['properties'].get('river_id') or f['properties'].get('wikidata_id'):f for f in catalogue['features']}
    fallback = {identity:f['geometry'] for identity,f in features.items() if f.get('geometry')}
    count = 0
    for entry in manifest['rivers']:
        if entry.get('entity_kind') != 'waterbody':
            continue
        model_path = _artifact(output_dir, entry['artifacts']['river_json'])
        geometry_path = _artifact(output_dir, entry['artifacts']['geojson'])
        model = json.loads(model_path.read_text(encoding='utf-8'))
        geojson = json.loads(geometry_path.read_text(encoding='utf-8'))
        geometries = [f['geometry'] for f in geojson['features'] if f.get('geometry')]
        if backend == "python":
            geometry = mapping(unary_union([shape(g) for g in geometries]))
            model['perimeter_m'] = _perimeter(shape(geometry))
        else:
            from .connected_waterbodies_rust import measure
            geometry, model['perimeter_m'] = measure(geometries, backend=backend, rust_command=rust_command,
                reference=lambda: (mapping(unary_union([shape(g) for g in geometries])),
                                   _perimeter(unary_union([shape(g) for g in geometries]))))
        entry['artifacts']['svg'] = write_waterbody_diagram(model, geometry, output_dir, entries, fallback_geometries=fallback,
                                                           standalone_svg=bool(entry['artifacts'].get('standalone_svg')), backend=backend, rust_command=rust_command)
        entry['diagram_available'] = True
        _update_waterbody_search(entry, model)
        identity = model['river_id']
        if identity in features:
            features[identity]['properties']['diagram_available'] = True
        for feature in geojson['features']:
            feature['properties']['diagram_available'] = True
        _write(model_path, model, backend=backend, rust_command=rust_command)
        _write(geometry_path, geojson, backend=backend, rust_command=rust_command)
        count += 1
    if backend != 'python':
        from .worker_session import RustWorkerSession
        if isinstance(rust_command, RustWorkerSession):
            # Regional catalogue and manifest JSON can exceed the session frame limit.
            rust_command = rust_command.argv
    _write(output_dir / 'manifest.json', manifest, backend=backend, rust_command=rust_command)
    _write(output_dir / 'catalogue.geojson', catalogue, backend=backend, rust_command=rust_command)
    return count


def prepare_waterbodies_python(dataset, catalogue, successful_ids):
    """Use indexed river envelopes, then exact intersections/shared OSM nodes.

    A geometric boundary tangency without a shared node is not a connection.
    Incomplete area boundaries are omitted instead of inventing a surface.
    """
    findings = []

    def note(object_type, obj, code, message):
        findings.append({'code': code, 'object_type': object_type, 'osm_id': obj.osm_id,
                         'name': obj.tags.get('name'), 'detail': message})

    rivers = [f for f in catalogue['features'] if
              (f['properties'].get('river_id') or f['properties'].get('wikidata_id')) in successful_ids
              and f.get('geometry')]
    if not rivers:
        return {"records": [], "findings": [], "fallback": {}}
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
    records = []
    for identity, group in sorted(groups.items()):
        polygon = unary_union(group.pop('polygons'))
        objects = group['objects']
        connections = sorted(group['connections'].values(), key=lambda c: c['river_id'])
        bbox = list(polygon.bounds)
        model = {'entity_kind': 'waterbody', 'river_id': identity, 'wikidata_id': group['wikidata_id'],
                 'name': group['name'], 'waterbody_kind': group['kind'], 'area_m2': _area(polygon), 'perimeter_m': _perimeter(polygon),
                 'connections': connections, 'metadata': {'osm_objects': objects},
                 'events': [], 'branches': [], 'passages': [], 'source_branches': []}
        properties = {'entity_kind': 'waterbody', 'feature_type': 'waterbody', 'river_id': identity,
                      'wikidata_id': group['wikidata_id'], 'name': group['name'], 'diagram_available': True, 'detail_available': True,
                      'geometry_complete': True, 'waterway_types': [group['kind']],
                      'osm_relation_ids': sorted(o['osm_id'] for o in objects if o['object_type'] == 'relation'),
                      'osm_way_ids': sorted(o['osm_id'] for o in objects if o['object_type'] == 'way')}
        feature = {'type': 'Feature', 'id': identity, 'bbox': bbox, 'geometry': mapping(polygon), 'properties': properties}
        geojson = {'type': 'FeatureCollection', 'schema_version': 2, 'bbox': bbox, 'features': [feature]}
        records.append({"model": model, "feature": feature, "geojson": geojson})
    fallback = {f['properties'].get('river_id') or f['properties'].get('wikidata_id'): f['geometry'] for f in rivers}
    return {'records': records, 'findings': findings, 'fallback': fallback}


def publish_connected_waterbodies(dataset, catalogue, manifest, output_dir, successful_ids, *, findings=None, standalone_svg=False, backend="python", rust_command=None):
    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    if backend == "python":
        prepared = prepare_waterbodies_python(dataset, catalogue, successful_ids)
    else:
        from .connected_waterbodies_rust import prepare
        prepared = prepare(dataset, catalogue, successful_ids, backend=backend, rust_command=rust_command,
                           reference=lambda: prepare_waterbodies_python(dataset, catalogue, successful_ids))
    return _publish_prepared_waterbodies(prepared, catalogue, manifest, output_dir,
        findings=findings, standalone_svg=standalone_svg, backend=backend, rust_command=rust_command)


def _publish_prepared_waterbodies(prepared, catalogue, manifest, output_dir, *, findings=None,
                                  standalone_svg=False, backend="python", rust_command=None):
    if backend == 'rust' and prepared['fallback']:
        from .waterbody_publication_rust import publish
        count = publish(prepared, catalogue, manifest, output_dir,
                        standalone_svg=standalone_svg, rust_command=rust_command)
        if findings is not None: findings.extend(prepared['findings'])
        return count
    return _publish_prepared_waterbodies_reference(prepared, catalogue, manifest, output_dir,
        findings=findings, standalone_svg=standalone_svg, backend=backend, rust_command=rust_command)


def _publish_prepared_waterbodies_reference(prepared, catalogue, manifest, output_dir, *, findings=None,
                                          standalone_svg=False, backend='python', rust_command=None):
    """Publish a validated plan after the native source has been released."""
    if findings is not None:
        findings.extend(prepared['findings'])
    if not prepared['fallback']:
        return 0
    output_dir = Path(output_dir)
    entries = {e.get('river_id') or e['wikidata_id']: e for e in manifest['rivers']}
    fallback = prepared['fallback']
    for record in prepared['records']:
        model, feature, geojson = record['model'], record['feature'], record['geojson']
        identity = model['river_id']
        properties, bbox = feature['properties'], feature['bbox']
        connections = model['connections']
        directory = output_dir / 'waterbodies' / identity
        svg = write_waterbody_diagram(model, feature['geometry'], output_dir, entries, fallback_geometries=fallback, standalone_svg=standalone_svg, backend=backend, rust_command=rust_command)
        _write(directory / 'waterbody.json', model, backend=backend, rust_command=rust_command)
        _write(directory / f'{identity}.geojson', geojson, backend=backend, rust_command=rust_command)
        manifest['rivers'].append({**properties, 'bbox': bbox, 'lawa_ids': [],
                                  'connected_river_ids': [c['river_id'] for c in connections],
                                  'artifacts': {'river_json': f'waterbodies/{identity}/waterbody.json',
                                                'geojson': f'waterbodies/{identity}/{identity}.geojson', 'svg':svg}})
        if standalone_svg:
            manifest['rivers'][-1]['artifacts']['standalone_svg'] = f'waterbodies/{identity}/{identity}-standalone.svg'
        _update_waterbody_search(manifest['rivers'][-1], model)
        catalogue['features'].append(feature)
    _write(output_dir / 'manifest.json', manifest, backend=backend, rust_command=rust_command)
    if prepared['records']:
        bounds = [f['bbox'] for f in catalogue['features'] if f.get('bbox')]
        catalogue['bbox'] = [min(b[0] for b in bounds), min(b[1] for b in bounds), max(b[2] for b in bounds), max(b[3] for b in bounds)]
        _write(output_dir / 'catalogue.geojson', catalogue, backend=backend, rust_command=rust_command)
    return len(prepared['records'])
