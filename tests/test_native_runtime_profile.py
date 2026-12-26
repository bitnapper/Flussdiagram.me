"""Installed native defaults and plans match the independent Python preparation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import pytest
from test_native_river_build import worker, osmium, pbf_fixtures, data

def call(worker, args, env=None, cwd=None):
    return subprocess.run([worker, *args], capture_output=True, text=True, timeout=120, env=env, cwd=cwd)

def test_help_is_native(worker):
    result = call(worker, ['--native-build', '--help'])
    assert result.returncode == 0 and '--runtime-config' in result.stdout


@pytest.mark.parametrize("mode", ["summary", "timings"])
def test_cli_report_matches_full_completion(worker, osmium, tmp_path, mode):
    import sys
    from flussdiagramme.native_build_output import completion

    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / "scripts/create-native-runtime-config.py"
    subprocess.run([sys.executable, script, config], check=True)
    source = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path / "input.pbf", osmium)
    output = tmp_path / "site-output"
    result = call(worker, [
        "--native-build", "--runtime-config", config, "--osmium-command", osmium,
        "--pbf-input", source, "--river-id", "QTEST", "--river-id", "QOTHER",
        "--waterbodies", "--publication", "--output", output, "--cli-report", mode,
    ])
    assert result.returncode == 0, result.stderr
    full = json.loads((output / "build-report.json").read_text())
    compact = json.loads(result.stdout)
    assert full["publication"]["files"] and "files" not in compact["publication"]
    assert full["structural_qa"] is not None and "structural_qa" not in compact
    assert len(compact["rivers"]) == (2 if mode == "timings" else 0)
    stats = mode == "timings"
    assert list(completion(compact, 10, output, stats=stats)) == list(
        completion(full, 10, output, stats=stats))


def test_publication_limits_keep_explicit_file_limit_compatible(worker, osmium, tmp_path):
    import sys

    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / "scripts/create-native-runtime-config.py"
    subprocess.run([sys.executable, script, config], check=True)
    source = pbf_fixtures.make_pbf(data().to_overpass_json(), tmp_path / "input.pbf", osmium)
    common = ["--native-build", "--runtime-config", config, "--pbf-input", source,
              "--river-id", "QTEST", "--publication", "--output", tmp_path / "out"]
    for number, (extra, single, aggregate) in enumerate([
        ([], 512, 8192),
        (["--file-limit-mib", "3"], 3, None),
        (["--file-limit-mib", "3", "--publication-limit-mib", "32"], 3, 32),
    ]):
        path = tmp_path / f"plan-{number}.json"
        result = call(worker, [*common, *extra, "--plan", path])
        assert result.returncode == 0, result.stderr
        plan = json.loads(path.read_text())
        assert plan["file_limit_bytes"] == single * 1024**2
        assert plan.get("publication_limit_bytes") == (aggregate and aggregate * 1024**2)
    result = call(worker, [*common, "--publication-limit-mib", "0", "--plan", tmp_path / "bad"])
    assert result.returncode != 0 and not (tmp_path / "bad").exists()
