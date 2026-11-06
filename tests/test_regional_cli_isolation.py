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
    # -S excludes site-packages as well: Rust CLI operation needs only stdlib.
    guard = '''
import importlib.abc
import sys
sys.path.insert(0, sys.argv[1])
blocked = {'riverfahrplan.regional', 'riverfahrplan.graph', 'riverfahrplan.hydrology',
           'riverfahrplan.pipeline', 'riverfahrplan.svg_renderer', 'riverfahrplan.catalogue',
           'riverfahrplan.worker_session', 'networkx', 'shapely', 'pyproj', 'requests'}
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, *args):
        if any(fullname == name or fullname.startswith(name + '.') for name in blocked):
            raise AssertionError('legacy/third-party import: ' + fullname)
sys.meta_path.insert(0, Guard())
'''
    return subprocess.run([sys.executable, '-I', '-S', '-c', guard + code,
                           str(ROOT/'src'), *map(str, arguments)],
                          capture_output=True, text=True, timeout=20)


def test_help_and_installed_entry_target_without_legacy_imports():
    metadata = (ROOT/'pyproject.toml').read_text()
    entry = re.search(r'^riverfahrplan-regional-build = "([^"]+)"', metadata, re.M)[1]
    assert entry == 'riverfahrplan.regional_cli:main'
    result = isolated('''
from riverfahrplan.regional_cli import main
raise SystemExit(main(['--help']))
''')
    assert result.returncode == 0, result.stderr
    assert '--build-engine' in result.stdout and '--stats' in result.stdout


@pytest.mark.parametrize('budget', ['auto', '6144'])
@pytest.mark.parametrize('worker_status,strict,expected', [(0, False, 0), (2, False, 0), (2, True, 1), (1, False, 1)])
def test_native_command_runs_with_legacy_imports_blocked(tmp_path, budget, worker_status, strict, expected):
    worker = tmp_path/'worker'
    log = tmp_path/'arguments.json'
    report = {'completed': True, 'workers': 1,
              'summary': {'requested': 1, 'rendered': int(worker_status == 0), 'failed': int(worker_status == 2),
                          'deferred': 0, 'review_required': 0},
              'cache': {'rebuilt': 0, 'reused': int(worker_status == 0)}}
    worker.write_text(f'#!{sys.executable}\nimport json,sys\nfrom pathlib import Path\n'
                      f'Path({str(log)!r}).write_text(json.dumps(sys.argv[1:]))\n'
                      f'print({json.dumps(report)!r})\n'
                      'print("Rust: selected 1 river targets", file=sys.stderr)\n'
                      f'sys.exit({worker_status})\n')
    worker.chmod(0o755)
    result = isolated('''
from riverfahrplan import regional_cli, regional_native_cli
regional_native_cli.available_memory_mib = lambda: 8192
args = ['--pbf-input', 'input.pbf', '--output', sys.argv[2],
        '--rust-command', sys.argv[3], '--runtime-config', 'runtime.json',
        '--native-cache-mib', sys.argv[4], '--jobs', 'auto', '--stats', '--incremental',
        '--wikidata-id', 'Q1', '--region-bbox', '9,50,11,52']
if sys.argv[5] == 'yes': args.append('--fail-on-render-error')
raise SystemExit(regional_cli.main(args))
''', tmp_path/'out', worker, budget, 'yes' if strict else 'no')
    assert result.returncode == expected, result.stderr
    command = json.loads(log.read_text())
    assert command[0] == '--native-build'
    assert command[command.index('--native-cache-mib') + 1] == '6144'
    assert command[command.index('--publication-bbox') + 1] == '9.0,50.0,11.0,52.0'
    assert '--incremental' in command
    assert '--stats' not in command
    assert ('Build-Abschluss:' in result.stdout) == (worker_status != 1)


def test_invalid_options_fail_without_legacy_imports_or_starting_worker():
    result = isolated('''
from riverfahrplan.regional_cli import main
raise SystemExit(main(['--pbf-input', 'in.pbf', '--output', 'out', '--jobs', '0']))
''')
    assert result.returncode == 2
    assert "jobs muss" in result.stderr


