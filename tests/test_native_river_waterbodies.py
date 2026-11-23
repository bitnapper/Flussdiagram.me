"""Direct standing-water snapshots match the existing Python publisher."""
import hashlib
import json
import os
import shutil
import pytest
from riverfahrplan import connected_waterbodies as water
from riverfahrplan.osm import OsmRelation
from riverfahrplan.pbf import load_pbf_dataset
from riverfahrplan.worker_session import RustWorkerSession
from test_connected_waterbodies_rust import data, CASES
from test_native_river_build import worker, osmium, pbf_fixtures, execute, checked
STATE = '.native-waterbodies-state.json'

def checked_water(process, root, exit_code=0):
    assert process.returncode == exit_code, process.stderr
    report = json.loads(process.stdout)
    assert report == json.loads((root / 'build-report.json').read_text()) and report['completed']
    assert all((v == 0 for v in report['retained_after'].values()))
    assert report['waterbodies']['enabled']
    for ack in report['waterbodies']['files']:
        b = (root / ack['path']).read_bytes()
        assert len(b) == ack['bytes']
        assert hashlib.sha256(b).hexdigest() == ack['sha256']
    assert {p.name for p in root.iterdir() if p.name != '.native-noop-state.json'} == {'rivers', 'waterbodies', 'build-report.json', '.native-build.json', '.native-build.lock'}
    return report

def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file() and p.name != STATE}
