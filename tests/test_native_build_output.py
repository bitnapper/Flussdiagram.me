import json
import sys

import pytest

from riverfahrplan.native_build_output import Progress, river_seconds, statistics
from riverfahrplan.regional_native_cli import _run_native


def test_default_throttles_progress_but_keeps_completion_and_errors():
    now = [0]
    output = Progress(clock=lambda: now[0])
    assert output.line('Rust: processed 4/1000 river targets; elapsed 3s; rss=10\n') == 'Rust: processed 4/1000 river targets\n'
    now[0] = 20
    assert output.line('Rust: processed 100/1000 river targets; elapsed 23s\n') is None
    now[0] = 61
    assert output.line('Rust: processed 200/1000 river targets; elapsed 64s\n')
    assert output.line('Rust: processed 1000/1000 river targets; elapsed 65s\n')
    for line in ['Rust: timing interval {}\n', 'Rust: finalization import started\n', 'Rust: memory trace {}\n']:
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
    assert 'Gesamtlaufzeit 20.00 s' in result and 'Stehende Gewässer: 7' in result
    assert 'PBF-Import: 3.00 s' in result and 'model_batch: 8.00 s' in result
    assert 'Q29 – River 29: 31.00 s' in result and 'Q20 – River 20: 22.00 s' in result
    assert 'Q19 –' not in result and 'Q999' not in result
    assert json.dumps(report) == before


def test_stats_missing_measurements_and_invalid_values():
    assert river_seconds({'status':'ok','phase_seconds':{'start':float('nan'), 'end':-1}}) is None
    assert river_seconds({'status':'deferred','phase_seconds':{'start':3}}) is None
    assert 'Keine neu gemessenen Flüsse.' in '\n'.join(statistics({}, 0))


@pytest.mark.parametrize('flags', [[], ['-v'], ['--stats'], ['--quiet', '--stats']])
def test_cli_options_and_success_summary(tmp_path, monkeypatch, capsys, flags):
    import subprocess
    from riverfahrplan.regional import make_parser
    from riverfahrplan import regional_native_cli as cli
    parser = make_parser()
    argv = ['--pbf-input', str(tmp_path/'input.pbf'), '--output', str(tmp_path/'output'),
            '--rust-command', str(tmp_path/'worker'), '--runtime-config', str(tmp_path/'runtime.json'),
            '--native-cache-mib', '1024', *flags]
    args = parser.parse_args(argv)
    report = dict(completed=True, summary=dict(rendered=1, failed=0, deferred=0, review_required=0), workers=1)
    calls = []
    def run(command, quiet, verbose):
        calls.append((command, quiet, verbose))
        return subprocess.CompletedProcess(command, 0, json.dumps(report), '')
    monkeypatch.setattr(cli, '_run_native', run)
    assert cli.run(args, parser, argv) == 0
    output = capsys.readouterr().out
    assert ('Build-Statistik:' in output) == ('--stats' in flags)
    assert 'Abschluss: 1 gerendert' in output
    assert calls[0][1:] == ('--quiet' in flags, '-v' in flags)
    assert '--stats' not in calls[0][0] and '-v' not in calls[0][0]


def test_cli_rejects_conflicting_output_modes(tmp_path):
    from riverfahrplan.regional import make_parser
    from riverfahrplan.regional_native_cli import run
    parser = make_parser()
    args = parser.parse_args(['--pbf-input', 'in.pbf', '--output', str(tmp_path), '--quiet', '-v'])
    with pytest.raises(SystemExit) as error:
        run(args, parser, [])
    assert error.value.code == 2


@pytest.mark.parametrize('first,second', [(0, 0), (1, 0), (0, 3), (-9, 0)])
def test_catchment_wrapper_times_full_run_and_preserves_failure(monkeypatch, capsys, first, second):
    import subprocess
    from riverfahrplan import native_build_output as output
    calls = []
    def run(command):
        calls.append(command)
        return subprocess.CompletedProcess(command, first if len(calls) == 1 else second)
    clock = iter([10, 30, 35])
    monkeypatch.setattr(subprocess, 'run', run)
    monkeypatch.setattr(output.time, 'monotonic', lambda: next(clock))
    result = output.with_catchments(['out dir', 'cache file', '4', '--', 'build', '--stats'])
    assert result == (137 if first == -9 else first or second)
    assert len(calls) == (1 if first else 2)
    text = capsys.readouterr().out
    if not first:
        assert calls[1][2] == 'out dir/site' and calls[1][6] == 'cache file'
        assert 'GKZ-Import: 5.00 s' in text and 'einschließlich GKZ-Import: 25.00 s' in text
    else:
        assert text == ''


@pytest.mark.parametrize('stats,build_status', [(True, 0), (False, 0), (True, 7)])
def test_shell_wrapper_dispatch(tmp_path, stats, build_status):
    import os
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    build = tmp_path/'fake-build'
    catchment = tmp_path/'riverfahrplan-catchments'
    build.write_text(f'#!{sys.executable}\nimport sys\nprint("BUILD")\nsys.exit({build_status})\n')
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
    assert ('Gesamtlaufzeit einschließlich' in result.stdout) == (stats and build_status == 0)
