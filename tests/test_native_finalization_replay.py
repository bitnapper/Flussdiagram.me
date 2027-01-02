"""Diagnostic replay keeps report order, verified copies and inherited failures."""

import hashlib
import json
from pathlib import Path
import runpy

from test_connected_waterbodies_rust import data
from test_native_river_build import execute, osmium, pbf_fixtures, worker


def test_replay_streams_report_and_rolls_back_invalid_sources(worker, osmium, tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/prepare-native-river-build.py"
    plan = runpy.run_path(str(script))["plan"]
    dataset, _ = data("grouped")
    pbf = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path / "input.pbf", osmium)
    source = tmp_path / "source"
    output = tmp_path / "replay"
    options = dict(osmium_command=osmium, waterbodies=True, website=True)
    built = execute(worker, plan([pbf], ["Q1"], source, **options))
    assert built.returncode == 0, built.stderr
    report_path = source / "build-report.json"
    report = json.loads(report_path.read_bytes())
    original = report["rivers"][0]
    report["rivers"] = [
        {"river_id": "W3", "status": "deferred"},
        original,
        {"river_id": "R2", "status": "error"},
    ]
    report_path.write_text(json.dumps(report))
    digest = hashlib.sha256(report_path.read_bytes()).hexdigest()
    request = plan([pbf], [], output, finalize_from=source, **options)
    replay = execute(worker, request)
    assert replay.returncode == 2, replay.stderr
    assert replay.stdout.encode() == (output / "build-report.json").read_bytes() + b"\n"
    result = json.loads(replay.stdout)
    assert result["diagnostic_only"] and result["completed"]
    assert result["provenance"]["source_report_sha256"] == digest
    assert result["summary"] == {"requested": 3, "rendered": 1, "failed": 1}
    assert [row["river_id"] for row in result["rivers"]] == ["W3", "Q1", "R2"]
    assert result["rivers"][1]["files"] == original["files"]
    assert {p.name for p in (output / "rivers").iterdir()} == {"Q1"}
    for record in original["files"]:
        src = source / record["path"]
        dst = output / record["path"]
        assert not src.samefile(dst)
        assert dst.read_bytes() == src.read_bytes()

    bad = tmp_path / "bad"
    request["output_path"] = str(bad)
    (source / original["files"][0]["path"]).write_bytes(b"damaged")
    rejected = execute(worker, request)
    assert rejected.returncode == 1 and "checksum mismatch" in rejected.stderr
    assert not bad.exists()
    assert hashlib.sha256(report_path.read_bytes()).hexdigest() == digest
