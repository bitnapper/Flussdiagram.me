"""Direct Rust execution connects PBF, bounded models and publication files."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import pytest
from riverfahrplan.osm import OsmDataset
from riverfahrplan.structural_qa_rust import decode as decode_structural_qa
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import data

def execute(worker, plan, env=None):
    return subprocess.run([worker, '--build-rivers'], input=json.dumps(plan), capture_output=True, text=True, timeout=120, env=env)

def checked(process, output, expected_exit=0):
    assert process.returncode == expected_exit, process.stderr
    report = json.loads(process.stdout)
    assert report == json.loads((output / 'build-report.json').read_text())
    assert report['schema_version'] == 127 and report['completed']
    assert all((value == 0 for value in report['retained_after'].values()))
    assert set((p.name for p in output.iterdir())) == {'rivers', 'build-report.json', '.native-build.json', '.native-build.lock'}
    for row in report['rivers']:
        if row['status'] == 'error':
            assert not (output / 'rivers' / row['river_id']).exists()
            continue
        assert len(row['files']) == 3
        for file in row['files']:
            content = (output / file['path']).read_bytes()
            assert len(content) == file['bytes']
            assert hashlib.sha256(content).hexdigest() == file['sha256']
    return report
