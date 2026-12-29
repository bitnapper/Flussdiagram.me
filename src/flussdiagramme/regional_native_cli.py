"""Thin regional CLI adapter; Rust owns PBF, model, review and publication work."""
from collections import deque
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from .resources import default_web_dir
from .native_memory import resolve_budget
from .system_memory import available_memory_mib
from .native_build_output import Progress, completion


def _run_native(command, quiet, verbose=False, scratch=None):
    # Keep stdout exclusively for the JSON report. Stream stderr while Rust runs;
    # retain only a bounded tail for quiet-mode errors and limit diagnostics.
    tail = deque(maxlen=200)
    progress = Progress(quiet=quiet, verbose=verbose)
    env = {**os.environ, 'TMPDIR': str(scratch)} if scratch else None
    with tempfile.TemporaryFile(mode='w+', encoding='utf-8', dir=scratch) as report:
        with subprocess.Popen(command, stdout=report, stderr=subprocess.PIPE,
                              text=True, env=env) as process:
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
                   '--regional-backend', '--native-model-workers',
                   '--resume', '--standalone-svg', '--stylesheet', '--catchments',
                   '--catchment-cache', '--refresh-catchments', '--catchment-jobs'}
    used = sorted({a.split('=', 1)[0] for a in argv} & unsupported)
    if used:
        parser.error('Rust-Build unterstützt diese Zusatzoptionen nicht: '+', '.join(used))
    if not args.rust_command or not args.runtime_config:
        parser.error('Rust ist der Standard und benötigt --rust-command und --runtime-config')
    if args.jobs != 'auto' and not 1 <= args.jobs <= 32:
        parser.error('Rust --jobs benötigt auto oder 1..32')
    if not 0 <= args.native_model_batch_size <= 1024:
        parser.error('Ungültiges natives Speicherbudget oder Batch-Limit')
    try:
        budget, memory = resolve_budget(
            args.native_cache_mib,
            available_memory_mib() if args.native_cache_mib == 'auto' else None)
    except ValueError as exc:
        parser.error(str(exc))
    if args.output.is_symlink():
        parser.error('Rust-Ausgabe darf kein Symlink sein')
    output = args.output.resolve()
    review = args.review_state or output.parent/(output.name+'-review-state.json')
    if review.is_symlink():
        parser.error('Review-State darf kein Symlink sein')
    command = [str(args.rust_command.resolve()), '--native-build',
               '--cli-report', 'timings' if args.stats else 'summary',
               '--runtime-config', str(args.runtime_config.resolve()), '--output', str(output),
               '--osmium-command', args.osmium_command, '--jobs', str(args.jobs),
               '--batch-size', str(args.native_model_batch_size or 4),
               '--native-cache-mib', str(budget),
               '--layout-preset', args.layout_preset, '--vertical-scale', args.vertical_scale,
               '--review-state', str(review.resolve()), '--areas', '--waterbodies', '--website',
               '--web-assets', str((args.web_assets or default_web_dir()).resolve()), '--site-url', args.site_url]
    if args.file_limit_mib is not None:
        if args.file_limit_mib <= 0:
            parser.error('--file-limit-mib muss positiv sein')
        command += ['--file-limit-mib', str(args.file_limit_mib)]
        # The direct worker otherwise switches to its legacy combined limit.
        if args.publication_limit_mib is None:
            command += ['--publication-limit-mib', '8192']
    if args.publication_limit_mib is not None:
        if args.publication_limit_mib <= 0:
            parser.error('--publication-limit-mib muss positiv sein')
        command += ['--publication-limit-mib', str(args.publication_limit_mib)]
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
        # scripts/build.sh cleanup leaves an empty directory. Never remove populated output.
        if not args.incremental and output.is_dir() and not any(output.iterdir()):
            output.rmdir()
        if not args.quiet:
            print(f'Rust-Regional-Build: {len(args.pbf_input)} PBF-Dateien, Ausgabe {output}', flush=True)
            print(f'Rust-Speicherbudget: {budget} MiB ({memory["mode"]}); '
                  f'verfügbar: {memory.get("available_mib", "nicht ermittelt")} MiB, '
                  f'Reserve: {memory.get("reserve_mib", "manuell")} MiB; keine RSS-Grenze', flush=True)
        # Regional node tables, partition files and the handoff can coexist.
        # Avoid a small system tmpfs unless the caller chose it explicitly.
        scratch_root = Path(os.environ.get('TMPDIR') or output.parent).resolve()
        with tempfile.TemporaryDirectory(prefix='.flussdiagramme-tmp-', dir=scratch_root) as scratch:
            if not args.quiet:
                free = shutil.disk_usage(scratch_root).free / 1024**3
                print(f'Rust-Arbeitsverzeichnis: {scratch} ({free:.1f} GiB frei)', flush=True)
            result = _run_native(command, args.quiet, args.verbose, scratch)
        if result.returncode not in (0, 2):
            if args.quiet or not result.stderr.strip():
                print(result.stderr.strip() or 'Rust-Build fehlgeschlagen', file=sys.stderr)
            if 'os error 28' in result.stderr or 'No space left on device' in result.stderr:
                print(f'Speicherplatz oder Inodes erschöpft. Arbeitsverzeichnis unter {scratch_root}, '
                      f'Ausgabe unter {output}. Beide Dateisysteme mit df -h und df -i prüfen. '
                      'TMPDIR kann auf ein größeres Laufwerk zeigen.', file=sys.stderr)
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
        text = '\n'.join(completion(report, time.monotonic() - started, output, stats=args.stats)) + '\n'
        destination = os.environ.get('FLUSSDIAGRAMME_BUILD_SUMMARY')
        if destination:
            Path(destination).write_text(text, encoding='utf-8')
        else:
            print(text, end='', flush=True)
        return int(args.fail_on_render_error and summary['failed'] > 0)
    except (OSError, ValueError, KeyError) as exc:
        print(f'Rust-Regional-Build: {exc}', file=sys.stderr)
        return 1

