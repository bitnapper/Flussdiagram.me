"""Publish connected standing waters with detail data and radial diagrams."""
from .detail_io import read_json, write_gzip_json
from .backend_selection import validate_backend
import json
from pathlib import Path
from .manifest import osm_search_names
KINDS = {'lake', 'pond', 'reservoir', 'basin', 'water'}

def _kind(tags):
    if tags.get('waterway') == 'riverbank':
        return None
    if tags.get('natural') != 'water' and tags.get('landuse') != 'reservoir':
        return None
    kind = tags.get('water') or ('reservoir' if tags.get('landuse') == 'reservoir' else 'water')
    return kind if kind in KINDS else None

def _write(path, value, *, backend='rust', rust_command=None):
    validate_backend(backend, rust_command)
    if path.suffix == '.gz':
        return write_gzip_json(path, value)
    from .json_writer_rust import write_json
    write_json(value, path, backend=backend, rust_command=rust_command, newline=True)

def _artifact(output_dir, relative):
    path = (Path(output_dir) / relative).resolve()
    if not path.is_relative_to(Path(output_dir).resolve()):
        raise ValueError(f'Gewässerartefakt außerhalb des Ausgabeordners: {relative}')
    return path

def write_waterbody_diagram(model, geometry, output_dir, entries, *, fallback_geometries=None, standalone_svg=False, browser=False, backend='rust', rust_command=None):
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
            river = read_json(_artifact(output_dir, artifacts.get('river_json', f'rivers/{identity}/river.json')))
            geojson = river.pop('geojson', None)
            if geojson is None:
                geojson = json.loads(_artifact(output_dir, artifacts.get('geojson', f'rivers/{identity}/{identity}.geojson')).read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            unavailable.append(identity)
            river = {}
            fallback = fallback_geometries.get(identity)
            parts = [fallback] if fallback and fallback['type'] == 'LineString' else [{'type': 'LineString', 'coordinates': coords} for coords in fallback.get('coordinates', [])] if fallback and fallback['type'] == 'MultiLineString' else []
            geojson = {'features': [{'properties': {'feature_type': 'main_stem'}, 'geometry': part} for part in parts]}
        rivers.append((connection, river, geojson))
    from .connected_waterbodies_rust import ports
    data, primary, reason = ports(model, geometry, rivers, fallback_geometries, backend=backend, rust_command=rust_command)
    data['primary_selection'] = reason
    model['diagram'] = {'kind': 'radial', 'ports': data['ports'], 'primary_outflow_id': primary, 'primary_selection': reason, 'unavailable_river_artifacts': unavailable}
    if browser:
        model['diagram']['center'] = data['center']
        return None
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
    primary = model['diagram']['primary_outflow_id']
    receiver = next((c['name'] for c in model['connections'] if c['river_id'] == primary), None)
    entry.pop('mouth_receiver_name', None)
    if receiver:
        entry['mouth_receiver_name'] = receiver
    entry.pop('search_names', None)
    if (names := osm_search_names(model)):
        entry['search_names'] = names

def refresh_waterbody_diagrams(output_dir, *, backend='rust', rust_command=None):
    """Regenerate lake diagrams from a finished build, without loading a PBF."""
    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    output_dir = Path(output_dir)
    manifest = json.loads((output_dir / 'manifest.json').read_text(encoding='utf-8'))
    catalogue = json.loads((output_dir / 'catalogue.geojson').read_text(encoding='utf-8'))
    entries = {e.get('river_id') or e['wikidata_id']: e for e in manifest['rivers']}
    features = {f['properties'].get('river_id') or f['properties'].get('wikidata_id'): f for f in catalogue['features']}
    fallback = {identity: f['geometry'] for identity, f in features.items() if f.get('geometry')}
    count = 0
    for entry in manifest['rivers']:
        if entry.get('entity_kind') != 'waterbody':
            continue
        model_path = _artifact(output_dir, entry['artifacts']['river_json'])
        bundled = entry['artifacts'].get('browser_diagram')
        geometry_path = None if bundled else _artifact(output_dir, entry['artifacts']['geojson'])
        model = read_json(model_path)
        geojson = model.pop('geojson') if bundled else json.loads(geometry_path.read_text(encoding='utf-8'))
        geometries = [f['geometry'] for f in geojson['features'] if f.get('geometry')]
        from .connected_waterbodies_rust import measure
        geometry, model['perimeter_m'] = measure(geometries, backend=backend, rust_command=rust_command)
        svg = write_waterbody_diagram(model, geometry, output_dir, entries, browser=bundled, fallback_geometries=fallback, standalone_svg=bool(entry['artifacts'].get('standalone_svg')), backend=backend, rust_command=rust_command)
        if bundled:
            model['geojson'] = geojson
        else:
            entry['artifacts']['svg'] = svg
        entry['diagram_available'] = True
        _update_waterbody_search(entry, model)
        identity = model['river_id']
        if identity in features:
            features[identity]['properties']['diagram_available'] = True
        for feature in geojson['features']:
            feature['properties']['diagram_available'] = True
        _write(model_path, model, backend=backend, rust_command=rust_command)
        if not bundled:
            _write(geometry_path, geojson, backend=backend, rust_command=rust_command)
        count += 1
    from .worker_session import RustWorkerSession
    if isinstance(rust_command, RustWorkerSession):
        rust_command = rust_command.argv
    _write(output_dir / 'manifest.json', manifest, backend=backend, rust_command=rust_command)
    _write(output_dir / 'catalogue.geojson', catalogue, backend=backend, rust_command=rust_command)
    return count

def publish_connected_waterbodies(dataset, catalogue, manifest, output_dir, successful_ids, *, findings=None, standalone_svg=False, backend='rust', rust_command=None):
    from .backend_selection import validate_backend
    validate_backend(backend, rust_command)
    from .connected_waterbodies_rust import prepare
    prepared = prepare(dataset, catalogue, successful_ids, backend=backend, rust_command=rust_command)
    return _publish_prepared_waterbodies(prepared, catalogue, manifest, output_dir, findings=findings, standalone_svg=standalone_svg, backend=backend, rust_command=rust_command)

def _publish_prepared_waterbodies(prepared, catalogue, manifest, output_dir, *, findings=None, standalone_svg=False, backend='rust', rust_command=None):
    validate_backend(backend, rust_command)
    if backend == 'rust' and prepared['fallback']:
        from .waterbody_publication_rust import publish
        count = publish(prepared, catalogue, manifest, output_dir, standalone_svg=standalone_svg, rust_command=rust_command)
        if findings is not None:
            findings.extend(prepared['findings'])
        return count
    if findings is not None:
        findings.extend(prepared['findings'])
    return 0
