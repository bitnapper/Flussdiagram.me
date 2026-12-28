import json
import sys

import pytest

from flussdiagramme.native_build_output import Progress, river_seconds, statistics
from flussdiagramme.regional_native_cli import _run_native


def test_default_throttles_progress_but_keeps_completion_and_errors():
    now = [0]
    output = Progress(clock=lambda: now[0])
    assert output.line('Rust: processed 4/1000 river targets; elapsed 3s; rss=10\n') == 'Rust: processed 4/1000 river targets\n'
    now[0] = 20
    assert output.line('Rust: processed 100/1000 river targets; elapsed 23s\n') is None
    now[0] = 61
    assert output.line('Rust: processed 200/1000 river targets; elapsed 64s\n')
    assert output.line('Rust: processed 1000/1000 river targets; elapsed 65s\n')
    for line in ['Rust: timing interval {}\n', 'Rust: finalization import started\n', 'Rust: memory trace {}\n',
                 'Rust: waterbody publication timing {}\n']:
        assert output.line(line) is None
    for line in ['catalogue geometry: failure\n', 'Rust: warning: incomplete data\n', 'unknown warning\n']:
        assert output.line(line) == line


def test_verbose_and_quiet():
    line = 'Rust: timing interval {}\n'
    assert Progress(verbose=True).line(line) == line
    assert Progress(quiet=True).line(line) is None


@pytest.mark.parametrize('quiet,verbose,visible', [(False, False, False), (False, True, True), (True, False, False)])
def test_subprocess_stream_and_failure_tail(capsys, quiet, verbose, visible):
    code = "import sys; print('{}'); print('Rust: timing interval {}', file=sys.stderr); print('failure', file=sys.stderr); sys.exit(1)"
    result = _run_native([sys.executable, '-c', code], quiet, verbose)
    assert result.returncode == 1 and json.loads(result.stdout) == {}
    assert 'failure' in result.stderr and 'timing interval' in result.stderr
    output = capsys.readouterr().err
    assert ('timing interval' in output) == visible
    assert ('failure' in output) == (not quiet)


def test_stats_excludes_cache_and_nested_publication_times_without_mutation():
    rows = [dict(river_id=f'Q{i}', status='ok', name=f'River {i}', phase_seconds={
        'start':i, 'publication':2, 'svg':1, 'river_json':1, 'area_enrichment':1, 'files_and_hashes':1}) for i in range(1, 30)]
    rows += [dict(river_id='Q999', status='ok', cache_status='reused', phase_seconds={'start':9999})]
    report = dict(summary={'requested':30, 'failed':0}, cache={'rebuilt':29, 'reused':1}, rivers=rows,
                  waterbodies={'count':7, 'cache_status':'published', 'phase_seconds':{'total':4}},
                  timings={'import_seconds':3}, live_timings={'wall_seconds':{'model_batch':8}, 'job_phase_seconds':{'start':9}})
    before = json.dumps(report)
    result = '\n'.join(statistics(report, 20))
    assert 'Nativer Build 20.00 s' in result and 'Stehende Gewässer: 7' in result
    assert 'PBF-Import: 3.00 s' in result and 'model_batch: 8.00 s' in result
    assert 'Q29 – River 29: 31.00 s' in result and 'Q20 – River 20: 22.00 s' in result
    assert 'Q19 –' not in result and 'Q999' not in result
    assert json.dumps(report) == before


def test_stats_missing_measurements_and_invalid_values():
    assert river_seconds({'status':'ok','phase_seconds':{'start':float('nan'), 'end':-1}}) is None
    assert river_seconds({'status':'deferred','phase_seconds':{'start':3}}) is None
    text = '\n'.join(statistics({}, 0))
    assert 'Langsamste Flüsse' not in text and 'Modellphasen' not in text


def test_reused_summary_never_claims_rerendering():
    from flussdiagramme.native_build_output import completion
    report = {'summary': {'requested': 122737, 'rendered': 122729, 'failed': 6, 'deferred': 2},
              'cache': {'reused': 122729, 'rebuilt': 0},
              'waterbodies': {'count': 32967, 'cache_status': 'reused'}}
    text = '\n'.join(completion(report, 52.62, 'dist-dach', stats=True))
    assert '0 neu gerendert, 122729 wiederverwendet' in text
    assert '6 Fehler, 2 zurückgestellt' in text
    assert 'Modellphasen' not in text and 'Langsamste Flüsse' not in text
    assert text.count('Flüsse:') == 1


