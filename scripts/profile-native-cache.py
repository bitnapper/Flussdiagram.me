#!/usr/bin/env python3
"""Sample a warm native build using the existing worker and Linux perf."""
import argparse
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
import time


def record_command(perf, destination, frequency, command):
    return [perf, 'record', '--output', str(destination), '--event', 'cpu-clock:u',
            '--freq', str(frequency), '--call-graph', 'dwarf,8192', '--inherit',
            '--', *command]


def run_logged(command, destination, root, environment, *, stream=False, timeout=None):
    with destination.open('w', encoding='utf-8') as log:
        if not stream:
            return subprocess.run(command, cwd=root, env=environment, stdout=log,
                                  stderr=subprocess.STDOUT, timeout=timeout).returncode
        with subprocess.Popen(command, cwd=root, env=environment, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, errors='replace') as process:
            for line in process.stdout:
                log.write(line)
                log.flush()
                print(line, end='', flush=True)
            return process.wait()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='new directory; existing paths are rejected')
    parser.add_argument('--perf-command', default='perf')
    parser.add_argument('--frequency', type=int, default=49)
    parser.add_argument('command', nargs=argparse.REMAINDER,
                        help='optional command after --; default: make incremental ARGS=--stats')
    args = parser.parse_args(argv)
    if not 1 <= args.frequency <= 999:
        parser.error('--frequency must be 1..999')
    perf = shutil.which(args.perf_command)
    if perf is None:
        parser.error('Linux perf was not found; install the perf tool for your distribution')
    perf = str(Path(perf).resolve())
    root = Path(__file__).resolve().parents[1]
    command = args.command
    if command[:1] == ['--']:
        command = command[1:]
    command = command or ['make', 'incremental', 'ARGS=--stats']
    try:
        if args.output is None:
            parent = root/'var/profiles'
            parent.mkdir(parents=True, exist_ok=True)
            output = Path(tempfile.mkdtemp(prefix='native-cache-', dir=parent))
        else:
            output = args.output.resolve()
            output.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        parser.error(str(exc))
    environment = {**os.environ, 'FLUSSDIAGRAMME_NATIVE_PROFILE_CACHE': '1'}
    metadata = {'schema_version': 1, 'command': command, 'cwd': str(root),
                'platform': platform.platform(), 'perf': perf,
                'event': 'cpu-clock:u', 'frequency': args.frequency,
                'call_graph': 'dwarf,8192', 'inherit': True,
                'profile_cache': True, 'status': 'preflight', 'reports': {}}
    started = time.monotonic()
    result = 1
    print(f'Profiling-Ausgabe: {output}', flush=True)
    try:
        metadata['perf_version'] = subprocess.check_output(
            [perf, '--version'], text=True, stderr=subprocess.STDOUT, timeout=15).strip()
        probe = record_command(perf, output/'preflight.data', args.frequency,
                               [sys.executable, '-c', 'pass'])
        code = run_logged(probe, output/'preflight.log', root, environment, timeout=30)
        metadata['preflight_exit_code'] = code
        if code != 0:
            print((output/'preflight.log').read_text(), file=sys.stderr)
            print('perf-Vorprüfung fehlgeschlagen; der Build wurde nicht gestartet. '
                  'Keine Berechtigungen oder Systemeinstellungen wurden geändert.', file=sys.stderr)
            metadata['status'] = 'preflight_failed'
            return code if code > 0 else 128 - code
        record = record_command(perf, output/'perf.data', args.frequency, command)
        metadata['record_command'] = record
        print('Profiling: '+shlex.join(command), flush=True)
        metadata['status'] = 'recording'
        code = run_logged(record, output/'build.log', root, environment, stream=True)
        metadata['record_exit_code'] = code
        result = code if code >= 0 else 128 - code
        metadata['status'] = 'recorded' if code == 0 else 'record_failed'
        if (output/'perf.data').is_file():
            common = [perf, 'report', '--input', str(output/'perf.data'), '--stdio',
                      '--sort', 'comm,dso,symbol', '--percent-limit', '0.5']
            reports = {
                'functions.txt': [*common, '--no-children', '--call-graph', 'none'],
                'callers.txt': [*common, '--children', '--call-graph', 'graph,0.5,caller'],
                'selection.txt': [*common, '--children', '--call-graph', 'graph,0.5,caller',
                                  '--symbol-filter', 'regional_subset'],
                'binaries.txt': [perf, 'buildid-list', '--input', str(output/'perf.data')],
            }
            for name, report in reports.items():
                report_code = run_logged(report, output/name, root, environment)
                metadata['reports'][name] = report_code
                if report_code:
                    print(f'Bericht fehlgeschlagen: {output/name}', file=sys.stderr)
                    if result == 0:
                        result = 1
        elif result == 0:
            print('perf hat keine perf.data erzeugt.', file=sys.stderr)
            result = 1
        metadata['status'] = 'completed' if result == 0 else 'failed'
        print(f'Profiling-Ergebnis: {output}; Exitstatus {result}', flush=True)
        return result
    except (OSError, subprocess.SubprocessError) as exc:
        metadata['status'] = 'failed'
        metadata['error'] = str(exc)
        print(f'Profiling fehlgeschlagen: {exc}; vorhandene Dateien bleiben in {output}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        metadata['status'] = 'interrupted'
        return 130
    finally:
        metadata['elapsed_seconds'] = time.monotonic() - started
        (output/'profile.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2)+'\n',
                                         encoding='utf-8')


if __name__ == '__main__':
    raise SystemExit(main())
