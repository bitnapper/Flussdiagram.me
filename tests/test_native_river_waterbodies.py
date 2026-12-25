"""Direct standing-water snapshots match the existing Python publisher."""
import hashlib
import json
import os
import shutil
import pytest
from flussdiagramme import connected_waterbodies as water
from flussdiagramme.osm import OsmRelation
from flussdiagramme.pbf import load_pbf_dataset
from flussdiagramme.worker_session import RustWorkerSession
from test_connected_waterbodies_rust import data, CASES
from test_native_river_build import worker, osmium, pbf_fixtures, execute, checked
STATE='.native-waterbodies-state.json'

def checked_water(process,root,exit_code=0):
    assert process.returncode==exit_code,process.stderr
    report=json.loads(process.stdout)
    assert report==json.loads((root/'build-report.json').read_text()) and report['completed']
    assert all(v==0 for v in report['retained_after'].values())
    assert report['waterbodies']['enabled']
    for ack in report['waterbodies']['files']:
        b=(root/ack['path']).read_bytes();assert len(b)==ack['bytes']
        assert hashlib.sha256(b).hexdigest()==ack['sha256']
    assert {p.name for p in root.iterdir() if p.name != '.native-noop-state.json'}=={'rivers','waterbodies','build-report.json','.native-build.json','.native-build.lock'}
    return report

def snapshot(root):
    return {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file() and p.name!=STATE}


def test_native_grouped_polygons_preserve_parts_and_merge_connections(worker, osmium, tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    dataset, _ = data("grouped")
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path / "input.pbf", osmium)
    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / "scripts/create-native-runtime-config.py"
    subprocess.run([sys.executable, script, config], check=True)
    output = tmp_path / "build"
    subprocess.run(
        [worker, "--native-build", "--runtime-config", config, "--osmium-command", osmium,
         "--pbf-input", source, "--river-id", "Q1", "--waterbodies", "--output", output],
        check=True, capture_output=True, text=True, timeout=120,
    )
    lake = output / "waterbodies" / "Q2"
    model = json.loads((lake / "waterbody.json").read_text())
    assert [obj["osm_id"] for obj in model["metadata"]["osm_objects"]] == [20, 40]
    assert [river["river_id"] for river in model["connections"]] == ["Q1"]
    geometry = json.loads((lake / "Q2.geojson").read_text())["features"][0]["geometry"]
    assert geometry["type"] == "MultiPolygon"
    assert len(geometry["coordinates"]) == 2
