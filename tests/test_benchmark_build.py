import importlib.util
import json
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("benchmark", ROOT / "scripts/benchmark-build.py")
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark.platform, "platform", lambda: "test-platform")
    pbf = tmp_path / "input.osm.pbf"
    pbf.write_bytes(b"fixture")
    osmium = tmp_path / "osmium"
    osmium.write_bytes(b"fake osmium executable")
    monkeypatch.setattr(benchmark.shutil, "which", lambda name: str(osmium))
    output = tmp_path / "measurement"
    calls = []

    def build(command, check):
        calls.append(command)
        destination = Path(command[command.index("--output")+1])
        destination.mkdir()
        (destination / "build-report.json").write_text(json.dumps({"summary": {
            "requested_rivers": 3, "rendered_rivers": 3, "failed_rivers": 0}}))
        (destination / "manifest.json").write_text('{"rivers":[{"river_id":"Q1"}]}')
        (destination / "build-metrics.json").write_text(json.dumps({
            "jobs": 3, "reused_rivers": 0, "total_run_seconds": 10*len(calls),
            "parent_peak_rss_mib": 100, "river_time_totals": {"phase_seconds": {"graph_seconds": 4}}}))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(benchmark.subprocess, "run", build)
    args = ["--pbf-input", str(pbf), "--work-dir", str(output)]
    return pbf, output, calls, args


def test_repeated_builds_record_inputs_and_do_not_touch_existing_site(setup, tmp_path):
    pbf, output, calls, args = setup
    site = tmp_path / "dist-germany"
    site.mkdir()
    (site / "river.json").write_text("keep")
    assert benchmark.main(args) == 0
    report = json.loads((output / "benchmark.json").read_text())
    assert report["status"] == "complete"
    assert report["inputs_verified"] is True
    assert report["median_timings"]["total_run_seconds"] == 20
    assert report["inputs"][0]["sha256"] == benchmark.file_digest(pbf)
    assert len(calls) == 3
    assert len({c[c.index("--output")+1] for c in calls}) == 3
    assert all("--resume" not in c and "--incremental" not in c and "--catchments" not in c for c in calls)
    assert all([c[i+1] for i, arg in enumerate(c) if arg == "--wikidata-id"] == benchmark.DEFAULT_IDS for c in calls)
    assert all(c[0] == benchmark.sys.executable for c in calls)
    assert (site / "river.json").read_text() == "keep"


def test_existing_or_missing_input_never_starts_build(setup):
    pbf, output, calls, args = setup
    output.mkdir()
    (output / "keep").write_text("original")
    assert benchmark.main(args) == 1
    assert (output / "keep").read_text() == "original"
    pbf.unlink()
    assert benchmark.main(args) == 1
    assert calls == []