@pytest.mark.parametrize('flags', [[], ['-v'], ['--stats'], ['--quiet', '--stats']])
def test_cli_options_and_success_summary(tmp_path, monkeypatch, capsys, flags):
    import subprocess
    from flussdiagramme.regional_cli import make_parser
    from flussdiagramme import regional_native_cli as cli
    parser = make_parser()
    argv = ['--pbf-input', str(tmp_path/'input.pbf'), '--output', str(tmp_path/'output'),
            '--rust-command', str(tmp_path/'worker'), '--runtime-config', str(tmp_path/'runtime.json'),
            '--native-cache-mib', '1024', *flags]
    args = parser.parse_args(argv)
    report = dict(completed=True, summary=dict(rendered=1, failed=0, deferred=0, review_required=0), workers=1)
    calls = []
    def run(command, quiet, verbose, scratch):
        calls.append((command, quiet, verbose))
        return subprocess.CompletedProcess(command, 0, json.dumps(report), '')
    monkeypatch.setattr(cli, '_run_native', run)
    assert cli.run(args, parser, argv) == 0
    output = capsys.readouterr().out
    assert ('Build-Statistik:' in output) == ('--stats' in flags)
    assert 'Build-Abschluss:' in output and '1 neu gerendert, 0 wiederverwendet' in output
    assert calls[0][1:] == ('--quiet' in flags, '-v' in flags)
    command = calls[0][0]
    assert command[command.index('--cli-report') + 1] == ('timings' if '--stats' in flags else 'summary')
    assert '--stats' not in calls[0][0] and '-v' not in calls[0][0]


def test_cli_rejects_conflicting_output_modes(tmp_path):
    from flussdiagramme.regional_cli import make_parser
    from flussdiagramme.regional_native_cli import run
    parser = make_parser()
    args = parser.parse_args(['--pbf-input', 'in.pbf', '--output', str(tmp_path), '--quiet', '-v'])
    with pytest.raises(SystemExit) as error:
        run(args, parser, [])
    assert error.value.code == 2


def test_cli_defers_only_summary_to_wrapper(tmp_path, monkeypatch, capsys):
    import subprocess
    from flussdiagramme.regional_cli import make_parser
    from flussdiagramme import regional_native_cli as cli
    target = tmp_path/'summary'
    monkeypatch.setenv('FLUSSDIAGRAMME_BUILD_SUMMARY', str(target))
    parser = make_parser()
    argv = ['--pbf-input', 'input.pbf', '--output', str(tmp_path/'out'),
            '--rust-command', 'worker', '--runtime-config', 'runtime.json',
            '--native-cache-mib', '1024', '--stats']
    report = {'completed': True, 'summary': {'rendered': 1, 'failed': 0}}
    monkeypatch.setattr(cli, '_run_native', lambda *a: subprocess.CompletedProcess(a, 0, json.dumps(report), ''))
    assert cli.run(parser.parse_args(argv), parser, argv) == 0
    text = capsys.readouterr().out
    assert 'Rust-Regional-Build:' in text and 'Build-Abschluss:' not in text
    assert 'Build-Abschluss:' in target.read_text() and 'Build-Statistik:' in target.read_text()


@pytest.mark.parametrize('mode', ['--quiet', '--verbose'])
def test_catchment_output_mode_forwarded_and_missing_helper_reports_summary(tmp_path, monkeypatch, capsys, mode):
    import subprocess
    from pathlib import Path
    from flussdiagramme.native_build_output import with_catchments
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        if len(calls) == 1:
            Path(kwargs['env']['FLUSSDIAGRAMME_BUILD_SUMMARY']).write_text('Build-Abschluss: cached\n')
            return subprocess.CompletedProcess(command, 0)
        assert mode in command
        raise FileNotFoundError('helper missing')
    monkeypatch.setattr(subprocess, 'run', run)
    assert with_catchments(['out', 'cache', '4', '--', 'build', mode]) == 127
    captured = capsys.readouterr()
    assert 'Build-Abschluss:' in captured.out and 'Exitstatus: 127' in captured.out
    assert 'helper missing' in captured.err


def test_no_old_summary_or_gkz_after_missing_native_summary(monkeypatch, capsys):
    import subprocess
    from flussdiagramme.native_build_output import with_catchments
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(subprocess, 'run', run)
    assert with_catchments(['out', 'cache', '4', '--', 'build']) == 1
    assert len(calls) == 1
    assert 'keine Abschlussübersicht' in capsys.readouterr().err


@pytest.mark.parametrize('first,second', [(0, 0), (1, 0), (0, 3), (-9, 0)])
def test_catchment_wrapper_times_full_run_and_preserves_failure(monkeypatch, capsys, first, second):
    import subprocess
    from flussdiagramme import native_build_output as output
    calls = []
    def run(command, **kwargs):
        from pathlib import Path
        calls.append(command)
        if len(calls) == 1 and first == 0:
            Path(kwargs['env']['FLUSSDIAGRAMME_BUILD_SUMMARY']).write_text('Build-Abschluss: cached\n')
        elif len(calls) == 2:
            print('GKZ-FORTSCHRITT')
        return subprocess.CompletedProcess(command, first if len(calls) == 1 else second)
    clock = iter([10, 30, 35] if not first else [10, 35])
    monkeypatch.setattr(subprocess, 'run', run)
    monkeypatch.setattr(output.time, 'monotonic', lambda: next(clock))
    result = output.with_catchments(['out dir', 'cache file', '4', '--', 'build', '--stats'])
    assert result == (137 if first == -9 else first or second)
    assert len(calls) == (1 if first else 2)
    text = capsys.readouterr().out
    if not first:
        assert calls[1][2] == 'out dir/site' and calls[1][6] == 'cache file'
        assert 'GKZ-Import: 5.00 s' in text and 'einschließlich GKZ-Import: 25.00 s' in text
        assert text.index('GKZ-FORTSCHRITT') < text.index('Build-Abschluss:') < text.index('Gesamtlaufzeit')
    else:
        assert 'GKZ-Import: nicht gestartet' in text and 'Build-Abschluss:' not in text


