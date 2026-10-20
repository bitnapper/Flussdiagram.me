"""Opt-in native regional batches; publication and cache contracts stay shared."""
import sys
import time
from uuid import uuid4
from pathlib import Path
from tempfile import TemporaryDirectory
from .publication_file_rust import _read

from .build_cache import STATE_FILE

# Private control for measuring the previous QA handoff with identical binaries.
_PREPARE_NATIVE_QA = True


def render_regional_model_batches(identities, size, region, *, workers=1, prepare, cached, failed,
        record, report_completion, progress, names, output_dir, layout_preset,
        vertical_scale, stylesheet_path, standalone_svg, render_case, batches):
    """Hold at most one chunk of adapter datasets and completed native models.

    Only uncached, nondeferred jobs enter Rust. Record public results in request
    order. The context owns only successful batch handles, never caller handles.
    """
    for offset in range(0, len(identities), size):
        with TemporaryDirectory(prefix="riverfahrplan-batch-publication-") as publication_dir:
            entries = []
            for position, identity in enumerate(identities[offset:offset+size], start=offset+1):
                progress(f'[{position}/{len(identities)}] {names.get(identity) or identity} ({identity})')
                started = time.perf_counter()
                entry = {'identity':identity, 'payload':None}
                try:
                    entry['dataset'], entry['links'] = prepare(identity)
                    entry['payload'] = cached(identity)
                    if entry['payload'] is None:
                        (output_dir/'rivers'/identity/STATE_FILE).unlink(missing_ok=True)
                except Exception as error:
                    entry['payload'] = failed(identity, error)
                entry['preparation'] = time.perf_counter()-started
                entries.append(entry)
            pending = [entry for entry in entries if entry['payload'] is None]
            owned = []
            batch_error = None
            try:
                if pending:
                    prepare_qa = region.native_preparation and _PREPARE_NATIVE_QA
                    prepare_publication = getattr(region, "compact_publication", False)
                    prepare_geojson = prepare_publication and getattr(region, "_prepared_batch_geojson", False)
                    prepare_metadata = prepare_geojson and getattr(region, "_prepared_batch_metadata", False)
                    prefix = 'regional-model-'+uuid4().hex
                    jobs = [{'river_id':entry['identity'], 'save_as':f'{prefix}-{index}'}
                            for index, entry in enumerate(pending)]
                    if prepare_publication:
                        for number, job in enumerate(jobs):
                            job['publication'] = {'output_path':str(Path(publication_dir)/f'{number}.jsonl'),
                                'record_limit_bytes':region.session._response_limit}
                            if prepare_geojson:
                                job['publication']['geojson_output_path'] = str(Path(publication_dir)/f'{number}.geojson')
                            if prepare_metadata:
                                job['publication']['metadata_output_path'] = str(Path(publication_dir)/f'{number}.metadata.json')
                    links = {wid:identity for entry in pending for wid,identity in entry['links'].items()}
                    started = time.perf_counter()
                    batch_number = len(batches)+1
                    try:
                        response = region.session.dataset_regional_model_batch(
                            region.key, jobs, way_river_ids=links, include_graph=True,
                            **({'workers':workers} if workers > 1 else {}),
                            **({'prepare_qa':True} if prepare_qa else {}),
                            **({'prepare_publication':True} if prepare_publication else {}),
                            **({'prepare_geojson':True} if prepare_geojson else {}),
                            **({'prepare_metadata':True} if prepare_metadata else {}))
                        if prepare_qa and response.get('schema_version') != (123 if prepare_metadata else 120 if prepare_geojson else 119 if prepare_publication else 118):
                            raise ValueError('Native QA batch returned an unexpected schema')
                        rows = response['jobs']
                        if len(rows) != len(jobs):
                            raise ValueError('Native batch returned a different number of jobs')
                        # Claim every acknowledged result before validating QA, so a
                        # malformed early finding cannot strand later batch handles.
                        for job, row in zip(jobs, rows):
                            if row.get('status') == 'ok' and row.get('retained', {}).get('key') == job['save_as']:
                                owned.append(job['save_as'])
                        for entry, job, row in zip(pending, jobs, rows):
                            if row['river_id'] != job['river_id'] or row['status'] not in {'ok','error'}:
                                raise ValueError('Native batch returned an unexpected river or status')
                            if row['status'] == 'ok':
                                if row['retained']['key'] != job['save_as']:
                                    raise ValueError('Native batch returned an unexpected result key')
                                entry['model_key'] = job['save_as']
                                if prepare_qa:
                                    if type(row.get('qa')) is not dict:
                                        raise ValueError('Native batch omitted prepared QA')
                                    entry['prepared_qa'] = row['qa']
                                if prepare_publication:
                                    entry['dataset'] = _read(Path(job['publication']['output_path']),
                                        row['publication'], job['save_as'], region.session._response_limit)
                                if prepare_geojson:
                                    entry['prepared_geojson'] = {'path':Path(job['publication']['geojson_output_path']), 'ack':row['geojson']}
                                if prepare_metadata:
                                    entry['prepared_metadata'] = {'path':Path(job['publication']['metadata_output_path']), 'ack':row['metadata']}
                            else:
                                entry['payload'] = failed(entry['identity'], ValueError(
                                    'native worker request failed: '+row['error']['message']))
                            entry['batch_info'] = {'batch':batch_number,
                                **({'prepared_metadata_bytes':row['metadata']['bytes']} if prepare_metadata and row['status']=='ok' else {}),
                                **({'prepared_geojson_bytes':row['geojson']['file']['bytes']}
                                   if prepare_geojson and row['status']=='ok' else {}),
                                **({'publication_records':{k:row['publication'][k] for k in ('bytes','counts','chunks')}}
                                   if prepare_publication and row['status']=='ok' else {}),
                                'phase_seconds':row['phase_seconds'],
                                **({'parallel':row['parallel']} if 'parallel' in row else {})}
                    except Exception as error:
                        batch_error = error
                        for entry in pending:
                            entry['payload'] = failed(entry['identity'], error)
                    elapsed = time.perf_counter()-started
                    batches.append({'batch':batch_number, 'river_count':len(jobs),
                        'seconds':elapsed, 'request_error':str(batch_error) if batch_error else None,
                        'parallel':response.get('parallel') if batch_error is None else None})
                    # Batch wall time is shared, not an individual per-river measurement.
                    for entry in pending:
                        entry['preparation'] += elapsed/len(pending)
                        entry.setdefault('batch_info', {'batch':batch_number})['allocated_batch_seconds'] = elapsed/len(pending)
                for entry in entries:
                    identity = entry['identity']
                    if entry['payload'] is None:
                        try:
                            entry['payload'] = render_case(
                                identity, entry['dataset'], output_dir/'rivers'/identity,
                                layout_preset, vertical_scale, stylesheet_path, entry['links'],
                                standalone_svg, model_backend='native', rust_command=region.session,
                                native_model_key=entry['model_key'],
                                **({'compact_native_publication':True} if 'prepared_metadata' in entry and getattr(region, '_compact_native_publication', False) else {}),
                                **({'prepared_qa':entry['prepared_qa']} if 'prepared_qa' in entry else {}),
                                **({'prepared_geojson':entry['prepared_geojson']} if 'prepared_geojson' in entry else {}),
                                **({'prepared_metadata':entry['prepared_metadata']} if 'prepared_metadata' in entry else {}))
                        except Exception as error:
                            entry['payload'] = failed(identity, error)
                    if 'batch_info' in entry:
                        entry['payload'][0]['_native_model_batch'] = entry['batch_info']
                    record(identity, entry['payload'], entry['preparation'])
                    report_completion(identity, entry['payload'], entry['preparation'])
                    if entry.get('model_key') in owned:
                        region.session.drop(entry['model_key'])
                        owned.remove(entry['model_key'])
            finally:
                # Attempt every owned key, preserving an already propagating failure.
                propagating = sys.exc_info()[0] is not None
                cleanup_error = None
                for key in owned:
                    try:
                        region.session.drop(key)
                    except Exception as error:
                        cleanup_error = cleanup_error or error
                if cleanup_error is not None and not propagating and batch_error is None:
                    raise cleanup_error
