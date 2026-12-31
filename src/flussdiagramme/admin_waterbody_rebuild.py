"""Prepare one native waterbody from PBF, matched by its exact OSM objects."""
from datetime import datetime, timezone
import math
from pathlib import Path
import shutil
import subprocess
from xml.etree import ElementTree

from .admin_reports import AdminProject, entry_key, safe_file, read_json


def objects(model):
    result = set()
    for record in model.get('metadata', {}).get('osm_objects', []):
        kind, osm_id = record.get('object_type'), record.get('osm_id')
        if kind in {'way', 'relation'} and 'main' in record.get('roles', []):
            if type(osm_id) is not int or osm_id <= 0:
                raise ValueError('Ungültige OSM-Identität der Wasserfläche')
            result.add((kind, osm_id))
    if not result:
        raise ValueError('Keine exakten OSM-Objekte der Wasserfläche gespeichert')
    return result


def source_state(project, ident):
    from .admin_rebuild import digest
    kinds = ('river_json',) if project.entries[ident]['artifacts'].get('browser_diagram') else ('river_json', 'geojson', 'svg')
    return {str(project.artifact(ident, kind).relative_to(project.root)): digest(project.artifact(ident, kind))
            for kind in kinds}


def pbf_bounds(paths, references, directory, osmium):
    """Referenced node bounds cover the current polygon, even if it moved/expanded."""
    found, count = set(), 0
    box = [math.inf, math.inf, -math.inf, -math.inf]
    refs = [kind[0] + str(value) for kind, value in sorted(references)]
    for index, path in enumerate(paths):
        output = directory / f'waterbody-source-{index}.osm'
        subprocess.run([str(osmium), 'getid', '-r', '--output-format', 'osm', '-o', str(output),
                        str(path), *refs], check=True)
        for _, element in ElementTree.iterparse(output, events=('end',)):
            if element.tag in {'way', 'relation'}:
                key = (element.tag, int(element.attrib['id']))
                if key in references:
                    found.add(key)
            elif element.tag == 'node':
                lon, lat = float(element.attrib['lon']), float(element.attrib['lat'])
                if not math.isfinite(lon + lat) or not -180 <= lon <= 180 or not -90 <= lat <= 90:
                    raise ValueError('Ungültige Koordinaten der Wasserfläche im PBF')
                box = [min(box[0],lon), min(box[1],lat), max(box[2],lon), max(box[3],lat)]
                count += 1
            element.clear()
    if found != references or not count:
        raise ValueError('Wasserflächen-Objekte im PBF fehlen oder sind unvollständig')
    if box[0] >= box[2] or box[1] >= box[3]:
        raise ValueError('PBF-Objekte ergeben keine flächige Ausdehnung')
    return box


def normalize(project, ident, output, old_model, references, command):
    """Keep the published typed key; never guess by label or nearest polygon."""
    from .admin_rebuild import write_json
    from .admin_svg import render_saved_waterbody
    site = output / 'site'
    manifest = read_json(site / 'manifest.json')
    catalogue = read_json(site / 'catalogue.geojson')
    matches = []
    for entry in manifest['rivers']:
        if entry.get('entity_kind') == 'waterbody':
            model = read_json(safe_file(site, entry['artifacts']['river_json']))
            if objects(model) & references:
                matches.append((entry, model))
    if len(matches) != 1:
        raise ValueError('PBF-Neuberechnung liefert keine eindeutige Wasserfläche mit belegten Anschlüssen')
    entry, model = matches[0]
    if model.get('wikidata_id') != old_model.get('wikidata_id'):
        raise ValueError('Wikidata-Zuordnung der Wasserfläche geändert; vollständigen Bestand neu bauen')
    refs = objects(model)
    if not references <= refs:
        raise ValueError('Bisherige OSM-Objekte verteilen sich nicht eindeutig auf die neue Wasserfläche')
    for key, existing in project.entries.items():
        if key != ident and existing.get('entity_kind') == 'waterbody':
            other = {('way', value) for value in existing.get('osm_way_ids', [])}
            other.update(('relation', value) for value in existing.get('osm_relation_ids', []))
            if refs & other:
                raise ValueError('Neue Wasserfläche überlappt die OSM-Identität eines anderen Eintrags')
    rivers = {key for key, value in project.entries.items() if value.get('entity_kind') != 'waterbody'}
    unknown = {c['river_id'] for c in model['connections']} - rivers
    if unknown:
        raise ValueError('Neue Anschlussgewässer fehlen im veröffentlichten Bestand; Gesamtbuild erforderlich: ' + ', '.join(sorted(unknown)))
    report = read_json(output / 'build-report.json')
    if any(r.get('status') not in {'ok', 'rendered', 'reused'}
           for r in report.get('rivers', [])):
        raise ValueError('Gewässer im Wasserflächenbereich konnten nicht vollständig neu berechnet werden')
    previous_key, canonical = entry_key(entry), ident.split(':', 1)[1]
    feature = [f for f in catalogue['features'] if entry_key(f.get('properties', {})) == previous_key]
    if len(feature) != 1:
        raise ValueError('Wasserfläche hat keine eindeutige neue Kataloggeometrie')
    source = safe_file(site, entry['artifacts']['river_json']).parent
    target = site / 'waterbodies' / canonical
    if target != source:
        if target.exists():
            raise ValueError('Identitätskollision beim Vorbereiten der Wasserfläche')
        shutil.copytree(source, target)
        shutil.rmtree(source)
    geojson = read_json(safe_file(target, Path(entry['artifacts']['geojson']).name))
    model['river_id'] = canonical
    feature[0]['id'] = canonical
    feature[0]['properties']['river_id'] = canonical
    for item in geojson['features']:
        item['properties']['river_id'] = canonical
        if item.get('id') == previous_key.split(':', 1)[1]:
            item['id'] = canonical
    entry['river_id'] = canonical
    entry['artifacts'] = dict(river_json=f'waterbodies/{canonical}/waterbody.json',
        geojson=f'waterbodies/{canonical}/{canonical}.geojson', svg=f'waterbodies/{canonical}/{canonical}.svg')
    # Remove old filenames in the candidate, without touching the published directory.
    shutil.rmtree(target); target.mkdir()
    write_json(target / 'waterbody.json', model)
    write_json(target / f'{canonical}.geojson', geojson)
    render_saved_waterbody(target / 'waterbody.json', target / f'{canonical}.geojson', target / f'{canonical}.svg', rust_command=command)
    if project.entries[ident].get('artifacts', {}).get('standalone_svg'):
        name = f'{canonical}-standalone.svg'
        render_saved_waterbody(target / 'waterbody.json', target / f'{canonical}.geojson', target / name,
                               rust_command=command, embedded=False)
        entry['artifacts']['standalone_svg'] = f'waterbodies/{canonical}/{name}'
    write_json(site / 'manifest.json', manifest)
    write_json(site / 'catalogue.geojson', catalogue)
    return entry


