"""Thin regional CLI adapter; Rust owns PBF, model, review and publication work."""
from collections import deque
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from .resources import default_web_dir
from .native_memory import resolve_budget
from .native_build_output import Progress, statistics


def _run_native(command, quiet, verbose=False):
    # Keep stdout exclusively for the JSON report. Stream stderr while Rust runs;
    # retain only a bounded tail for quiet-mode errors and limit diagnostics.
    tail = deque(maxlen=200)
    progress = Progress(quiet=quiet, verbose=verbose)
    with tempfile.TemporaryFile(mode='w+', encoding='utf-8') as report:
        with subprocess.Popen(command, stdout=report, stderr=subprocess.PIPE,
                              text=True) as process:
            for line in process.stderr:
                tail.append(line)
                displayed = progress.line(line)
                if displayed is not None:
                    print(displayed, end='', file=sys.stderr, flush=True)
            returncode = process.wait()
        report.seek(0)
        return subprocess.CompletedProcess(command, returncode, report.read(), ''.join(tail))


def run(args, parser, argv):
    started = time.monotonic()
    if args.quiet and args.verbose:
        parser.error('--quiet und --verbose können nicht kombiniert werden')
    unsupported = {'--model-backend', '--areas-backend', '--structural-qa-backend',
                   '--regional-backend', '--native-worker-reuse', '--native-model-workers',
                   '--resume', '--standalone-svg', '--stylesheet', '--catchments',
                   '--catchment-cache', '--refresh-catchments', '--catchment-jobs'}
    used = sorted({a.split('=', 1)[0] for a in argv} & unsupported)
    if used:
        parser.error('Rust-Build unterstützt diese Zusatzoptionen nicht: '+', '.join(used))
    if not args.rust_command or not args.runtime_config:
        parser.error('Rust ist der Standard und benötigt --rust-command und --runtime-config; '
                     'Python ausdrücklich mit --build-engine python auswählen')
    if args.jobs != 'auto' and not 1 <= args.jobs <= 32:
        parser.error('Rust --jobs benötigt auto oder 1..32')
    if not 0 <= args.native_model_batch_size <= 1024:
        parser.error('Ungültiges natives Speicherbudget oder Batch-Limit')
    from .regional import _available_memory_mib
    try:
        budget, memory = resolve_budget(
            args.native_cache_mib,
            _available_memory_mib() if args.native_cache_mib == 'auto' else None)
    except ValueError as exc:
        parser.error(str(exc))
    if args.output.is_symlink():
        parser.error('Rust-Ausgabe darf kein Symlink sein')
    output = args.output.resolve()
    review = args.review_state or output.parent/(output.name+'-review-state.json')
    if review.is_symlink():
        parser.error('Review-State darf kein Symlink sein')
    command = [str(args.rust_command.resolve()), '--native-build',
               '--runtime-config', str(args.runtime_config.resolve()), '--output', str(output),
               '--osmium-command', args.osmium_command, '--jobs', str(args.jobs),
               '--batch-size', str(args.native_model_batch_size or 4),
               '--native-cache-mib', str(budget),
               '--layout-preset', args.layout_preset, '--vertical-scale', args.vertical_scale,
               '--review-state', str(review.resolve()), '--areas', '--waterbodies', '--website',
               '--web-assets', str((args.web_assets or default_web_dir()).resolve()), '--site-url', args.site_url]
    for path in args.pbf_input:
        command += ['--pbf-input', str(path.resolve())]
    if args.wikidata_ids:
        for identity in sorted(set(args.wikidata_ids)):
            command += ['--river-id', identity]
        bbox_option = '--publication-bbox'
    else:
        command += ['--all-rivers']
        bbox_option = '--region-bbox'
    if args.region_bbox:
        command += [bbox_option, ','.join(map(str, args.region_bbox))]
    if args.incremental:
        command += ['--incremental']
    try:
        # build.sh cleanup leaves an empty directory. Never remove populated output.
        if not args.incremental and output.is_dir() and not any(output.iterdir()):
            output.rmdir()
        if not args.quiet:
            print(f'Rust-Regional-Build: {len(args.pbf_input)} PBF-Dateien, Ausgabe {output}', flush=True)
            print(f'Rust-Speicherbudget: {budget} MiB ({memory["mode"]}); '
                  f'verfügbar: {memory.get("available_mib", "nicht ermittelt")} MiB, '
                  f'Reserve: {memory.get("reserve_mib", "manuell")} MiB; keine RSS-Grenze', flush=True)
        result = _run_native(command, args.quiet, args.verbose)
        if result.returncode not in (0, 2):
            if args.quiet or not result.stderr.strip():
                print(result.stderr.strip() or 'Rust-Build fehlgeschlagen', file=sys.stderr)
            if 'byte estimate limit exceeded' in result.stderr:
                print(f'Internes Rust-Schätzbudget von {budget} MiB überschritten. '
                      'Das ist keine Betriebssystem-OOM-Meldung. '
                      'Budget mit --native-cache-mib oder BUILD_NATIVE_CACHE_MIB '
                      'nur bei ausreichendem verfügbarem RAM anpassen.', file=sys.stderr)
            return 1
        report = json.loads(result.stdout)
        summary = report['summary']
        if not report.get('completed'):
            raise ValueError('Unvollständiger nativer Build-Report')
        print(f"Abschluss: {summary['rendered']} gerendert, {summary['failed']} Fehler, "
              f"{summary['deferred']} zurückgestellt, {summary['review_required']} erneut prüfen; "
              f"{report['workers']} Rust-Threads. Website: {output/'site'}", flush=True)
        if args.stats:
            for line in statistics(report, time.monotonic() - started):
                print(line, flush=True)
        return int(args.fail_on_render_error and summary['failed'] > 0)
    except (OSError, ValueError, KeyError) as exc:
        print(f'Rust-Regional-Build: {exc}', file=sys.stderr)
        return 1