@pytest.mark.parametrize("mode", ["exit", "reuse", "input_changed", "same_stamp", "code_changed", "manifest_changed"])
def test_failed_or_incomparable_run_is_preserved_and_not_accepted(setup, monkeypatch, mode):
    pbf, output, calls, args = setup
    original = benchmark.subprocess.run

    def build(command, check):
        result = original(command, check)
        destination = Path(command[command.index("--output")+1])
        if mode == "exit":
            result.returncode = 1
        elif mode == "reuse":
            path = destination / "build-metrics.json"
            metrics = json.loads(path.read_text());metrics["reused_rivers"] = 1
            path.write_text(json.dumps(metrics))
        elif mode == "input_changed":
            pbf.write_bytes(b"changed")
        elif mode == "same_stamp":
            stamp = pbf.stat()
            pbf.write_bytes(b"changed")
            os.utime(pbf, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        elif mode == "code_changed":
            monkeypatch.setattr(benchmark, "generator_digest", lambda: "changed")
        elif mode == "manifest_changed" and len(calls) == 2:
            (destination / "manifest.json").write_text('{"rivers":[]}')
        return result

    monkeypatch.setattr(benchmark.subprocess, "run", build)
    assert benchmark.main(args) == 1
    report = json.loads((output / "benchmark.json").read_text())
    assert report["status"] == "failed"
    assert "median_wall_seconds" not in report
    assert (output / "run-01/build-report.json").exists()


def test_wrong_import_location_requires_current_checkout(setup, monkeypatch):
    pbf, output, calls, args = setup
    monkeypatch.setattr(benchmark.riverfahrplan, "__file__", str(pbf))
    assert benchmark.main(args) == 1
    assert calls == []
    assert not output.exists()


def test_fixed_jobs_override_auto_configuration_and_full_selection(setup):
    pbf, output, calls, args = setup
    assert benchmark.main([*args, "--jobs", "auto", "--jobs", "2", "--runs", "1", "--full"]) == 0
    assert "--wikidata-id" not in calls[0]
    assert calls[0][calls[0].index("--jobs")+1] == "2"


def test_make_uses_only_configured_extracts_and_preserves_argument_boundaries(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    for name in ["benchmark-build.sh", "project-config.sh"]:
        (repo / "scripts" / name).write_bytes((ROOT / "scripts" / name).read_bytes())
    (repo / "Makefile").write_bytes((ROOT / "Makefile").read_bytes())
    (repo / "build.local.conf").write_text("PBF_REGIONS='europe/germany europe/france'\nBUILD_JOBS=2\n")
    fake = tmp_path / "python"
    log = tmp_path / "argv.json"
    fake.write_text(f'#!{benchmark.sys.executable}\nimport json,sys\nfrom pathlib import Path\nPath({str(log)!r}).write_text(json.dumps(sys.argv[1:]))\n')
    fake.chmod(0o755)
    result = subprocess.run(["make", "benchmark", f"PYTHON={fake}", 'ARGS=--runs 1 --work-dir "space in path"'],
                            cwd=repo, env=os.environ, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    args = json.loads(log.read_text())
    assert args[:3] == ["scripts/benchmark-build.py", "--jobs", "2"]
    assert args[args.index("--work-dir")+1] == "space in path"
    assert [args[i+1] for i, a in enumerate(args) if a == "--pbf-input"] == [
        "var/pbf/germany-latest.osm.pbf", "var/pbf/france-latest.osm.pbf"]


def test_native_backend_is_explicit_and_fingerprinted(setup,monkeypatch,tmp_path):
    _,output,calls,args=setup
    worker=tmp_path/'worker';worker.write_text('binary')
    monkeypatch.setattr(benchmark,'backend_fingerprint',lambda components,command:{'components':components,'worker_sha256':benchmark.file_digest(command)})
    assert benchmark.main([*args,'--model-backend','native','--rust-command',str(worker)])==0
    report=json.loads((output/'benchmark.json').read_text())
    assert report['backend']=='native' and report['backends']['components']['model']=='native'
    assert all(c[c.index('--model-backend')+1]=='native' and c[c.index('--rust-command')+1]==str(worker) for c in calls)


def test_native_without_worker_never_starts_build(setup):
    _,output,calls,args=setup
    assert benchmark.main([*args,'--model-backend','native'])==1
    assert not calls and not output.exists()


def test_worker_change_invalidates_measurement(setup,monkeypatch,tmp_path):
    _,output,calls,args=setup
    worker=tmp_path/'worker';worker.write_text('binary')
    monkeypatch.setattr(benchmark,'backend_fingerprint',lambda components,command:{'components':components,'worker_sha256':benchmark.file_digest(command)})
    original=benchmark.subprocess.run
    def changed(command,check):
        result=original(command,check);worker.write_text('changed');return result
    monkeypatch.setattr(benchmark.subprocess,'run',changed)
    assert benchmark.main([*args,'--model-backend','native','--rust-command',str(worker)])==1
    assert json.loads((output/'benchmark.json').read_text())['status']=='failed'


@pytest.mark.parametrize('reuse', [False, True])
@pytest.mark.parametrize('structural_backend', ['python', 'rust', 'compare'])
@pytest.mark.parametrize('jobs', ['1', '2'])
def test_retained_regional_flags_are_recorded_and_forwarded(setup, monkeypatch, tmp_path, structural_backend, jobs, reuse):
    _, output, calls, args = setup
    worker = tmp_path/'worker'
    worker.write_text('binary')
    monkeypatch.setattr(benchmark, 'backend_fingerprint', lambda components, command: {'components': components})
    assert benchmark.main([*args, '--model-backend', 'native', '--rust-command', str(worker),
                           '--regional-backend', 'native', '--native-cache-mib', '6144', '--jobs', jobs,
                           '--structural-qa-backend', structural_backend, *(['--native-worker-reuse'] if reuse else [])]) == 0
    report = json.loads((output/'benchmark.json').read_text())
    assert report['backends']['regional_backend'] == 'native'
    assert report['options']['native_cache_mib'] == 6144
    assert report['options']['native_worker_reuse'] == reuse
    assert all(('--native-worker-reuse' in c) == reuse for c in calls)
    assert report['options']['structural_qa_backend'] == structural_backend
    assert report['options']['jobs'] == (jobs if jobs == 'auto' else int(jobs))
    assert report['backends']['components']['structural_qa'] == structural_backend
    assert all(c[c.index('--regional-backend')+1] == 'native' and
               c[c.index('--native-cache-mib')+1] == '6144' and
               c[c.index('--structural-qa-backend')+1] == structural_backend for c in calls)


@pytest.mark.parametrize('options', [[], ['--model-backend', 'native'],
                                    ['--model-backend', 'native', '--jobs', '1', '--native-cache-mib', '0']])
def test_invalid_retained_regional_options_do_not_start_build(setup, options):
    _, output, calls, args = setup
    assert benchmark.main([*args, '--regional-backend', 'native', *options]) == 1
    assert not calls and not output.exists()


def test_reuse_requires_native_region(setup):
    _, output, calls, args = setup
    assert benchmark.main([*args, '--native-worker-reuse']) == 1
    assert not calls and not output.exists()


def test_native_model_batch_option_is_recorded_and_forwarded(setup,monkeypatch,tmp_path):
    _,output,calls,args=setup
    worker=tmp_path/'worker';worker.write_text('binary')
    monkeypatch.setattr(benchmark,'backend_fingerprint',lambda components,command:{'components':components})
    assert benchmark.main([*args,'--model-backend','native','--regional-backend','native',
        '--rust-command',str(worker),'--jobs','1','--native-model-batch-size','4'])==0
    report=json.loads((output/'benchmark.json').read_text())
    assert report['options']['native_model_batch_size']==4
    assert all(command[command.index('--native-model-batch-size')+1]=='4' for command in calls)


@pytest.mark.parametrize('size,jobs,backend',[('-1','1','native'),('1025','1','native'),
    ('2','2','native'),('2','1','python')])
def test_native_batch_invalid_benchmark_stops_before_build(setup,monkeypatch,tmp_path,size,jobs,backend):
    _,output,calls,args=setup
    worker=tmp_path/'worker';worker.write_text('binary')
    monkeypatch.setattr(benchmark,'backend_fingerprint',lambda components,command:{'components':components})
    assert benchmark.main([*args,'--model-backend','native','--regional-backend',backend,
        '--rust-command',str(worker),'--jobs',jobs,'--native-model-batch-size',size])==1
    assert not calls and not output.exists()


def test_native_model_workers_recorded_and_forwarded(setup,monkeypatch,tmp_path):
    _,output,calls,args=setup
    worker=tmp_path/'worker';worker.write_text('binary')
    monkeypatch.setattr(benchmark,'backend_fingerprint',lambda components,command:{'components':components})
    assert benchmark.main([*args,'--model-backend','native','--regional-backend','native',
        '--rust-command',str(worker),'--jobs','1','--native-model-batch-size','4','--native-model-workers','2'])==0
    assert json.loads((output/'benchmark.json').read_text())['options']['native_model_workers']==2
    assert all(command[command.index('--native-model-workers')+1]=='2' for command in calls)


@pytest.mark.parametrize('workers,size',[('0','4'),('33','4'),('2','0')])
def test_invalid_native_workers_benchmark_never_starts(setup,workers,size):
    _,output,calls,args=setup
    assert benchmark.main([*args,'--native-model-workers',workers,'--native-model-batch-size',size])==1
    assert not calls and not output.exists()