def rebuild(root, directory, ident, paths, command, runtime, *, osmium, budget):
    from .admin_rebuild import base_state, digest, input_state, write_json
    from .native_memory import parse_budget, resolve_budget
    from .system_memory import available_memory_mib
    project = AdminProject(root)
    model = read_json(project.artifact(ident, 'river_json'))
    references = objects(model)
    before, subject_files, inputs = base_state(root), source_state(project, ident), input_state(paths)
    tools = {str(Path(path).resolve(strict=True)): digest(Path(path)) for path in (command, runtime)}
    mib, _ = resolve_budget(parse_budget(budget), available_memory_mib() if budget == 'auto' else None)
    print(f'Wasserfläche {ident}: aktuelle OSM-Ausdehnung aus PBF lesen.', flush=True)
    bounds = pbf_bounds(paths, references, directory, osmium)
    output = directory / 'candidate'
    args = [str(command), '--native-build', '--runtime-config', str(runtime), '--output', str(output),
        '--all-rivers', '--region-bbox', ','.join(map(str, bounds)), '--osmium-command', str(osmium),
        '--jobs', '1', '--batch-size', '1', '--native-cache-mib', str(mib), '--areas', '--waterbodies', '--publication']
    for path in paths:
        args += ['--pbf-input', str(path)]
    print('Wasserfläche und Anschlussdaten nativ berechnen; veröffentlichte Flüsse bleiben bis zur Übernahme unverändert.', flush=True)
    with (directory / 'native-report.json').open('wb') as stream:
        result = subprocess.run(args, stdout=stream, check=False)
    if result.returncode not in (0, 2):
        raise ValueError(f'Nativer Build fehlgeschlagen (Status {result.returncode})')
    entry = normalize(project, ident, output, model, references, command)
    if (before != base_state(root) or subject_files != source_state(project, ident) or inputs != input_state(paths)
            or any(digest(Path(path)) != value for path, value in tools.items())):
        raise ValueError('PBF oder Ausgangsbuild während der Neuberechnung geändert')
    for kind, name in [('river_json', 'waterbody.json'), ('geojson', 'waterbody.geojson'), ('svg', 'preview.svg')]:
        shutil.copyfile(safe_file(output / 'site', entry['artifacts'][kind]), directory / name)
    files = {str(path.relative_to(output)): digest(path) for path in output.rglob('*') if path.is_file() and not path.name.endswith('.lock')}
    write_json(directory / 'rebuild.json', dict(schema_version=1, root=str(root), identity=ident,
        base=before, subject_files=subject_files, inputs=inputs, files=files, tools=tools,
        created=datetime.now(timezone.utc).isoformat()))
    print('Wasserflächen-Vorschau bereit; nur diese Wasserfläche wird bei Übernahme veröffentlicht.', flush=True)