@pytest.mark.parametrize('stats,build_status', [(True, 0), (False, 0), (True, 7)])
def test_shell_wrapper_dispatch(tmp_path, stats, build_status):
    import os
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    build = tmp_path/'fake-build'
    catchment = tmp_path/'flussdiagramme-catchments'
    build.write_text(f'#!{sys.executable}\nimport sys,os,pathlib\nprint("BUILD")\npathlib.Path(os.environ["FLUSSDIAGRAMME_BUILD_SUMMARY"]).write_text("Build-Abschluss: cached\\n")\nsys.exit({build_status})\n')
    catchment.write_text(f'#!{sys.executable}\nprint("CATCHMENTS")\n')
    build.chmod(0o755)
    catchment.chmod(0o755)
    env = {**os.environ, 'PATH':str(tmp_path)+os.pathsep+str(Path(sys.executable).parent)+os.pathsep+os.environ['PATH'],
           'PYTHONPATH':str(root/'src')}
    result = subprocess.run(['sh', str(root/'scripts/native-build-with-catchments.sh'),
                             'out dir', 'cache file', '4', '--', str(build),
                             *(['--stats'] if stats else [])], env=env, capture_output=True, text=True)
    assert result.returncode == build_status, result.stderr
    assert ('CATCHMENTS' in result.stdout) == (build_status == 0)
    assert ('Gesamtlaufzeit einschließlich' in result.stdout) == (build_status == 0)
    if build_status == 0:
        assert result.stdout.index('CATCHMENTS') < result.stdout.index('Build-Abschluss:')


def test_cleanup_summary():
    from flussdiagramme.native_build_output import overview
    report = {'cleanup': {'removed': 2, 'freed_bytes': 12288, 'skipped': 1}}
    assert '2 Verzeichnisse entfernt, 12.0 KiB freigegeben, 1 ungeprüfte' in '\n'.join(overview(report))


def test_failure_categories_keep_original_diagnostics_and_legacy_errors():
    from flussdiagramme.native_build_output import completion

    counts = {'incomplete_extract': 2, 'unsupported_waterway': 1, 'processing_error': 1}
    rows = [dict(river_id=f'Q{i}', status='error',
                 error=dict(category=key, phase='start', message='original'))
            for i, key in enumerate(counts)]
    text = '\n'.join(completion(dict(rivers=rows, failure_counts=counts), 1, 'out'))
    assert 'Unvollständiger Datenausschnitt (2)' in text
    assert 'Q0 (Unvollständiger Datenausschnitt, start)' in text
    assert 'Nicht unterstützter Gewässertyp, start' in text
    assert 'Verarbeitungsfehler, start' in text
    assert text.count('original') == 3
    del rows[0]['error']['category']
    legacy = '\n'.join(completion(dict(rivers=rows[:1]), 1, 'out'))
    assert 'Fehler nach Ursache' not in legacy
    assert '(Fehler, start): original' in legacy


@pytest.mark.parametrize('external', [False, True])
@pytest.mark.parametrize('failure', [False, True])
def test_regional_scratch_location_cleanup_and_disk_error(tmp_path, monkeypatch, capsys, external, failure):
    import os
    from pathlib import Path
    from flussdiagramme.regional_cli import make_parser
    from flussdiagramme.regional_native_cli import run

    root = tmp_path
    if external:
        root = tmp_path / 'scratch space'
        root.mkdir()
        monkeypatch.setenv('TMPDIR', str(root))
    else:
        monkeypatch.delenv('TMPDIR', raising=False)
    worker = tmp_path / 'worker'
    recorded = tmp_path / 'scratch-path'
    worker.write_text(f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
scratch = Path(os.environ['TMPDIR'])
Path({str(recorded)!r}).write_text(str(scratch))
(scratch / 'partition').write_text('temporary data')
if {failure}:
    print('partitioning regional source: No space left on device (os error 28)', file=sys.stderr)
    sys.exit(1)
print(json.dumps(dict(completed=True, workers=1, summary=dict(rendered=0, failed=0, deferred=0, review_required=0))))
""")
    worker.chmod(0o700)
    parser = make_parser()
    argv = ['--pbf-input', 'input.pbf', '--output', str(tmp_path / 'dist-europe'),
            '--rust-command', str(worker), '--runtime-config', 'runtime.json', '--native-cache-mib', '1024']
    assert run(parser.parse_args(argv), parser, argv) == int(failure)
    scratch = Path(recorded.read_text())
    assert scratch.parent == root.resolve()
    assert not scratch.exists()
    assert os.environ.get('TMPDIR') == (str(root) if external else None)
    captured = capsys.readouterr()
    assert str(scratch) in captured.out
    assert ('df -i' in captured.err) == failure
