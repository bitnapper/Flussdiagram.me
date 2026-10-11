"""Optional catalogue geometry worker; the pure Python path needs no Rust."""
import json
from functools import lru_cache
import math
import subprocess
from pathlib import Path
import tempfile
import time


def _finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _request(dataset, groups):
    """Transport only grouped Ways and their referenced nodes, once per catalogue."""
    way_ids = set().union(*(group['way_ids'] for group in groups.values())) if groups else set()
    node_ids = {node_id for way_id in way_ids if way_id in dataset.ways
                for node_id in dataset.ways[way_id].node_ids}
    return {
        'schema_version': 1,
        'nodes': [{'id': node_id, 'lon': dataset.nodes[node_id].lon,
                   'lat': dataset.nodes[node_id].lat}
                  for node_id in sorted(node_ids) if node_id in dataset.nodes],
        'ways': [{'id': way_id, 'nodes': dataset.ways[way_id].node_ids}
                 for way_id in sorted(way_ids) if way_id in dataset.ways],
        'groups': [{'id': ident, 'way_ids': sorted(group['way_ids'])}
                   for ident, group in sorted(groups.items())],
    }


def _run(request, command, timeout, extra_args=(), phase_times=None):
    if not command:
        raise ValueError("Rust-Katalog benötigt --rust-command")
    if not _finite_number(timeout) or timeout <= 0:
        raise ValueError("Rust-Timeout muss positiv und endlich sein")
    started = time.perf_counter()
    encoded = json.dumps(request, separators=(',', ':'), allow_nan=False)
    if phase_times is not None:
        phase_times['request_json_seconds'] = time.perf_counter() - started
    started = time.perf_counter()
    try:
        process = subprocess.run([str(command), *map(str, extra_args)], input=encoded,
            text=True, capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"Rust-Katalog konnte nicht ausgeführt werden: {error}") from error
    if phase_times is not None:
        phase_times['worker_call_seconds'] = time.perf_counter() - started
    started = time.perf_counter()
    if process.returncode:
        raise ValueError(f"Rust-Katalog fehlgeschlagen (Exit {process.returncode}): {process.stderr[:1000]}")
    try:
        response = json.loads(process.stdout)
    except (ValueError, TypeError) as error:
        raise ValueError("Rust-Katalog liefert ungültiges JSON") from error
    if phase_times is not None:
        phase_times['reply_json_seconds'] = time.perf_counter() - started
    return response


def rust_geometries(dataset, groups, command, timeout):
    response = _run(_request(dataset, groups), command, timeout)
    if (type(response) is not dict or set(response) != {'schema_version', 'groups'}
            or type(response['schema_version']) is not int or response['schema_version'] != 1
            or type(response['groups']) is not list
            or len(response['groups']) != len(groups)):
        raise ValueError("Rust-Katalog liefert eine inkompatible Antwort")
    result = {}
    for expected_id, output in zip(sorted(groups), response['groups']):
        if (type(output) is not dict or set(output) != {
                'id', 'segments', 'missing_way_ids', 'missing_node_ids', 'bbox'}
                or output['id'] != expected_id):
            raise ValueError("Rust-Katalog verändert Gruppen oder deren Reihenfolge")
        for field in ('missing_way_ids', 'missing_node_ids'):
            values = output[field]
            if (type(values) is not list or any(type(v) is not int for v in values)
                    or values != sorted(set(values))):
                raise ValueError(f"Rust-Katalog liefert ungültige {field}")
        segments = output['segments']
        if (type(segments) is not list or any(type(s) is not list or len(s) < 2
                or any(type(p) is not list or len(p) != 2
                       or not all(_finite_number(v) for v in p) for p in s) for s in segments)):
            raise ValueError("Rust-Katalog liefert ungültige Segmente")
        bbox = output['bbox']
        if not segments:
            valid_bbox = bbox is None
        else:
            valid_bbox = (type(bbox) is list and len(bbox) == 4
                          and all(_finite_number(v) for v in bbox)
                          and bbox[0] <= bbox[2] and bbox[1] <= bbox[3])
        if not valid_bbox:
            raise ValueError("Rust-Katalog liefert eine ungültige Bounding Box")
        result[expected_id] = output
    return result


