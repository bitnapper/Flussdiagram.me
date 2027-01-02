"""Diagnostic replay keeps report order, verified copies and inherited failures."""

import hashlib
import json
from pathlib import Path
import runpy

import pytest

from test_connected_waterbodies_rust import data
from test_native_river_build import execute, osmium, pbf_fixtures, worker


@pytest.mark.parametrize("browser", [False, True], ids=["classic", "browser"])
def test_replay_streams_report_and_rolls_back_invalid_sources(worker, osmium, tmp_path, browser):
    script = Path(__file__).resolve().parents[1] / "scripts/prepare-native-river-build.py"
    plan = runpy.run_path(str(script))["plan"]
    dataset, _ = data("grouped")
    pbf = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path / "input.pbf", osmium)
    source = tmp_path / "source"
    output = tmp_path / "replay"
    options = dict(osmium_command=osmium, waterbodies=True, website=True)
    build = plan([pbf], ["Q1"], source, **options)
    if browser:
        wasm = tmp_path / "renderer.wasm"
        wasm.write_bytes(b"\0asm\x01\0\0\0")
        build["website"]["browser_wasm"] = str(wasm)
    built = execute(worker, build)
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
    request = plan([pbf], [], output, finalize_from=source, osmium_command=osmium)
    if browser:
        installed, = (source / "site").glob("diagram-*.wasm")
        assert request["website"]["browser_wasm"] == str(installed.resolve())
        assert [f["path"] for f in original["files"]] == ["rivers/Q1/river.json.gz"]
    else:
        assert "browser_wasm" not in request["website"]
        assert len(original["files"]) == 3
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


def test_replay_preparation_checks_active_renderer_and_all_river_layouts(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/prepare-native-river-build.py"
    renderer = runpy.run_path(str(script))["_replay_renderer"]
    report = tmp_path / "build-report.json"
    classic = {"river_id": "Q2", "status": "ok", "files": [
        {"path": f"rivers/Q2/river.{ext}"} for ext in ("json", "geojson", "svg")
    ]}
    browser = {"river_id": "Q1", "status": "ok", "files": [{"path": "rivers/Q1/river.json.gz"}]}
    report.write_text(json.dumps({"rivers": [classic]}))
    assert renderer(tmp_path) is None
    report.write_text(json.dumps({"rivers": [browser]}))
    with pytest.raises(ValueError, match="no renderer configuration"):
        renderer(tmp_path)

    site = tmp_path / "site"
    site.mkdir()
    module = b"\0asm\x01\0\0\0"
    active = site / f"diagram-{hashlib.sha256(module).hexdigest()[:12]}.wasm"
    (site / "diagram-000000000000.wasm").write_bytes(b"stale")
    app = site / "app.js"

    def configure(name):
        config = json.dumps({"module": name, "compressed": True})
        app.write_text(f"window.FLUSSDIAGRAMME_RENDERER = {config};\n")

    configure("../" + active.name)
    with pytest.raises(ValueError, match="module name"):
        renderer(tmp_path)
    configure(active.name)
    with pytest.raises(ValueError, match="Missing"):
        renderer(tmp_path)
    active.write_bytes(b"bad")
    with pytest.raises(ValueError, match="header"):
        renderer(tmp_path)
    active.write_bytes(module + b"changed")
    with pytest.raises(ValueError, match="checksum mismatch"):
        renderer(tmp_path)
    active.write_bytes(module)
    assert renderer(tmp_path) == active
    report.write_text(json.dumps({"rivers": [browser, classic]}))
    with pytest.raises(ValueError, match="Q2.*conflict"):
        renderer(tmp_path)
