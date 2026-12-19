"""Automatic native selection must match independent Python catalogue filtering."""
import hashlib
import json
import os
from pathlib import Path
import pytest
from flussdiagramme.osm import OsmDataset
from test_native_river_build import worker, osmium, pbf_fixtures, data, execute
from test_native_runtime_profile import call

def identities(catalogue):
    return sorted(f['properties'].get('river_id') or f['properties']['wikidata_id']
                  for f in catalogue['features'])

def report(run, target):
    assert run.returncode in (0, 2), run.stderr
    result = json.loads(run.stdout)
    assert result == json.loads((target/'build-report.json').read_text())
    assert result['completed'] and all(v == 0 for v in result['retained_after'].values())
    return result

def geometry_cases():
    dataset = OsmDataset()
    dataset.merge_json({'elements': [
        {'type': 'node', 'id': 1, 'lon': 0, 'lat': 3},
        {'type': 'node', 'id': 2, 'lon': 3, 'lat': 0},
        {'type': 'node', 'id': 3, 'lon': -1, 'lat': .5},
        {'type': 'node', 'id': 4, 'lon': 2, 'lat': .5},
        {'type': 'node', 'id': 5, 'lon': 0, 'lat': 0},
        {'type': 'node', 'id': 6, 'lon': -1, 'lat': -1},
        {'type': 'way', 'id': 10, 'nodes': [1, 2], 'tags': {'waterway': 'river', 'wikidata': 'Q1'}},
        {'type': 'way', 'id': 20, 'nodes': [3, 4], 'tags': {'waterway': 'stream', 'wikidata': 'Q2'}},
        {'type': 'way', 'id': 30, 'nodes': [6, 5], 'tags': {'waterway': 'river', 'name': 'Boundary touch'}},
        {'type': 'way', 'id': 40, 'nodes': [3, 4], 'tags': {'waterway': 'stream', 'name': 'Relation'}},
        {'type': 'relation', 'id': 70, 'tags': {'type': 'waterway', 'waterway': 'stream', 'name': 'Relation'},
         'members': [{'type': 'way', 'ref': 40, 'role': 'main_stream'}]},
    ]})
    return dataset

def public_hashes(target):
    return {p.relative_to(target).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in target.rglob('*') if p.is_file() and not p.name.startswith('.')}