def write_rust_catalogue(dataset, path, diagram_wikidata_ids=None, region_bbox=None,
                        *, command, timeout=300, phase_times=None):
    """Experimental file export: coordinates do not return through stdout.

    Used only by the explicit comparison benchmark, not the regional publisher.
    """
    from . import __version__
    from .catalogue import _catalogue_groups, _group_properties
    started = time.perf_counter()
    groups = _catalogue_groups(dataset)
    if phase_times is not None:
        phase_times['grouping_seconds'] = time.perf_counter() - started
    started = time.perf_counter()
    request = _request(dataset, groups)
    request['schema_version'] = 2
    request['generator'] = {'name':'osm-river-fahrplan', 'version':__version__}
    request['region_bbox'] = region_bbox
    for entry in request['groups']:
        group = groups[entry['id']]
        entry['properties'] = _group_properties(entry['id'], group, diagram_wikidata_ids,
                                                not group['missing_relation_ids'])
    if phase_times is not None:
        phase_times['request_preparation_seconds'] = time.perf_counter() - started
        request['measure_phases'] = True
    path = Path(path)
    if path.exists():
        raise ValueError('Rust-Katalogausgabe existiert bereits')
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='catalogue-rust-') as directory:
        temporary = Path(directory)/'catalogue.geojson'
        if phase_times is None:
            result = _run(request, command, timeout, ('--output', temporary))
        else:
            result = _run(request, command, timeout, ('--output', temporary), phase_times)
        started = time.perf_counter()
        expected = {'schema_version','features','bytes'}
        if phase_times is not None:
            expected.add('phase_seconds')
        if (type(result) is not dict or set(result) != expected
                or type(result['schema_version']) is not int or result['schema_version'] != 2
                or type(result['features']) is not int or not 0 <= result['features'] <= len(groups)
                or type(result['bytes']) is not int or not temporary.is_file()
                or result['bytes'] != temporary.stat().st_size or result['bytes'] <= 0):
            raise ValueError('Rust-Katalog liefert eine ungültige Exportbestätigung')
        if phase_times is not None:
            timings = result['phase_seconds']
            if (type(timings) is not dict or set(timings) != {
                    'rust_receive_seconds', 'rust_geometry_seconds', 'rust_file_seconds'}
                    or any(not _finite_number(v) or v < 0 for v in timings.values())):
                raise ValueError('Rust-Katalog liefert ungültige Phasenzeiten')
            phase_times.update(timings)
        temporary.replace(path)
        if phase_times is not None:
            phase_times['export_finalize_seconds'] = time.perf_counter() - started
    return result


def _write_raw_request(dataset, path, diagram_ids, region_bbox, measured):
    """Stream records without duplicating the dataset as Python transport lists.

    Selection is a conservative transport superset, not waterway grouping.
    Names use the reference interpreter's Unicode normalization until native import.
    """
    from . import __version__
    from .graph import CATALOGUE_WATERWAYS
    referenced = {int(m['ref']) for r in dataset.relations.values() for m in r.members
                  if m.get('type') == 'way' and m.get('ref') is not None}
    ways = [w for w in dataset.ways.values()
            if w.osm_id in referenced or w.tags.get('waterway') in CATALOGUE_WATERWAYS]
    needed = {node for w in ways for node in w.node_ids}
    with path.open('w', encoding='utf-8') as stream:
        header = {'schema_version':3, 'generator':{'name':'osm-river-fahrplan','version':__version__},
                  'region_bbox':region_bbox, 'diagram_ids':None if diagram_ids is None else sorted(diagram_ids),
                  'measure_phases':measured}
        encode = lambda value: json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        stream.write(encode(header)[:-1])
        def array(key, records):
            stream.write(',"'+key+'":[ ')
            first = True
            for record in records:
                if not first: stream.write(',')
                stream.write(encode(record))
                first = False
            stream.write(']')
        array('nodes', ({'id':n.osm_id,'lon':n.lon,'lat':n.lat}
                        for n in dataset.nodes.values() if n.osm_id in needed))
        array('ways', ({'id':w.osm_id,'nodes':w.node_ids,'tags':w.tags,
                       'name_key':(w.tags.get('name') or '').strip().casefold()} for w in ways))
        array('relations', ({'id':r.osm_id,'tags':r.tags,'members':[
            {'type':m.get('type') or '', 'ref':None if m.get('ref') is None else int(m['ref']),
             'role':m.get('role')} for m in r.members]} for r in dataset.relations.values()))
        stream.write('}\n')


