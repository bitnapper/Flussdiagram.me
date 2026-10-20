#!/usr/bin/env python3
"""Profile the existing native core, keeping timed runs separate from cProfile."""
import argparse
import base64
import cProfile
import hashlib
import gzip
import importlib.util
import json
import math
import os
from pathlib import Path
import pstats
import statistics
import subprocess
import sys
import time
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
ANCHORS = ['Q1644', 'Q701512', 'Q89992007', 'Q316186', 'Q3346', 'Q562356', 'Q708857', 'Q161051']


def digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''): result.update(block)
    return result.hexdigest()


def save(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    temporary.replace(path)


def native_model_phases(river_details):
    """Preserve fresh batch timings before the incremental build replaces details.

    These are elapsed job phases, potentially overlapping across native workers.
    Their sum is neither batch wall time nor native CPU time.
    """
    jobs = []
    phases = {}
    for river in river_details:
        batch = river.get('native_model_batch')
        if batch is None:
            continue
        timings = batch['phase_seconds']
        if not isinstance(timings, dict) or any(
                not isinstance(name, str) or not name
                or type(seconds) not in (int, float)
                or not math.isfinite(seconds) or seconds < 0
                for name, seconds in timings.items()):
            raise ValueError('invalid native model phase timings')
        identity = river['wikidata_id']
        jobs.append(dict(river_id=identity, status=river['status'],
                         batch=batch['batch'], phase_seconds=timings))
        for name, seconds in timings.items():
            phases.setdefault(name, []).append((identity, seconds))
    ranked = []
    for name, values in phases.items():
        slowest = min(values, key=lambda item: (-item[1], item[0]))
        ranked.append(dict(phase=name, jobs=len(values),
            summed_seconds=math.fsum(seconds for _, seconds in values),
            median_seconds=statistics.median(seconds for _, seconds in values),
            max_seconds=slowest[1], slowest_river_id=slowest[0]))
    ranked.sort(key=lambda phase: (-phase['summed_seconds'], phase['phase']))
    return dict(scope='Elapsed per-job phases, including failed jobs with measured phases. '
                'Native workers may overlap: sums are not batch wall time or CPU time. '
                'Missing phases are unmeasured, not zero. All detailed rivers are included.',
                jobs=len(jobs), by_phase=ranked, rivers=jobs)


def selection(catalogue, count, excluded):
    if type(count) is not int or count < len(ANCHORS): raise ValueError('selection requires at least eight identities')
    rows = {}
    for feature in catalogue['features']:
        p = feature['properties']; g = feature['geometry']; identity = p.get('river_id') or p['wikidata_id']
        if g is None or identity in excluded: continue
        lines = [g['coordinates']] if g['type'] == 'LineString' else g['coordinates']
        kind = next((kind for kind in ('river', 'canal', 'stream') if kind in p['waterway_types']), 'other')
        rows[identity] = dict(river_id=identity, name=p['name'], waterway_types=p['waterway_types'],
                             geometry_complete=p['geometry_complete'], vertices=sum(len(line) for line in lines),
                             stratum=identity[0] + '/' + kind)
    if not all(identity in rows for identity in ANCHORS): raise ValueError('anchor absent from input catalogue')
    if len(rows) < count: raise ValueError('not enough eligible catalogue identities')
    chosen = [{**rows[identity], 'reason':'previous eight-river acceptance anchor'} for identity in ANCHORS]
    used = set(ANCHORS); groups = {}
    for row in rows.values():
        if row['river_id'] not in used: groups.setdefault(row['stratum'], []).append(row)
    queues = {}
    for key, group in groups.items():
        group.sort(key=lambda row: (-row['vertices'], row['river_id']))
        # First the largest, then median and smallest, followed by all remaining.
        positions = list(dict.fromkeys([0, len(group)//2, len(group)-1, *range(len(group))]))
        queues[key] = [group[i] for i in positions]
    while len(chosen) < count:
        progressed = False
        for key in sorted(queues):
            if not queues[key]: continue
            row = queues[key].pop(0); identity = row['river_id']
            if identity in used: continue
            chosen.append({**row, 'reason':'round-robin identity/type stratum; size-ranked quantile order'})
            used.add(identity); progressed = True
            if len(chosen) == count: break
        if not progressed: raise ValueError('selection exhausted')
    return chosen


def summarize(rows):
    groups = {}
    for row in rows:
        key = row['op'] + (':' + row['mode'] if row['mode'] else '')
        group = groups.setdefault(key, dict(operation=key, calls=0, errors=0, seconds=0.0,
                                            request_frame_bytes=0, response_frame_bytes=0))
        group['calls'] += 1; group['errors'] += row['error'] is not None
        for name in ('seconds', 'request_frame_bytes', 'response_frame_bytes'): group[name] += row[name]
    return sorted(groups.values(), key=lambda row: (-(row['request_frame_bytes'] + row['response_frame_bytes']), row['operation']))


def traced(original, rows):
    def operation(self, packet, **kwargs):
        self._measurement_send_bytes = self._measurement_receive_bytes = 0
        started = time.perf_counter(); error = None
        try: return original(self, packet, **kwargs)
        except BaseException as exception:
            error = type(exception).__name__; raise
        finally:
            rows.append(dict(op=packet['op'], mode=packet.get('mode'), river_id=packet.get('river_id'),
                seconds=time.perf_counter()-started, request_frame_bytes=self._measurement_send_bytes,
                response_frame_bytes=self._measurement_receive_bytes, error=error))
    return operation


def python_summary(profile):
    rows = []
    for (filename, line, name), (primitive, calls, own, cumulative, _) in pstats.Stats(profile).stats.items():
        path = Path(filename)
        try: filename = path.relative_to(ROOT).as_posix()
        except ValueError: filename = path.name if path.is_absolute() else filename
        rows.append(dict(file=filename, line=line, function=name, calls=calls,
                         primitive_calls=primitive, own_seconds=own, cumulative_seconds=cumulative))
    by_self = sorted(rows, key=lambda row: (-row['own_seconds'], row['file'], row['line']))
    return dict(top_self=by_self[:40], top_cumulative=sorted(rows, key=lambda row: -row['cumulative_seconds'])[:40],
                project_self=[row for row in by_self if row['file'].startswith('src/riverfahrplan/')][:60],
                interpretation='Blocking worker waits include Rust computation/transport; cumulative times overlap and must not be summed.')


def child(argv):
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--measurement', type=Path, required=True)
    parser.add_argument('--python-profile', type=Path)
    parser.add_argument('--legacy-qa-handoff', action='store_true')
    parser.add_argument('--legacy-publication-records', action='store_true')
    parser.add_argument('--legacy-geojson-handoff', action='store_true')
    parser.add_argument('--legacy-model-publication', action='store_true')
    parser.add_argument('--legacy-underground-preparation', action='store_true')
    parser.add_argument('--legacy-side-metadata-preparation', action='store_true')
    parser.add_argument('--python-cache-preparation', action='store_true')
    args, regional_args = parser.parse_known_args(argv)
    if regional_args[:1] == ['--']: regional_args.pop(0)
    helper = ROOT/'scripts/check-retained-waterbody-run.py'
    spec = importlib.util.spec_from_file_location('core_run_instrumentation', helper)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    from riverfahrplan.worker_session import RustWorkerSession
    from riverfahrplan.native_regional import RetainedRegionalIndex
    if args.legacy_underground_preparation or args.legacy_side_metadata_preparation:
        from riverfahrplan import worker_session
        configuration = worker_session.model_configuration
        def legacy_configuration(stage, **kwargs):
            result = configuration(stage, **kwargs)
            if stage == 'branches' and args.legacy_underground_preparation: result['reuse_underground'] = False
            if stage == 'side_networks' and args.legacy_side_metadata_preparation: result['reuse_metadata'] = False
            return result
        worker_session.model_configuration = legacy_configuration
    if args.python_cache_preparation:
        RetainedRegionalIndex._native_cache_preparation = False
    if args.legacy_model_publication:
        RetainedRegionalIndex._compact_native_publication = False
    if args.legacy_geojson_handoff:
        RetainedRegionalIndex._prepared_batch_geojson = False
    if args.legacy_publication_records:
        RetainedRegionalIndex._compact_publication_records = False
    if args.legacy_qa_handoff:
        from riverfahrplan import regional_model_batch
        regional_model_batch._PREPARE_NATIVE_QA = False
    rows = []; original = RustWorkerSession.operation
    profile = cProfile.Profile() if args.python_profile else None
    sys.argv = [str(helper), '--measurement', str(args.measurement), *regional_args]
    code = None; failure = None
    try:
        with patch.object(RustWorkerSession, 'operation', traced(original, rows)):
            if profile: profile.enable()
            code = module.main()
    except BaseException as exception:
        failure = type(exception).__name__; raise
    finally:
        if profile: profile.disable()
        value = json.loads(args.measurement.read_text()) if args.measurement.exists() else {'exit_code':code, 'failure':failure}
        value['all_rpc_operations'] = rows
        value['rpc_by_operation'] = summarize(rows)
        value['rpc_scope'] = 'Explicit session.operation frames, including JSON encode/decode, Rust/transport waits; startup/shutdown direct exchanges may be outside this scope.'
        if profile:
            profile.dump_stats(args.python_profile)
            value['python_profile'] = python_summary(profile)
        save(args.measurement, value)
    return code


def public_hashes(output):
    return {p.relative_to(output).as_posix():digest(p) for p in sorted(output.rglob('*'))
            if p.is_file() and not p.name.startswith(('.', 'build-'))}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if '--child' in argv: return child(argv)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pbf-input', type=Path, required=True)
    parser.add_argument('--rust-command', type=Path, required=True)
    parser.add_argument('--osmium-command', type=Path, required=True)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--create-selection', type=Path)
    choice.add_argument('--selection', type=Path)
    parser.add_argument('--count', type=int, default=32)
    parser.add_argument('--work-dir', type=Path)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--runs', type=int, default=3)
    parser.add_argument('--with-python-profile', action='store_true')
    parser.add_argument('--legacy-qa-handoff', action='store_true')
    parser.add_argument('--legacy-publication-records', action='store_true')
    parser.add_argument('--legacy-geojson-handoff', action='store_true')
    parser.add_argument('--legacy-model-publication', action='store_true')
    parser.add_argument('--legacy-underground-preparation', action='store_true')
    parser.add_argument('--legacy-side-metadata-preparation', action='store_true')
    parser.add_argument('--python-cache-preparation', action='store_true',
                        help='Reference preparation with the same source, binary and cache signatures')
    args = parser.parse_args(argv)
    if args.runs < 1: parser.error('--runs must be positive')
    if args.count < len(ANCHORS): parser.error('--count must be at least eight')
    pbf = args.pbf_input.resolve(strict=True); worker = args.rust_command.resolve(strict=True); osmium = args.osmium_command.resolve(strict=True)
    inputs = dict(bytes=pbf.stat().st_size, sha256=digest(pbf))
    protected = {pbf, worker, osmium}
    if args.create_selection and args.create_selection.resolve() in protected: raise ValueError('selection output overlaps an input')
    if args.report and args.report.resolve() in protected | ({args.selection.resolve()} if args.selection else set()): raise ValueError('report overlaps an input/selection')
    if args.create_selection:
        from riverfahrplan.worker_session import RustWorkerSession
        from riverfahrplan.build_deferrals import DEFERRALS
        with RustWorkerSession(worker, cache_limit_bytes=6144*1024**2) as session:
            session.import_pbf('profile-selection', [pbf], osmium_command=osmium, preserve_tag_order=True)
            catalogue, _ = session.dataset_catalogue('profile-selection')
            session.drop('profile-selection')
        rivers = selection(catalogue, args.count, DEFERRALS)
        save(args.create_selection, dict(schema_version=1, input=inputs, worker_sha256=digest(worker),
            catalogue_features=len(catalogue['features']), method='Eight pinned acceptance anchors, then round-robin Q/R/W x river/canal/stream/other with largest/median/smallest quantile order. Incomplete geometry is retained.',
            excluded_explicit_deferrals=sorted(DEFERRALS), river_ids=[row['river_id'] for row in rivers], rivers=rivers))
        print(f'Selection: {len(rivers)} rivers', flush=True); return 0
    if args.work_dir is None or args.report is None: parser.error('--selection requires --work-dir and --report')
    selected = json.loads(args.selection.read_text())
    ids = selected.get('river_ids')
    import re
    if (selected.get('schema_version') != 1 or selected.get('input') != inputs or type(ids) is not list or not ids
            or any(type(i) is not str or not re.fullmatch(r'(?:Q[0-9A-Za-z_-]+|[RW][1-9][0-9]*)',i) for i in ids)
            or len(ids) != len(set(ids))): raise ValueError('selection/input mismatch or invalid/duplicate IDs')
    args.work_dir.mkdir(parents=True, exist_ok=False)
    from riverfahrplan.build_cache import generator_digest, backend_fingerprint
    source_paths = ['scripts/profile-native-core.py', 'scripts/check-retained-waterbody-run.py']
    sources = {p:digest(ROOT/p) for p in source_paths}; generator = generator_digest()
    backend = backend_fingerprint({'model':'native','areas':'rust','tiles':'rust'}, worker)
    worker_hash = digest(worker); osmium_hash = digest(osmium); selection_hash = digest(args.selection)
    proof = dict(schema_version=1, completed=False, timed_pairs=args.runs, input=inputs, selection=selected,
        worker_sha256=worker_hash, osmium_sha256=osmium_hash, source_files_sha256=sources,
        generator_sha256=generator, backends=backend, runs=[],
        underground_preparation='per-query' if args.legacy_underground_preparation else 'per-river',
        side_metadata_preparation='per-group' if args.legacy_side_metadata_preparation else 'per-river',
        model_publication='legacy-full-model' if (args.legacy_model_publication or args.legacy_geojson_handoff
            or args.legacy_publication_records or args.legacy_qa_handoff or args.python_cache_preparation) else 'compact-native',
        geojson_handoff='legacy' if (args.legacy_geojson_handoff or args.legacy_publication_records
            or args.legacy_qa_handoff or args.python_cache_preparation) else 'prepared-native',
        publication_records='legacy-full' if args.legacy_publication_records else 'model-dependencies',
        qa_handoff='legacy' if args.legacy_qa_handoff else 'prepared-native',
        cache_preparation='python-reference' if args.python_cache_preparation else 'native',
        design='Paired fresh-output/incremental runs, same site directory within each pair; optional separate cProfile diagnostic. No before/after optimization claim.',
        timing_scope='Instrumented regional.main; process startup/imports and parent hash/verification excluded. No imposed cold OS page cache.',
        limitations=['One region and stratified selection, not full Harz/Germany.', 'RPC duration includes native computation and transport; not Python-only CPU.',
                     'Sampled process-tree RSS may count shared pages multiple times.', 'cProfile is a separate diagnostic, excluded from timing medians.'])
    save(args.report, proof); expected = None
    def unchanged():
        if (digest(worker)!=worker_hash or digest(osmium)!=osmium_hash or digest(pbf)!=inputs['sha256']
                or digest(args.selection)!=selection_hash or generator_digest()!=generator
                or {p:digest(ROOT/p) for p in source_paths}!=sources): raise ValueError('profile inputs/source changed')
    schedule = [(pair, mode) for pair in range(1,args.runs+1) for mode in ('fresh','incremental')]
    if args.with_python_profile: schedule.append((0,'python-profile'))
    for pair, mode in schedule:
        unchanged()
        directory = args.work_dir/(f'pair-{pair}' if pair else 'diagnostic')
        directory.mkdir(exist_ok=True); output = directory/'site'
        measurement = directory/(mode+'.json'); log = directory/(mode+'.log')
        command = [sys.executable,str(Path(__file__).resolve()),'--child','--measurement',str(measurement)]
        if args.python_cache_preparation: command.append('--python-cache-preparation')
        if args.legacy_qa_handoff: command.append('--legacy-qa-handoff')
        if args.legacy_publication_records: command.append('--legacy-publication-records')
        if args.legacy_geojson_handoff: command.append('--legacy-geojson-handoff')
        if args.legacy_model_publication: command.append('--legacy-model-publication')
        if args.legacy_underground_preparation: command.append('--legacy-underground-preparation')
        if args.legacy_side_metadata_preparation: command.append('--legacy-side-metadata-preparation')
        if mode=='python-profile': command += ['--python-profile',str(directory/'python.pstats')]
        command += ['--pbf-input',str(pbf),'--output',str(output),'--osmium-command',str(osmium),
            '--rust-command',str(worker),'--jobs','1','--layout-preset','metro','--model-backend','native',
            '--regional-backend','native','--structural-qa-backend','rust','--areas-backend','rust',
            '--native-cache-mib','6144','--native-model-batch-size','4','--native-model-workers','2','--quiet']
        if mode=='incremental': command.append('--incremental')
        command += [arg for identity in ids for arg in ('--wikidata-id',identity)]
        with log.open('w') as stream: completed = subprocess.run(command,cwd=ROOT,env={**os.environ,'PYTHONPATH':str(ROOT/'src')},stdout=stream,stderr=subprocess.STDOUT)
        if completed.returncode: raise RuntimeError(f'{mode} failed; inspect {log}: {log.read_text()[-2500:]}')
        raw = measurement.read_bytes(); value = json.loads(raw)
        if value['exit_code']!=0 or value['memory']['guard_triggered'] or not value['all_workers_exited']: raise ValueError('failed run/worker/guard')
        if any(output.rglob('.riverfahrplan-*')): raise ValueError('staging remnants')
        hashes = public_hashes(output)
        if expected is None: expected = hashes; proof['public_files_sha256'] = expected
        if hashes != expected: raise ValueError(f'{mode}: public output changed')
        metrics = json.loads((output/'build-metrics.json').read_text())
        report = json.loads((output/'build-report.json').read_text())
        summary = report['summary']
        if mode=='incremental':
            prior = next(row for row in proof['runs'] if row['pair']==pair and row['mode']=='fresh')
            if summary['reused_rivers']!=prior['summary']['rendered_rivers']: raise ValueError('incremental cache misses among previously rendered rivers')
        elif summary['reused_rivers']!=0: raise ValueError('fresh output unexpectedly reused rivers')
        packed = zlib.compress(raw,9)
        row = dict(pair=pair, mode=mode, cli_seconds=value['cli_seconds'], summary=summary,
            failures=[r for r in report['rivers'] if r['status']!='ok'], memory=value['memory'],
            public_file_count=len(hashes), public_bytes_equal=True, rpc_by_operation=value['rpc_by_operation'],
            metrics={k:v for k,v in metrics.items() if k!='rivers'},
            trace_encoding='zlib+base64 of original UTF-8 JSON measurement', trace_sha256=hashlib.sha256(raw).hexdigest(),
            trace_zlib_base64=base64.b64encode(packed).decode('ascii'))
        assert zlib.decompress(base64.b64decode(row['trace_zlib_base64']))==raw
        river_details = json.loads(gzip.decompress((output/'build-metrics-details.json.gz').read_bytes()))['rivers']
        row['native_model_phases'] = native_model_phases(river_details)
        publication_files = [r['native_model_batch']['publication_records'] for r in river_details
            if r.get('native_model_batch', {}).get('publication_records')]
        row['publication_record_files'] = dict(files=len(publication_files),
            bytes=sum(r['bytes'] for r in publication_files), chunks=sum(r['chunks'] for r in publication_files),
            counts={k:sum(r['counts'][k] for r in publication_files) for k in ('node_ids','way_ids','relation_ids')},
            scope='Per-river native batch handoff files in measured metrics; excludes final regional publication view.')
        geojson_files = [r['native_model_batch']['prepared_geojson_bytes'] for r in river_details
            if 'prepared_geojson_bytes' in r.get('native_model_batch', {})]
        row['prepared_geojson_files'] = dict(files=len(geojson_files), bytes=sum(geojson_files))
        if 'python_profile' in value: row['python_profile'] = value['python_profile']
        proof['runs'].append(row); save(args.report,proof)
        print(pair,mode,round(row['cli_seconds'],3),summary['rendered_rivers'],summary['reused_rivers'],len(hashes),flush=True)
    unchanged()
    proof['medians'] = {mode:dict(cli_seconds=statistics.median(r['cli_seconds'] for r in proof['runs'] if r['mode']==mode),
        peak_rss_bytes=statistics.median(r['memory']['peak_rss_bytes'] for r in proof['runs'] if r['mode']==mode)) for mode in ('fresh','incremental')}
    proof['completed']=True;save(args.report,proof);print(json.dumps(proof['medians']),flush=True);return 0


if __name__ == '__main__': raise SystemExit(main())
