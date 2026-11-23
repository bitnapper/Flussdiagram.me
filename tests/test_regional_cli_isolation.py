"""The installed regional entry must not import the legacy model stack for Rust."""
import json
from pathlib import Path
import re
import subprocess
import sys
import pytest
from riverfahrplan import regional_cli
ROOT = Path(__file__).resolve().parents[1]

def isolated(code, *arguments):
    guard = "\nimport importlib.abc\nimport sys\nsys.path.insert(0, sys.argv[1])\nblocked = {'riverfahrplan.regional', 'riverfahrplan.graph', 'riverfahrplan.hydrology',\n           'riverfahrplan.pipeline', 'riverfahrplan.svg_renderer', 'riverfahrplan.catalogue',\n           'riverfahrplan.worker_session', 'networkx', 'shapely', 'pyproj', 'requests'}\nclass Guard(importlib.abc.MetaPathFinder):\n    def find_spec(self, fullname, *args):\n        if any(fullname == name or fullname.startswith(name + '.') for name in blocked):\n            raise AssertionError('legacy/third-party import: ' + fullname)\nsys.meta_path.insert(0, Guard())\n"
    return subprocess.run([sys.executable, '-I', '-S', '-c', guard + code, str(ROOT / 'src'), *map(str, arguments)], capture_output=True, text=True, timeout=20)

def test_help_and_installed_entry_target_without_legacy_imports():
    metadata = (ROOT / 'pyproject.toml').read_text()
    entry = re.search('^riverfahrplan-regional-build = "([^"]+)"', metadata, re.M)[1]
    assert entry == 'riverfahrplan.regional_cli:main'
    result = isolated("\nfrom riverfahrplan.regional_cli import main\nraise SystemExit(main(['--help']))\n")
    assert result.returncode == 0, result.stderr
    assert '--build-engine' in result.stdout and '--stats' in result.stdout

@pytest.mark.parametrize('budget', ['auto', '6144'])
@pytest.mark.parametrize('worker_status,strict,expected', [(0, False, 0), (2, False, 0), (2, True, 1), (1, False, 1)])
def test_native_command_runs_with_legacy_imports_blocked(tmp_path, budget, worker_status, strict, expected):
    worker = tmp_path / 'worker'
    log = tmp_path / 'arguments.json'
    report = {'completed': True, 'workers': 1, 'summary': {'requested': 1, 'rendered': int(worker_status == 0), 'failed': int(worker_status == 2), 'deferred': 0, 'review_required': 0}, 'cache': {'rebuilt': 0, 'reused': int(worker_status == 0)}}
    worker.write_text(f'#!{sys.executable}\nimport json,sys\nfrom pathlib import Path\nPath({str(log)!r}).write_text(json.dumps(sys.argv[1:]))\nprint({json.dumps(report)!r})\nprint("Rust: selected 1 river targets", file=sys.stderr)\nsys.exit({worker_status})\n')
    worker.chmod(493)
    result = isolated("\nfrom riverfahrplan import regional_cli, regional_native_cli\nregional_native_cli.available_memory_mib = lambda: 8192\nargs = ['--pbf-input', 'input.pbf', '--output', sys.argv[2],\n        '--rust-command', sys.argv[3], '--runtime-config', 'runtime.json',\n        '--native-cache-mib', sys.argv[4], '--jobs', 'auto', '--stats', '--incremental',\n        '--wikidata-id', 'Q1', '--region-bbox', '9,50,11,52']\nif sys.argv[5] == 'yes': args.append('--fail-on-render-error')\nraise SystemExit(regional_cli.main(args))\n", tmp_path / 'out', worker, budget, 'yes' if strict else 'no')
    assert result.returncode == expected, result.stderr
    command = json.loads(log.read_text())
    assert command[0] == '--native-build'
    assert command[command.index('--native-cache-mib') + 1] == '6144'
    assert command[command.index('--publication-bbox') + 1] == '9.0,50.0,11.0,52.0'
    assert '--incremental' in command
    assert '--stats' not in command
    assert ('Build-Abschluss:' in result.stdout) == (worker_status != 1)

def test_invalid_options_fail_without_legacy_imports_or_starting_worker():
    result = isolated("\nfrom riverfahrplan.regional_cli import main\nraise SystemExit(main(['--pbf-input', 'in.pbf', '--output', 'out', '--jobs', '0']))\n")
    assert result.returncode == 2
    assert 'jobs muss' in result.stderr

@pytest.mark.parametrize('bbox', ['one,2,3,4', '1,2,3', '3,2,1,4', '1,4,3,2'])
def test_invalid_bbox_contract(bbox):
    with pytest.raises(SystemExit) as error:
        regional_cli.make_parser().parse_args(['--pbf-input', 'in', '--output', 'out', '--region-bbox', bbox])
    assert error.value.code == 2

@pytest.mark.parametrize('case,expected,message', [('missing_config', 2, 'Rust ist der Standard'), ('unsupported', 2, 'unrecognized arguments'), ('quiet_verbose', 2, '--quiet und --verbose'), ('jobs', 2, 'Rust --jobs'), ('batch', 2, 'Batch-Limit'), ('missing_worker', 1, 'Rust-Regional-Build:'), ('nonexecutable_worker', 1, 'Rust-Regional-Build:')])
def test_native_failures_do_not_fallback_or_modify_output(tmp_path, case, expected, message):
    output = tmp_path / 'out'
    output.mkdir()
    sentinel = output / 'existing.json'
    sentinel.write_bytes(b'{"preserve":true}\n')
    worker = tmp_path / 'worker'
    started = tmp_path / 'started'
    if case != 'missing_worker':
        worker.write_text(f'#!{sys.executable}\nfrom pathlib import Path\nPath({str(started)!r}).touch()\n')
        worker.chmod(420 if case == 'nonexecutable_worker' else 493)
    result = isolated("\nfrom riverfahrplan.regional_cli import main\nargs = ['--pbf-input', 'input.pbf', '--output', sys.argv[2],\n        '--rust-command', sys.argv[3], '--native-cache-mib', '2048']\ncase = sys.argv[4]\nif case != 'missing_config':\n    args += ['--runtime-config', 'runtime.json']\nargs += {\n    'unsupported': ['--model-backend=python'],\n    'quiet_verbose': ['--quiet', '--verbose'],\n    'jobs': ['--jobs', '33'],\n    'batch': ['--native-model-batch-size', '1025'],\n}.get(case, [])\nraise SystemExit(main(args))\n", output, worker, case)
    assert result.returncode == expected, result.stderr
    assert message in result.stderr
    assert 'Traceback' not in result.stderr
    assert not started.exists()
    assert sentinel.read_bytes() == b'{"preserve":true}\n'
    assert list(output.iterdir()) == [sentinel]
