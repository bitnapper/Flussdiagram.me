"""RAM-aware policy and real CLI routing; no DACH-fit claim from these tests."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from flussdiagramme import regional_cli, regional_native_cli, system_memory
from flussdiagramme.native_memory import parse_budget, resolve_budget


@pytest.mark.parametrize('available,expected', [(22528, 16896), (8192, 6144),
                                              (2048, 1024), (1025, 1)])
def test_auto_budget_reserves_physical_memory(available, expected):
    budget, detail = resolve_budget('auto', available)
    assert budget == expected
    assert budget + detail['reserve_mib'] <= available
    assert detail['reserve_mib'] >= 1024


@pytest.mark.parametrize('available', [None, 0, 1024, float('nan'), float('inf'), -1])
def test_unknown_or_exhausted_memory_requires_operator_action(available):
    with pytest.raises(ValueError):
        resolve_budget('auto', available)


def test_explicit_budget_is_not_silently_rewritten():
    assert resolve_budget(16384, None) == (16384, {'mode': 'explicit', 'budget_mib': 16384})


@pytest.mark.parametrize('value', ['0', '-1', 'NaN', '1.5', ''])
def test_bad_budget_is_rejected(value):
    with pytest.raises(argparse.ArgumentTypeError):
        parse_budget(value)


def test_linux_available_does_not_get_capped_by_free_pages(tmp_path, monkeypatch):
    meminfo = tmp_path/'meminfo'
    meminfo.write_text('MemAvailable: 23068672 kB\nSwapFree: 30408704 kB\n')
    monkeypatch.setattr(system_memory.os, 'sysconf',
                        lambda name: 4096 if name == 'SC_PAGE_SIZE' else 14 * 1024**3 // 4096)
    assert system_memory.available_memory_mib(meminfo, tmp_path/'no-cgroup') == 22528


@pytest.mark.parametrize('version', [1, 2])
def test_cgroup_headroom_caps_host_available_ram(tmp_path, monkeypatch, version):
    meminfo = tmp_path/'meminfo'
    meminfo.write_text('MemAvailable: 23068672 kB\n')
    cgroup = tmp_path/'cgroup'
    cgroup.mkdir()
    if version == 2:
        limit, usage = cgroup/'memory.max', cgroup/'memory.current'
    else:
        (cgroup/'memory').mkdir()
        limit = cgroup/'memory/memory.limit_in_bytes'
        usage = cgroup/'memory/memory.usage_in_bytes'
    limit.write_text(str(8 * 1024**3))
    usage.write_text(str(2 * 1024**3))
    available = system_memory.available_memory_mib(meminfo, cgroup)
    assert available == 6144
    assert resolve_budget('auto', available)[0] == 4608


def test_free_pages_are_only_a_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(system_memory.os, 'sysconf',
                        lambda name: 4096 if name == 'SC_PAGE_SIZE' else 10 * 1024**3 // 4096)
    assert system_memory.available_memory_mib(tmp_path/'absent', tmp_path/'absent') == 10240


@pytest.fixture
def darwin_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(system_memory, 'sys', SimpleNamespace(platform='darwin'))
    monkeypatch.setattr(system_memory.os, 'sysconf', lambda name: -1)
    return lambda: system_memory.available_memory_mib(tmp_path/'absent', tmp_path)


@pytest.mark.parametrize('page_size,expected', [(4096, 2048), (16384, 8192)])
def test_darwin_counts_free_and_inactive_once(darwin_memory, monkeypatch, page_size, expected):
    output = (f'Mach Virtual Memory Statistics: (page size of {page_size} bytes)\n'
              'Pages free:       131072.\nPages active: 123.\nPages inactive: 393216.\n'
              'Pages speculative: 512.\nPages purgeable: 2048.\nSwapins: 1024.\n')

    def vm_stat(command, **kwargs):
        assert command == ['/usr/bin/vm_stat']
        assert kwargs['env']['LC_ALL'] == 'C'
        return SimpleNamespace(stdout=output)

    monkeypatch.setattr(subprocess, 'run', vm_stat)
    assert darwin_memory() == expected


@pytest.mark.parametrize('output', [
    'Pages free: 100.\nPages inactive: 50.',
    'page size of 0 bytes\nPages free: 100.\nPages inactive: 50.',
    'page size of 4096 bytes\nPages free: 100.',
    'page size of 4096 bytes\nPages free: unknown\nPages inactive: 50.',
])
def test_darwin_invalid_snapshot_keeps_memory_unknown(darwin_memory, monkeypatch, output):
    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: SimpleNamespace(stdout=output))
    assert darwin_memory() is None


@pytest.mark.parametrize('error', [FileNotFoundError(), subprocess.TimeoutExpired('vm_stat', 2),
                                   subprocess.CalledProcessError(1, 'vm_stat')])
def test_darwin_probe_failure_keeps_memory_unknown(darwin_memory, monkeypatch, error):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(subprocess, 'run', fail)
    assert darwin_memory() is None


def test_linux_without_meminfo_or_sysconf_skips_vm_stat(tmp_path, monkeypatch):
    monkeypatch.setattr(system_memory, 'sys', SimpleNamespace(platform='linux'))
    monkeypatch.setattr(system_memory.os, 'sysconf', lambda name: -1)
    monkeypatch.setattr(system_memory, '_macos_available_mib', lambda: pytest.fail('vm_stat'))
    assert system_memory.available_memory_mib(tmp_path/'absent', tmp_path) is None


@pytest.mark.parametrize('budget,expected', [([], 16896), (['--native-cache-mib', '6144'], 6144)])
@pytest.mark.parametrize('failed', [False, True])
def test_regional_cli_passes_budget_to_worker_and_explains_limit(budget, expected, failed,
                                                               tmp_path, monkeypatch, capsys):
    output = tmp_path/'output'
    output.mkdir()
    (output/'keep').write_text('existing')
    monkeypatch.setattr(regional_native_cli, 'available_memory_mib', lambda: 22528)
    calls = []
    def worker(command, quiet, verbose, scratch):
        calls.append(command)
        return SimpleNamespace(returncode=1 if failed else 0,
            stderr='catalogue geometry: retained dataset byte estimate limit exceeded' if failed else '',
            stdout=json.dumps({'completed': True, 'workers': 1,
                               'summary': {'rendered': 0, 'failed': 0, 'deferred': 0, 'review_required': 0}}))
    monkeypatch.setattr(regional_native_cli, '_run_native', worker)
    monkeypatch.setattr(sys, 'argv', ['regional', '--pbf-input', 'input.pbf', '--output', str(output),
                                    '--rust-command', 'worker', '--runtime-config', 'runtime.json', '--publication-limit-mib', '3072', *budget])
    assert regional_cli.main() == int(failed)
    assert calls[0][calls[0].index('--native-cache-mib')+1] == str(expected)
    assert calls[0][calls[0].index('--publication-limit-mib')+1] == '3072'
    assert (output/'keep').read_text() == 'existing'
    captured = capsys.readouterr()
    assert f'{expected} MiB' in captured.out
    if failed:
        assert f'{expected} MiB' in captured.err and 'BUILD_NATIVE_CACHE_MIB' in captured.err


def test_unknown_ram_stops_before_worker_and_output_mutation(tmp_path, monkeypatch):
    output = tmp_path/'output'
    output.mkdir()
    monkeypatch.setattr(regional_native_cli, 'available_memory_mib', lambda: None)
    def unexpected(*args, **kwargs):
        raise AssertionError('worker must not start')
    monkeypatch.setattr(regional_native_cli, '_run_native', unexpected)
    monkeypatch.setattr(sys, 'argv', ['regional', '--pbf-input', 'input.pbf', '--output', str(output),
                                    '--rust-command', 'worker', '--runtime-config', 'runtime.json'])
    with pytest.raises(SystemExit) as error:
        regional_cli.main()
    assert error.value.code == 2 and output.is_dir()


@pytest.mark.parametrize('extra,aggregate', [([], '8192'), (['--publication-limit-mib', '3072'], '3072')])
def test_file_limit_keeps_publication_budget_independent(tmp_path, monkeypatch, extra, aggregate):
    parser = regional_cli.make_parser()
    argv = ['--pbf-input', 'input.pbf', '--output', str(tmp_path / 'output'),
            '--rust-command', 'worker', '--runtime-config', 'runtime.json',
            '--native-cache-mib', '1024', '--incremental', '--file-limit-mib', '2048', *extra]

    def worker(command, quiet, verbose, scratch):
        assert '--incremental' in command
        assert command[command.index('--file-limit-mib') + 1] == '2048'
        assert command.count('--publication-limit-mib') == 1
        assert command[command.index('--publication-limit-mib') + 1] == aggregate
        return SimpleNamespace(returncode=1, stderr='test stop')

    monkeypatch.setattr(regional_native_cli, '_run_native', worker)
    assert regional_native_cli.run(parser.parse_args(argv), parser, argv) == 1
    with pytest.raises(SystemExit):
        regional_native_cli.run(parser.parse_args([*argv, '--file-limit-mib', '0']), parser, argv)
