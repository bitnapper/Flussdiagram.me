"""Separate process lifetimes, verified handoff and recoverable finalization."""
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import pytest
from test_native_river_build import execute, worker, osmium
from test_native_global_publication import checked_site, snapshot

def stage(worker, name, value):
    return subprocess.run([worker, '--native-build-stage', name], input=json.dumps(value),
                          text=True, capture_output=True, timeout=120)

def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_isolated_area_enrichment_checks_inputs(worker, osmium, tmp_path):
    import sys
    from pathlib import Path
    from test_native_river_build import pbf_fixtures
    from test_native_river_areas import dataset

    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / "scripts/create-native-runtime-config.py"
    subprocess.run([sys.executable, script, config], check=True)
    runtime = json.loads(config.read_text())
    geos = {k: runtime[k] for k in ("geos_library", "geos_version")}
    source = pbf_fixtures.make_pbf(dataset().to_overpass_json(), tmp_path / "area.pbf", osmium)
    archive = tmp_path / "areas.bin"
    with archive.open("wb") as out:
        subprocess.run(
            [worker, "--native-build-stage", "areas"],
            input=json.dumps({**geos, "paths": [str(source)], "osmium_command": str(osmium)}),
            text=True, stdout=out, check=True, timeout=120,
            env={**os.environ, "FLUSSDIAGRAMME_AREA_ARCHIVE": "1"},
        )
    data = archive.read_bytes()
    directory = json.loads(data[int.from_bytes(data[-8:], "little"):-8])
    model = tmp_path / "river.json"
    model.write_text('{"wikidata_id":"QTEST","branches":[]}')
    output = tmp_path / "enriched.json"
    plan = {**geos, "archive": str(archive), "signature": "wrong",
            "request": {"schema_version": 105, "river_id": "QTEST",
                        "input_path": str(model), "output_path": str(output),
                        "input_limit_bytes": 100000, "input_sha256": checksum(model),
                        "main_coordinates": [[10, 50], [10, 50.02]]}}
    assert stage(worker, "area-enrich", plan).returncode != 0
    assert not output.exists()
    plan["signature"] = directory["signature"]
    result = stage(worker, "area-enrich", plan)
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text())["metadata"]["traversed_areas"][0]["wikidata_id"] == "Q20"
    model.write_text('{"wikidata_id":"QTEST"}')
    assert stage(worker, "area-enrich", plan).returncode != 0


def test_isolated_svg_matches_retained_rendering(worker, tmp_path):
    from flussdiagramme.worker_session import RustWorkerSession
    from test_retained_model_svg import native_model_fixture, request_for, retained

    model = native_model_fixture()
    stored = retained(model)
    expected = tmp_path / "retained.svg"
    actual = tmp_path / "isolated.svg"
    with RustWorkerSession(worker) as session:
        session.put("held", stored)
        session.operation(dict(op="model_svg_file", schema_version=96, key="held",
                               river_id=model.wikidata_id, request=request_for(model, expected)))

    request = request_for(model, actual)
    result = stage(worker, "river-svg", [model.wikidata_id, stored["model"], request])
    assert result.returncode == 0, result.stderr
    assert actual.read_bytes() == expected.read_bytes()

    request["schema_version"] = 0
    result = stage(worker, "river-svg", [model.wikidata_id, stored["model"], request])
    assert result.returncode != 0
    assert actual.read_bytes() == expected.read_bytes()