@pytest.mark.parametrize('strict', [False, True])
def test_explicit_python_fallback_preserves_inputs_and_status(tmp_path, monkeypatch, strict):
    from riverfahrplan import regional
    from riverfahrplan.osm import OsmDataset
    imports, builds = [], []
    def load(path, command, filters):
        imports.append((path, command, filters))
        return OsmDataset()
    def build(*args, **kwargs):
        builds.append(kwargs)
        return {'summary': {'newly_rendered_rivers': 0, 'reused_rivers': 0, 'failed_rivers': 1,
                            'requested_rivers': 1, 'catalogue_rivers': 1}}
    monkeypatch.setattr(regional, 'load_pbf_dataset', load)
    monkeypatch.setattr(regional, 'build_regional_site', build)
    argv = ['--build-engine', 'python', '--pbf-input', 'in.pbf', '--output', str(tmp_path),
            '--layout-preset', 'wide', '--vertical-scale', 'proportional', '--jobs', '2',
            '--incremental', '--wikidata-id', 'Q1']
    if strict:
        argv.append('--fail-on-render-error')
    assert regional_cli.main(argv) == int(strict)
    assert len(imports) == 2 and len(builds) == 1
    assert builds[0]['layout_preset'] == 'wide' and builds[0]['vertical_scale'] == 'proportional'
    assert builds[0]['native_cache_mib'] == 2048 and builds[0]['incremental']
    assert builds[0]['jobs'] == 2 and builds[0]['wikidata_ids'] == ['Q1']


def test_legacy_exports_and_renderer_choices_remain_compatible():
    from riverfahrplan import regional, catalogue, svg_renderer, web_assets, build_options, system_memory
    assert regional.main is regional_cli.main
    assert regional.make_parser is regional_cli.make_parser
    assert regional._available_memory_mib is system_memory.available_memory_mib
    assert regional._parse_jobs is build_options.parse_jobs
    assert catalogue.parse_region_bbox is build_options.parse_region_bbox
    assert tuple(sorted(svg_renderer.SVG_LAYOUT_PRESETS)) == build_options.LAYOUT_PRESET_NAMES
    assert svg_renderer.DEFAULT_LAYOUT_PRESET == build_options.DEFAULT_LAYOUT_PRESET
    assert svg_renderer.DEFAULT_VERTICAL_SCALE == build_options.DEFAULT_VERTICAL_SCALE
    assert svg_renderer.VERTICAL_SCALE_MODES == build_options.VERTICAL_SCALE_MODES
    assert web_assets.DEFAULT_SITE_URL == build_options.DEFAULT_SITE_URL


@pytest.mark.parametrize('bbox', ['one,2,3,4', '1,2,3', '3,2,1,4', '1,4,3,2'])
def test_invalid_bbox_contract(bbox):
    with pytest.raises(SystemExit) as error:
        regional_cli.make_parser().parse_args(['--pbf-input', 'in', '--output', 'out', '--region-bbox', bbox])
    assert error.value.code == 2


@pytest.mark.parametrize("case,expected,message", [
    ("missing_config", 2, "Rust ist der Standard"),
    ("unsupported", 2, "Zusatzoptionen"),
    ("quiet_verbose", 2, "--quiet und --verbose"),
    ("jobs", 2, "Rust --jobs"),
    ("batch", 2, "Batch-Limit"),
    ("missing_worker", 1, "Rust-Regional-Build:"),
    ("nonexecutable_worker", 1, "Rust-Regional-Build:"),
])
def test_native_failures_do_not_fallback_or_modify_output(tmp_path, case, expected, message):
    output = tmp_path / "out"
    output.mkdir()
    sentinel = output / "existing.json"
    sentinel.write_bytes(b'{"preserve":true}\n')
    worker = tmp_path / "worker"
    started = tmp_path / "started"
    if case != "missing_worker":
        worker.write_text(
            f"#!{sys.executable}\nfrom pathlib import Path\n"
            f"Path({str(started)!r}).touch()\n"
        )
        worker.chmod(0o644 if case == "nonexecutable_worker" else 0o755)
    result = isolated("""
from riverfahrplan.regional_cli import main
args = ['--pbf-input', 'input.pbf', '--output', sys.argv[2],
        '--rust-command', sys.argv[3], '--native-cache-mib', '2048']
case = sys.argv[4]
if case != 'missing_config':
    args += ['--runtime-config', 'runtime.json']
args += {
    'unsupported': ['--model-backend=python'],
    'quiet_verbose': ['--quiet', '--verbose'],
    'jobs': ['--jobs', '33'],
    'batch': ['--native-model-batch-size', '1025'],
}.get(case, [])
raise SystemExit(main(args))
""", output, worker, case)
    assert result.returncode == expected, result.stderr
    assert message in result.stderr
    assert "Traceback" not in result.stderr
    assert not started.exists()
    assert sentinel.read_bytes() == b'{"preserve":true}\n'
    assert list(output.iterdir()) == [sentinel]
