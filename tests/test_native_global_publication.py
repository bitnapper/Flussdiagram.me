"""Direct native site data matches independent Python publication contracts."""
import hashlib
import json
import os
import shutil
import pytest
from flussdiagramme import connected_waterbodies as water
from flussdiagramme.catalogue_tiles import write_web_catalogue
from flussdiagramme.pbf import load_pbf_dataset
from flussdiagramme.worker_session import RustWorkerSession
from test_native_river_waterbodies import CASES
from test_native_river_build import worker, osmium, execute, checked
STATE = '.native-publication-state.json'

def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*')
            if p.is_file() and p.name != STATE}

def checked_site(process, root, code=0):
    assert process.returncode == code, process.stderr
    result = json.loads(process.stdout)
    assert result == json.loads((root/'build-report.json').read_text())
    assert result['completed'] and all(v == 0 for v in result['retained_after'].values())
    assert result['publication']['enabled']
    for ack in result['publication']['files']:
        content = (root/ack['path']).read_bytes()
        assert len(content) == ack['bytes']
        assert hashlib.sha256(content).hexdigest() == ack['sha256']
    return result