def write_raw_rust_catalogue(dataset, path, diagram_wikidata_ids=None, region_bbox=None,
                             *, command, timeout=300, phase_times=None):
    """Experimental complete Rust catalogue from raw records, benchmark only."""
    if not command or not _finite_number(timeout) or timeout <= 0:
        raise ValueError('Rust-Katalog benötigt Binary und positiven endlichen Timeout')
    path = Path(path)
    if path.exists(): raise ValueError('Rust-Katalogausgabe existiert bereits')
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='catalogue-raw-') as directory:
        request = Path(directory)/'request.json'
        temporary = Path(directory)/'catalogue.geojson'
        started = time.perf_counter()
        _write_raw_request(dataset, request, diagram_wikidata_ids, region_bbox, phase_times is not None)
        if phase_times is not None:
            phase_times['raw_request_file_seconds'] = time.perf_counter()-started
        started = time.perf_counter()
        try:
            with request.open('rb') as source:
                process = subprocess.run([str(command), '--raw-output', str(temporary)],
                    stdin=source, text=True, capture_output=True, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ValueError(f'Rust-Katalog konnte nicht ausgeführt werden: {error}') from error
        if phase_times is not None:
            phase_times['worker_call_seconds'] = time.perf_counter()-started
        started = time.perf_counter()
        if process.returncode:
            raise ValueError(f'Rust-Katalog fehlgeschlagen (Exit {process.returncode}): {process.stderr[:1000]}')
        try:
            result = json.loads(process.stdout)
        except ValueError as error:
            raise ValueError('Rust-Katalog liefert ungültiges JSON') from error
        expected = {'schema_version','features','bytes'}
        if phase_times is not None: expected.add('phase_seconds')
        if (type(result) is not dict or set(result) != expected
                or type(result['schema_version']) is not int or result['schema_version'] != 2
                or type(result['features']) is not int
                or not 0 <= result['features'] <= len(dataset.ways)+len(dataset.relations)
                or type(result['bytes']) is not int or not temporary.is_file()
                or result['bytes'] != temporary.stat().st_size or result['bytes'] <= 0):
            raise ValueError('Rust-Katalog liefert eine ungültige Exportbestätigung')
        if phase_times is not None:
            timings = result['phase_seconds']
            if (type(timings) is not dict or set(timings) != {'rust_receive_seconds',
                    'rust_grouping_seconds','rust_geometry_seconds','rust_file_seconds'}
                    or any(not _finite_number(v) or v < 0 for v in timings.values())):
                raise ValueError('Rust-Katalog liefert ungültige Phasenzeiten')
            phase_times.update(timings)
        temporary.replace(path)
        if phase_times is not None:
            phase_times['export_finalize_seconds'] = time.perf_counter()-started
    return result


def unicode_name_contract():
    """Unicode contract for this interpreter, independent of OSM data."""
    # Cache only the reference normalization table; no dataset or PBF cache.
    return _unicode_name_contract()


@lru_cache(maxsize=1)
def _unicode_name_contract():
    folds = {}
    spaces = []
    for codepoint in range(0x110000):
        char = chr(codepoint)
        folded = char.casefold()
        if folded != char: folds[char] = folded
        if char.isspace(): spaces.append(char)
    return folds, ''.join(spaces)


def _run_pbf_worker(command, mode, temporary, encoded, timeout, label):
    import os
    import signal
    try:
        process = subprocess.Popen([str(command),mode,str(temporary)],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            text=True,start_new_session=True)
        try:
            output, errors = process.communicate(encoded,timeout=timeout)
        except BaseException:
            # Kill the worker and its osmium child, then reap the parent.
            try: os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            process.communicate()
            raise
    except (OSError,subprocess.TimeoutExpired) as error:
        raise ValueError(f'{label} konnte nicht ausgeführt werden: {error}') from error
    return process, output, errors


def write_pbf_rust_catalogue(paths, path, *, command, osmium_command='osmium',
                            filters=None, timeout=1800, phase_times=None,
                            diagram_wikidata_ids=None, region_bbox=None):
    """Native PBF catalogue export; process-group cleanup on timeout/interrupt."""
    import os
    from . import __version__
    from .pbf import REGIONAL_FILTER_EXPRESSIONS
    if os.name != 'posix': raise ValueError('Direkter PBF-Vergleich benötigt POSIX-Prozessgruppen')
    if not command or not _finite_number(timeout) or timeout <= 0:
        raise ValueError('Rust-Katalog benötigt Binary und positiven endlichen Timeout')
    if not paths: raise ValueError('Rust-PBF-Katalog benötigt Eingaben')
    paths = [str(Path(p).resolve(strict=True)) for p in paths]
    folds, spaces = unicode_name_contract()
    request = {'schema_version':4, 'paths':paths,'osmium_command':str(osmium_command),
        'filters':list(REGIONAL_FILTER_EXPRESSIONS if filters is None else filters),
        'generator':{'name':'osm-river-fahrplan','version':__version__},
        'region_bbox':region_bbox,
        'diagram_ids':None if diagram_wikidata_ids is None else sorted(diagram_wikidata_ids),
        'casefold':folds,'whitespace':spaces,
        'measure_phases':phase_times is not None}
    encoded = json.dumps(request, ensure_ascii=False, allow_nan=False)
    path = Path(path)
    if path.exists(): raise ValueError('Rust-Katalogausgabe existiert bereits')
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='catalogue-pbf-') as directory:
        temporary = Path(directory)/'catalogue.geojson'
        started = time.perf_counter()
        process, output, errors = _run_pbf_worker(
            command, '--pbf-output', temporary, encoded, timeout, 'Rust-PBF-Katalog')
        if phase_times is not None:
            phase_times['worker_call_seconds'] = time.perf_counter()-started
        if process.returncode:
            raise ValueError(f'Rust-PBF-Katalog fehlgeschlagen (Exit {process.returncode}): {errors[:1000]}')
        try: result = json.loads(output)
        except ValueError as error: raise ValueError('Rust-PBF-Katalog liefert ungültiges JSON') from error
        expected = {'schema_version','features','bytes','dataset_counts'}
        if phase_times is not None: expected.add('phase_seconds')
        if (type(result) is not dict or set(result) != expected
                or type(result['schema_version']) is not int or result['schema_version'] != 2
                or type(result['features']) is not int or result['features'] < 0
                or type(result['bytes']) is not int or not temporary.is_file()
                or result['bytes'] != temporary.stat().st_size or result['bytes'] <= 0):
            raise ValueError('Rust-PBF-Katalog liefert eine ungültige Exportbestätigung')
        counts = result['dataset_counts']
        if (type(counts) is not dict or set(counts) != {'nodes','ways','relations'}
                or any(type(v) is not int or v < 0 for v in counts.values())
                or result['features'] > counts['ways']+counts['relations']):
            raise ValueError('Rust-PBF-Katalog liefert ungültige Objektzahlen')
        if phase_times is not None:
            timings = result['phase_seconds']
            if (type(timings) is not dict or set(timings) != {'rust_receive_seconds',
                    'rust_grouping_seconds','rust_geometry_seconds','rust_file_seconds',
                    'rust_pbf_import_seconds'}
                    or any(not _finite_number(v) or v < 0 for v in timings.values())):
                raise ValueError('Rust-PBF-Katalog liefert ungültige Phasenzeiten')
            phase_times.update(timings)
        temporary.replace(path)
    return result



