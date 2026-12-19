"""One native publication job; validate every staged artifact before adoption."""
import hashlib
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .connected_waterbodies import _update_waterbody_search
from .connected_waterbodies_rust import decode_ports
from .native_transport import _run
from .native_transport import geos_runtime
from .radial_svg_rust import _validate_svg


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _entry(record, standalone):
    model, feature = record['model'], record['feature']
    identity = model['river_id']; base = f'waterbodies/{identity}'
    entry = {**feature['properties'], 'bbox':feature['bbox'], 'lawa_ids':[],
        'connected_river_ids':[c['river_id'] for c in model['connections']],
        'artifacts':{'river_json':f'{base}/waterbody.json', 'geojson':f'{base}/{identity}.geojson',
                     'svg':f'{base}/{identity}.svg'}}
    if standalone: entry['artifacts']['standalone_svg'] = f'{base}/{identity}-standalone.svg'
    return entry


def publish(prepared, catalogue, manifest, output_dir, *, standalone_svg, rust_command):
    root = Path(output_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    records = prepared['records']
    expected_manifest = {**manifest, 'rivers':[*manifest['rivers'], *[_entry(r, standalone_svg) for r in records]]}
    expected_catalogue = {**catalogue, 'features':[*catalogue['features'], *[r['feature'] for r in records]]}
    if records:
        bounds = [f['bbox'] for f in expected_catalogue['features'] if f.get('bbox')]
        expected_catalogue['bbox'] = [min(b[0] for b in bounds), min(b[1] for b in bounds),
                                     max(b[2] for b in bounds), max(b[3] for b in bounds)]
    files = []; remove = []
    for record in records:
        identity = record['model']['river_id']; base = f'waterbodies/{identity}'
        files.append(f'{base}/{identity}.svg'); standalone = f'{base}/{identity}-standalone.svg'
        if standalone_svg: files.append(standalone)
        else: remove.append(standalone)
        files.extend([f'{base}/waterbody.json', f'{base}/{identity}.geojson'])
    files.append('manifest.json')
    if records: files.append('catalogue.geojson')
    destinations = {name:root/name for name in [*files, *remove]}
    if any(not p.resolve().is_relative_to(root) for p in destinations.values()):
        raise ValueError('waterbody publication destination outside output root')
    limit = getattr(rust_command, '_response_limit', 512*1024*1024)
    library, version = geos_runtime()
    with TemporaryDirectory(prefix='.flussdiagramme-', dir=root) as directory:
        staging = Path(directory)
        request = {'schema_version':111, 'prepared_json':_json(prepared),
            'catalogue_json':_json(catalogue), 'manifest_json':_json(manifest),
            'source_root':str(root), 'staging_root':str(staging), 'input_limit_bytes':limit,
            'output_limit_bytes':limit, 'standalone_svg':standalone_svg,
            'geos_library':library, 'geos_version':version}
        finalized = []
        def decode(value):
            if (type(value) is not dict or set(value) != {'schema_version','count','files','diagrams','remove'}
                    or type(value['schema_version']) is not int or value['schema_version'] != 111
                    or type(value['count']) is not int or value['count'] != len(records)
                    or type(value['files']) is not list or len(value['files']) != len(files)
                    or type(value['diagrams']) is not list or len(value['diagrams']) != len(records)
                    or value['remove'] != remove):
                raise ValueError('invalid waterbody publication acknowledgement')
            actual = {}
            for name, ack in zip(files, value['files']):
                if (type(ack) is not dict or set(ack) != {'path','bytes','sha256'} or ack['path'] != name
                        or type(ack['bytes']) is not int or not 0 < ack['bytes'] <= limit
                        or type(ack['sha256']) is not str):
                    raise ValueError('invalid waterbody publication file acknowledgement')
                path = staging/'result'/name
                if (any(p.is_symlink() for p in [path, *path.parents] if p.is_relative_to(staging))
                        or not path.resolve().is_relative_to(staging.resolve())):
                    raise ValueError('invalid staged publication path')
                with path.open('rb') as stream: content = stream.read(ack['bytes']+1)
                if len(content) != ack['bytes'] or hashlib.sha256(content).hexdigest() != ack['sha256']:
                    raise ValueError('invalid publication file length or hash')
                actual[name] = content
            for record, result, entry in zip(records, value['diagrams'],
                                             expected_manifest['rivers'][len(manifest['rivers']):]):
                model = record['model']; identity = model['river_id']
                if (type(result) is not dict or set(result) != {'river_id','data','primary','reason','unavailable'}
                        or result['river_id'] != identity):
                    raise ValueError('invalid publication diagram acknowledgement')
                allowed = [c['river_id'] for c in model['connections']]
                unavailable = result['unavailable']
                if (type(unavailable) is not list or any(type(v) is not str for v in unavailable)
                        or unavailable != [v for v in allowed if v in unavailable]):
                    raise ValueError('invalid unavailable river artifacts')
                data, primary, reason = decode_ports({k:result[k] for k in ('data','primary','reason')}, model, set(allowed))
                if any(type(n) not in (int,float) or not math.isfinite(n) for n in data['center']):
                    raise ValueError('invalid publication diagram center')
                expected_model = {**model, 'diagram':{'kind':'radial','ports':data['ports'],
                    'primary_outflow_id':primary,'primary_selection':reason,
                    'unavailable_river_artifacts':unavailable}}
                finalized.append(expected_model['diagram'])
                _update_waterbody_search(entry, expected_model)
                base = f'waterbodies/{identity}'
                if actual[f'{base}/waterbody.json'] != (_json(expected_model)+'\n').encode():
                    raise ValueError('invalid published waterbody model')
                if actual[f'{base}/{identity}.geojson'] != (_json(record['geojson'])+'\n').encode():
                    raise ValueError('invalid published waterbody geometry')
                _validate_svg(actual[f'{base}/{identity}.svg'].decode('utf-8'), data, True)
                if standalone_svg:
                    _validate_svg(actual[f'{base}/{identity}-standalone.svg'].decode('utf-8'), data, False)
            if actual['manifest.json'] != (_json(expected_manifest)+'\n').encode():
                raise ValueError('invalid published waterbody manifest')
            if records and actual['catalogue.geojson'] != (_json(expected_catalogue)+'\n').encode():
                raise ValueError('invalid published waterbody catalogue')
            present = {str(p.relative_to(staging/'result')) for p in (staging/'result').rglob('*') if p.is_file()}
            if present != set(files): raise ValueError('unexpected publication files')
            return value['count']
        try:
            count = _run(rust_command, '--waterbody-publication', request, 300, decoder=decode)
        except (OSError, TypeError, KeyError, UnicodeError) as error:
            raise ValueError(f'invalid native waterbody publication: {error}') from error
        # Validate all results first; promote data before the global indexes.
        for name in files:
            target = destinations[name]; target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staging/'result'/name, target)
        for name in remove: destinations[name].unlink(missing_ok=True)
    for record, diagram in zip(records, finalized): record['model']['diagram'] = diagram
    manifest['rivers'].extend(expected_manifest['rivers'][len(manifest['rivers']):])
    catalogue['features'].extend(record['feature'] for record in records)
    if records: catalogue['bbox'] = expected_catalogue['bbox']
    return count
