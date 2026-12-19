"""Native regional models without a Python loop over model stages.

This command exports neutral models, not a regional website. Publication,
rendercache and resumption remain with flussdiagramme-regional-build.
"""
import argparse
import json
from pathlib import Path
import tempfile

from .native_model import _restore
from .worker_session import RustWorkerSession


def make_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pbf-input', type=Path, action='append', required=True)
    parser.add_argument('--river-id', action='append', required=True)
    parser.add_argument('--rust-command', type=Path, required=True)
    parser.add_argument('--osmium-command', default='osmium')
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--native-cache-mib', type=int, default=2048)
    parser.add_argument('--batch-size', type=int, default=8,
                        help='models retained together per request (1–1024; default: 8)')
    parser.add_argument('--timeout', type=float, default=1800,
                        help='seconds for each whole batch request (default: 1800)')
    parser.add_argument('--native-model-workers', type=int, default=1,
                        help='bounded Rust model threads, 1–32 (default: 1)')
    parser.add_argument('--include-graph', action='store_true')
    return parser


def main(argv=None):
    parser = make_parser()
    args = parser.parse_args(argv)
    import math
    if args.native_cache_mib <= 0 or not 1 <= args.batch_size <= 1024:
        parser.error('positive native-cache-mib and batch-size between 1 and 1024 required')
    if not 1 <= args.native_model_workers <= 32:
        parser.error('native-model-workers must be between 1 and 32')
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error('positive finite timeout required')
    if any(not identity or len(identity.encode('utf-8')) > 256 for identity in args.river_id):
        parser.error('river IDs must contain between 1 and 256 UTF-8 bytes')
    target = args.output_dir
    if target.exists():
        parser.error('output-dir must not already exist')
    target.parent.mkdir(parents=True, exist_ok=True)
    report = {'schema_version':85 if args.native_model_workers == 1 else 86,
        'execution':'serial' if args.native_model_workers == 1 else 'parallel',
        'native_model_workers':args.native_model_workers, 'native_model_max_active_workers':0,
        'native_model_threads_started':0, 'jobs':[]}
    with tempfile.TemporaryDirectory(prefix='.native-batch-', dir=target.parent) as temp:
        output = Path(temp) / 'output'
        output.mkdir()
        with RustWorkerSession(args.rust_command, cache_limit_bytes=args.native_cache_mib * 1024**2) as session:
            session.import_pbf('region', args.pbf_input, osmium_command=args.osmium_command, timeout=args.timeout)
            _, way_river_ids = session.dataset_catalogue('region', timeout=args.timeout)
            # Match regional links: only requested catalogue identities are eligible.
            requested = set(args.river_id)
            way_river_ids = {wid:identity for wid,identity in way_river_ids.items() if identity in requested}
            session.dataset_regional_index('region', timeout=args.timeout)
            for offset in range(0, len(args.river_id), args.batch_size):
                jobs = [{'river_id':identity, 'save_as':f'model-{offset+i}'}
                        for i,identity in enumerate(args.river_id[offset:offset+args.batch_size])]
                batch = session.dataset_regional_model_batch('region', jobs, way_river_ids=way_river_ids,
                    include_graph=args.include_graph, timeout=args.timeout,
                    **({'workers':args.native_model_workers} if args.native_model_workers > 1 else {}))
                report['native_model_max_active_workers'] = max(report['native_model_max_active_workers'],
                    batch.get('parallel', {}).get('max_active_workers', 0))
                report['native_model_threads_started'] += batch.get('parallel', {}).get('threads_started', 0)
                for index, item in enumerate(batch['jobs'], start=offset+1):
                    item = dict(item)
                    if item['status'] == 'ok':
                        key = item.pop('retained')['key']
                        try:
                            value = session.get(key)
                            name = f'{index:04d}-river.json'
                            (output/name).write_text(json.dumps(_restore(value['model']).as_dict(),
                                ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
                            item['model_file'] = name
                            if args.include_graph:
                                name = f'{index:04d}-graph.json'
                                (output/name).write_text(json.dumps(value['graph'], ensure_ascii=False,
                                    indent=2)+'\n', encoding='utf-8')
                                item['graph_file'] = name
                        finally:
                            session.drop(key)
                    report['jobs'].append(item)
            session.drop('region')
            report['retained_after_export'] = {key:value for key,value in session.stats().items()
                                               if key.startswith('retained_') and key != 'retained_json_limit'}
        report['summary'] = {status:sum(item['status']==status for item in report['jobs'])
                             for status in ('ok','error')}
        (output/'batch-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        output.rename(target)
    print(json.dumps({'output_dir':str(target), **report['summary']}, ensure_ascii=False))
    return int(bool(report['summary']['error']))


if __name__ == '__main__':
    raise SystemExit(main())
