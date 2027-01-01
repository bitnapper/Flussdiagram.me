"""Whole-build official catchment audits/imports, independent of PBFs and rendering."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import csv
from datetime import date
import io
from hashlib import sha256
import json
from pathlib import Path
import re
import time
from shapely.errors import GEOSException

from .detail_io import detail_path, read_json
from .catchments import download_nlwkn, prepare_catchment, publish_catchment, _code, _write_json, NLWKN
from .wikidata_gkz import build_candidates, _codes, _name, _source_valid, _wikidata_ids, REASONS
from . import catchment_de


def _file_hash(path):
    digest = sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _implementation_hash():
    return sha256(''.join(_file_hash(Path(__file__).with_name(name)) for name in
                          ('catchments.py','catchment_batch.py','wikidata_gkz.py','catchment_de.py')).encode()).hexdigest()


def _input_hash(model, code, source_hash, implementation):
    records = [{'object_type':r.get('object_type'),'osm_id':r.get('osm_id'),'roles':r.get('roles'),
                'tags':{k:r.get('tags', {}).get(k) for k in ('ref:fgkz','wikidata')}}
               for r in model.get('metadata', {}).get('osm_objects', [])]
    keys = ('kind','label','way_id','way_ids','relation_id','wikidata_id','junction_node_id')
    branches = [{k:b.get(k) for k in keys} for b in model.get('branches', [])]
    value = {'name':model.get('name'),'wikidata_id':model.get('wikidata_id'),'river_id':model.get('river_id'),
             'records':records,'branches':branches,'gkz':code,'source':source_hash,'implementation':implementation}
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _validate_data(data, geometry):
    if not isinstance(data, dict) or data.get('type') != 'FeatureCollection' or not isinstance(data.get('features'), list):
        raise ValueError('Invalid NLWKN cache')
    if not _source_valid(data.get('source', {})) or data['source'].get('url') != NLWKN:
        raise ValueError('NLWKN cache requires source, license and retrieval date')
    if geometry and data.get('selection', {}).get('geometry') is False:
        raise ValueError('Attribute-only cache cannot supply catchment polygons')
    for feature in data['features']:
        if not isinstance(feature, dict) or not isinstance(feature.get('properties'), dict):
            raise ValueError('Invalid NLWKN feature')
    if geometry and data['features'] and not any(isinstance(f.get('geometry'), dict) for f in data['features']):
        raise ValueError('Catchment import requires polygons, not attribute-only data')
    return data


def cached_data(cache, geometry, refresh, progress):
    cache = Path(cache)
    path = cache if geometry else cache.with_suffix('.inventory.json')
    # A complete geometry cache also supplies the inventory without another fetch.
    available = path if path.exists() else (cache if not geometry and cache.exists() else None)
    if available and not refresh:
        progress(f'NLWKN: verwende Cache {available}')
        data = _validate_data(json.loads(available.read_text(encoding='utf-8')), geometry)
        data['_cache_hash'] = _file_hash(available)
        return data
    progress('NLWKN: lade gesamten amtlichen Datenbestand ' + ('mit Polygonen …' if geometry else '(nur Attribute) …'))
    data = _validate_data(download_nlwkn(geometry=geometry, progress=progress), geometry)
    _write_json(path, data)
    if geometry:
        inventory = {**data, 'features':[{'type':'Feature', 'properties':f['properties']} for f in data['features']],
                     'selection':{**data.get('selection', {}), 'geometry':False}}
        _write_json(cache.with_suffix('.inventory.json'), inventory)
    data['_cache_hash'] = _file_hash(path)
    return data


def _model_ids(output):
    manifest = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
    if not isinstance(manifest.get('rivers'), list):
        raise ValueError('Manifest requires a river list')
    ids = set()
    for entry in manifest['rivers']:
        if entry.get('entity_kind') == 'waterbody':
            continue
        river_id = entry.get('river_id') or entry.get('wikidata_id')
        if not isinstance(river_id, str) or not re.fullmatch(r'[QRW][1-9][0-9]*', river_id):
            raise ValueError('Invalid river identity in manifest')
        ids.add(river_id)
    return sorted(ids)


def _read_model(output, river_id):
    path = detail_path(output / 'rivers' / river_id / 'river.json')
    if not path.resolve().is_relative_to(output.resolve()):
        raise ValueError('River path escapes output directory')
    model = read_json(path)
    if not isinstance(model, dict):
        raise ValueError('Invalid river model')
    if (model.get('river_id') or model.get('wikidata_id')) != river_id:
        raise ValueError('River identity mismatch')
    return model


def _csv(rows, fields):
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction='ignore')
    writer.writeheader()
    for row in rows:
        values = {key:(';'.join(map(str, value)) if isinstance(value, list) else value) for key, value in row.items()}
        writer.writerow({key:("'" + str(value) if str(value).lstrip().startswith(('=', '+', '-', '@')) else value)
                         for key, value in values.items()})
    return buffer.getvalue()


def run_batch(output, cache=catchment_de.DEFAULT_CACHE, refresh=False, input_path=None,
              audit_only=False, jobs=1, progress=None, use_bfg=None, spatial_review=False):
    """Audit all official codes and all manifest rivers; import only exact matches.

    Workers prepare polygons; the parent alone publishes and updates the index.
    At most twice the worker count is pending to bound result memory.
    """
    progress = progress or (lambda message: None)
    if not isinstance(jobs, int) or not 1 <= jobs <= 32:
        raise ValueError('Catchment jobs must be between 1 and 32')
    output = Path(output)
    if use_bfg is None:
        use_bfg = input_path is None
    if spatial_review and not use_bfg:
        raise ValueError('Die räumliche Vorprüfung erfordert Catchment-DE')
    archive = catchment_de.archive_path(cache) if use_bfg else None
    if Path(archive or cache).resolve().is_relative_to(output.resolve()):
        raise ValueError('Catchment cache must be outside the published build directory')
    ids = _model_ids(output)
    started = time.perf_counter()
    if use_bfg:
        if input_path:
            archive = Path(input_path)
        elif refresh or not archive.exists():
            catchment_de.download_archive(archive, progress)
        progress(f'Catchment-DE: verwende {archive}')
        data = {'features': catchment_de.read_inventory(archive), 'source': catchment_de.source_for(archive),
                '_cache_hash': _file_hash(archive)}
    elif input_path:
        data = _validate_data(json.loads(Path(input_path).read_text(encoding='utf-8')), not audit_only)
        data['_cache_hash'] = _file_hash(input_path)
    else:
        data = cached_data(cache, not audit_only, refresh, progress)
    by_code, by_name, source_issues = defaultdict(list), defaultdict(set), []
    for feature in data['features']:
        p = feature['properties']
        try:
            code = _code(p.get('gkz'))
        except ValueError:
            source_issues.append({'objectid':p.get('objectid'),'name':p.get('gew_name'), 'gkz':p.get('gkz'),
                                  'reason':'missing_or_invalid_official_basin_code'})
            continue
        if str(p.get('gwz', '')) == code:
            by_code[code].append(feature)
            if _name(p.get('gew_name')):
                by_name[_name(p['gew_name'])].add(code)
    rows, eligible, model_names, candidates = [], [], defaultdict(set), {}
    state_path = output / 'catchments-state.json'
    state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() and not audit_only else {'schema_version':1,'rivers':{}}
    if state.get('schema_version') != 1 or not isinstance(state.get('rivers'), dict):
        raise ValueError('Unsupported catchment state')
    index_path = output / 'catchments-index.json'
    current_index = json.loads(index_path.read_text(encoding='utf-8')) if index_path.exists() and not audit_only else {'rivers':{}}
    implementation = _implementation_hash() if not audit_only else None
    minimal = {'source':data['source'], 'features':[]}
    for position, river_id in enumerate(ids, 1):
        row = {'river_id':river_id, 'name':'', 'gkz':'', 'status':'review', 'reason':'',
               'coverage':'', 'source_retrieved':data['source']['retrieved'], 'name_candidates':[],
               'official_name':'', 'source_url':'', 'explanation':''}
        try:
            model = _read_model(output, river_id)
            row['name'] = model.get('name') or ''
            model_names[_name(row['name'])].add(river_id)
            records = [r for r in model.get('metadata', {}).get('osm_objects', [])
                       if r.get('object_type') in {'way','relation'} and 'main' in r.get('roles', [])]
            codes = _codes(records)
            if use_bfg:
                normalized = sorted({value[3:] if re.fullmatch(r'DE:[1-9][0-9]{0,14}', value) else value
                                     for value in codes})
                if normalized != codes or len(codes) > 1:
                    row['original_osm_codes'] = codes
                codes = normalized
            row['name_candidates'] = sorted(by_name.get(_name(row['name']), set()))
            candidate_source = {'source':data['source'], 'features':[]}
            if len(codes) == 1:
                candidate_source['features'] = by_code.get(codes[0], [])
            if not use_bfg and (row['name_candidates'] or candidate_source['features']):
                candidate = build_candidates(candidate_source, {**model, 'branches':[]}, codes[0] if len(codes) == 1 else '')[0]
                candidates[river_id] = {**candidate, 'river_id':river_id}
                row['official_name'] = candidate['official'].get('gew_name') or ''
                row['source_url'] = candidate['source'].get('record_url') or ''
            if len(codes) != 1:
                row.update(reason='missing_or_conflicting_osm_code')
            else:
                row['gkz'] = codes[0]
                try:
                    _code(codes[0])
                except ValueError:
                    row.update(reason='invalid_osm_code')
                else:
                    if codes[0] not in by_code:
                        row.update(status='not_covered', reason='no_exact_official_watercourse_record')
                    else:
                        minimal['features'] = by_code[codes[0]]
                        target = {**model, 'branches':[]}
                        if use_bfg:
                            matching_names = {item['properties']['gew_name'] for item in minimal['features']}
                            identities = _wikidata_ids(records)
                            if identities and (len(identities) > 1 or
                                               (model.get('wikidata_id') and identities != {model['wikidata_id']})):
                                reason = 'conflicting_osm_wikidata_identity'
                            elif not _name(row['name']) or _name(row['name']) not in {_name(name) for name in matching_names}:
                                reason = 'official_name_mismatch'
                            else:
                                reason = 'exact_osm_code_and_named_official_gwz'
                            row.update(official_name=' / '.join(sorted(matching_names)), source_url=catchment_de.FEED)
                            confirmed = reason == 'exact_osm_code_and_named_official_gwz'
                        else:
                            evidence = build_candidates(minimal, target, codes[0])[0]
                            reason, confirmed = evidence['reason'], evidence['confirmation'] == 'confirmed'
                        row['reason'] = reason
                        if confirmed:
                            row.update(status='confirmed')
                            if not audit_only:
                                row['input_fingerprint'] = _input_hash(model, codes[0], data.get('_cache_hash', ''), implementation)
                            eligible.append((river_id, codes[0]))
            rows.append(row)
        except (OSError, ValueError, TypeError, KeyError) as error:
            row.update(status='error', reason=str(error)); rows.append(row)
        if position % 1000 == 0:
            progress(f'GKZ-Prüfung: {position}/{len(ids)} Gewässer …')
    # Same code on multiple diagrams is ambiguous; never silently choose one.
    grouped = defaultdict(list)
    for row in rows:
        if row['status'] == 'confirmed':
            grouped[row['gkz']].append(row)
    for items in grouped.values():
        if len(items) > 1:
            for row in items:
                row.update(status='review', reason='multiple_build_rivers_for_one_code')
                if row['river_id'] in candidates:
                    candidates[row['river_id']].update(confirmation='review', reason='multiple_build_rivers_for_one_code')
    eligible = [(row['river_id'], row['gkz']) for row in rows if row['status'] == 'confirmed']
    if not audit_only:
        for row in rows:
            if row['status'] != 'confirmed':
                continue
            previous = state['rivers'].get(row['river_id'], {})
            relative = current_index.get('rivers', {}).get(row['river_id'])
            if relative and relative == previous.get('path') and previous.get('input_fingerprint') == row.get('input_fingerprint'):
                if not re.fullmatch(re.escape(f'catchments/{row["river_id"]}-') + r'[a-f0-9]{16}\.geojson', relative):
                    raise ValueError('Invalid cached catchment path')
                path = output / relative
                if not path.resolve().is_relative_to(output.resolve()):
                    raise ValueError('Cached catchment path escapes output directory')
                if path.is_file():
                    stat = path.stat()
                    if (stat.st_size == previous.get('size') and stat.st_mtime_ns == previous.get('mtime_ns')
                            and relative.endswith(f'-{_file_hash(path)[:16]}.geojson')):
                        row.update(status='reused', coverage=previous['coverage'], path=relative)
        eligible = [(row['river_id'], row['gkz']) for row in rows if row['status'] == 'confirmed']
        selected = {code for _, code in eligible}
        features = defaultdict(list)
        polygons = catchment_de.read_polygons(archive, selected) if use_bfg else data['features']
        for feature in polygons:
            code = str(feature['properties']['gkz'])
            for end in range(1, len(code) + 1):
                if code[:end] in selected:
                    features[code[:end]].append(feature)
        row_index = {row['river_id']:row for row in rows}
        def prepare(item):
            river_id, code = item
            try:
                model = _read_model(output, river_id)
                subset = {'type':'FeatureCollection', 'source':data['source'], 'features':features[code]}
                result = prepare_catchment(subset, model, code)
                result['import_mode'] = 'batch_catchment_de' if use_bfg else 'batch_nlwkn'
                return river_id, result, None
            except (OSError, ValueError, TypeError, KeyError, GEOSException) as error:
                return river_id, None, str(error)
        def publish(result):
            river_id, collection, error = result
            row = row_index[river_id]
            try:
                if error:
                    row.update(status='error', reason=error)
                else:
                    path = publish_catchment(output, river_id, collection)
                    row.update(status='imported', coverage=collection['coverage'], path=str(path.relative_to(output)))
                    stat = path.stat()
                    state['rivers'][river_id] = {'input_fingerprint':row['input_fingerprint'], 'path':row['path'],
                                                 'coverage':row['coverage'], 'size':stat.st_size, 'mtime_ns':stat.st_mtime_ns}
            except (OSError, ValueError) as error:
                row.update(status='error', reason=str(error))
        progress(f'Einzugsgebiete: {len(eligible)} eindeutige Zuordnungen, {jobs} Worker …')
        if jobs == 1:
            for item in eligible:
                publish(prepare(item))
        elif eligible:
            with ThreadPoolExecutor(max_workers=jobs) as executor:
                remaining = iter(eligible)
                pending = {executor.submit(prepare, item) for item in [next(remaining, None) for _ in range(jobs * 2)] if item}
                while pending:
                    done, pending = wait(pending, return_when=FIRST_COMPLETED)
                    for future in done:
                        publish(future.result())
                        item = next(remaining, None)
                        if item:
                            pending.add(executor.submit(prepare, item))
        # Invalidate obsolete automatic imports; preserve explicit/manual ones.
        index_path = output / 'catchments-index.json'
        if index_path.exists():
            index = json.loads(index_path.read_text(encoding='utf-8'))
            if index.get('schema_version') != 1 or not isinstance(index.get('rivers'), dict):
                raise ValueError('Unsupported catchment index')
            changed = False
            for row in rows:
                river_id = row['river_id']
                relative = index['rivers'].get(river_id)
                if row['status'] in {'imported','reused'} or not relative:
                    continue
                if not isinstance(relative, str) or not re.fullmatch(re.escape(f'catchments/{river_id}-') + r'[a-f0-9]{16}\.geojson', relative):
                    raise ValueError('Invalid prior catchment path')
                prior_path = output / relative
                if not prior_path.resolve().is_relative_to(output.resolve()):
                    raise ValueError('Prior catchment path escapes output directory')
                prior = json.loads(prior_path.read_text(encoding='utf-8'))
                if prior.get('import_mode') in {'batch_nlwkn', 'batch_catchment_de'}:
                    del index['rivers'][river_id]
                    row['previous_import'] = 'unpublished'
                    state['rivers'].pop(river_id, None)
                    changed = True
                else:
                    row['previous_import'] = 'manual_import_retained'
            if changed:
                _write_json(index_path, index)
        _write_json(state_path, state)
    matches = defaultdict(list)
    for row in rows:
        if row['status'] in {'confirmed','imported','reused'}:
            matches[row['gkz']].append(row['river_id'])
    spatial_summary = None
    if spatial_review:
        from .catchment_spatial_review import add_spatial_review
        progress('Catchment-DE: prüfe die Mündungslage bei fehlenden amtlichen Namen …')
        spatial_summary = add_spatial_review(output, archive, rows)
        progress(f'Räumliche Vorprüfung: {spatial_summary}')
    official_rows = []
    for code, items in sorted(by_code.items()):
        names = sorted({str(f['properties'].get('gew_name') or '') for f in items})
        suggestions = sorted({river_id for name in names for river_id in model_names.get(_name(name), set())})
        official_rows.append({'gkz':code, 'names':names, 'build_ids':matches[code], 'name_candidates':suggestions,
                              'status':'matched' if matches[code] else ('review' if suggestions else 'not_in_build')})
    report = {'schema_version':1, 'status':'completed', 'source':data['source'],
              'scope':'catchment_de' if use_bfg else 'whole_nlwkn_layer' if data.get('selection', {}).get('where') == '1=1' else 'provided_file',
              'audit_only':audit_only, 'jobs':jobs, 'seconds':round(time.perf_counter() - started, 3),
              'summary':dict(Counter(row['status'] for row in rows)),
              'coverage_summary':dict(Counter(row['coverage'] for row in rows if row['status'] in {'imported','reused'})),
              'official_summary':dict(Counter(row['status'] for row in official_rows)),
              'rivers':rows, 'official_rivers':official_rows,
              'source_issues':source_issues,
              'source_issue_count':len(source_issues),
              'gkz_candidates':list(candidates.values())}
    if spatial_summary is not None:
        report['spatial_review_summary'] = spatial_summary
    messages = {
        'multiple_build_rivers_for_one_code':'Mehrere Build-Gewässer tragen dieselbe GKZ; Zuordnung prüfen.',
        'no_exact_official_watercourse_record':'Kein passender amtlicher Gewässerkennzahl-Datensatz im Abruf; keine Aussage über die tatsächliche Landeszugehörigkeit.',
        'invalid_osm_code':'Die gespeicherte OSM-Kennzahl ist ungültig.',
        'exact_osm_code_and_named_official_gwz':'OSM-Kennzahl und amtliche Gewässerkennzahl stimmen mit dem Gewässernamen überein.',
    }
    for row in rows:
        row['explanation'] = messages.get(row['reason'], REASONS.get(row['reason'], str(row['reason'])))
        if row['reason'] == 'official_name_mismatch':
            row['explanation'] += f' Diagramm: {row["name"]}; amtlicher Datensatz zur gespeicherten GKZ: {row["official_name"]}.'
        if row['name_candidates'] and row['status'] in {'review','not_covered'}:
            row['explanation'] += ' Amtliche Namenstreffer zur Prüfung: ' + ', '.join(row['name_candidates']) + '; keine bestätigte Zuordnung.'
    _write_json(output / 'catchments-report.json', report)
    (output / 'catchments-audit.csv').write_text(_csv(rows, ['river_id','name','gkz','status','reason','explanation','official_name','source_url','coverage','name_candidates','source_retrieved','original_osm_codes']), encoding='utf-8')
    (output / 'catchments-official.csv').write_text(_csv(official_rows, ['gkz','names','status','build_ids','name_candidates']), encoding='utf-8')
    progress('GKZ-Prüfung: ' + ', '.join(f'{key}={value}' for key, value in sorted(report['summary'].items())))
    progress(f'Amtlicher Bestand: {len(official_rows)} Gewässerkennzahlen; {len(source_issues)} Datensätze ohne verwendbare Gebietskennzahl')
    progress(f'Berichte: {output / "catchments-report.json"}, catchments-audit.csv, catchments-official.csv')
    return report