def write_pbf_rust_dataset(paths, path, *, command, osmium_command='osmium',
                           filters=None, timeout=1800):
    """Experimental full dataset proof artifact, never a production Python handoff."""
    import os
    from .pbf import REGIONAL_FILTER_EXPRESSIONS
    if os.name != 'posix': raise ValueError('Rust-PBF-Datensatz benötigt POSIX-Prozessgruppen')
    if not command or not _finite_number(timeout) or timeout <= 0:
        raise ValueError('Rust-PBF-Datensatz benötigt Binary und positiven endlichen Timeout')
    if not paths: raise ValueError('Rust-PBF-Datensatz benötigt Eingaben')
    paths = [str(Path(p).resolve(strict=True)) for p in paths]
    request = {'schema_version':5,'paths':paths,'osmium_command':str(osmium_command),
               'filters':list(REGIONAL_FILTER_EXPRESSIONS if filters is None else filters)}
    encoded = json.dumps(request,ensure_ascii=False,allow_nan=False)
    path = Path(path)
    if path.exists(): raise ValueError('Rust-PBF-Datensatzausgabe existiert bereits')
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='dataset-pbf-') as directory:
        temporary = Path(directory)/'dataset.json'
        process, output, errors = _run_pbf_worker(command,'--pbf-dataset-output',temporary,
            encoded,timeout,'Rust-PBF-Datensatz')
        if process.returncode:
            raise ValueError(f'Rust-PBF-Datensatz fehlgeschlagen (Exit {process.returncode}): {errors[:1000]}')
        try: result=json.loads(output)
        except ValueError as error: raise ValueError('Rust-PBF-Datensatz liefert ungültiges JSON') from error
        if (type(result) is not dict or set(result)!={'schema_version','dataset_counts','bytes'}
                or type(result['schema_version']) is not int or result['schema_version']!=1
                or type(result['bytes']) is not int or not temporary.is_file()
                or result['bytes']<=0 or result['bytes']!=temporary.stat().st_size):
            raise ValueError('Rust-PBF-Datensatz liefert eine ungültige Exportbestätigung')
        counts=result['dataset_counts']
        if (type(counts) is not dict or set(counts)!={'nodes','ways','relations'}
                or any(type(v) is not int or v<0 for v in counts.values())):
            raise ValueError('Rust-PBF-Datensatz liefert ungültige Objektzahlen')
        temporary.replace(path)
    return result
