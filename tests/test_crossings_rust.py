"""Crossing semantics, exact decimal rounding and complete model parity."""
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import pytest
from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay
spec = importlib.util.spec_from_file_location('crossing_fixtures', Path(__file__).with_name('test_graph_rust.py'))
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
worker = fixtures.worker
osmium = fixtures.osmium
reference = fixtures.reference

def synthetic():
    data = OsmDataset()
    for id, lon, lat in [(1, 10., 50.), (2, 10., 50.01), (3, 10., 50.02),
                         (4, 9.99, 50.005), (5, 10.01, 50.005),
                         (6, 9.99, 50.015), (7, 10.01, 50.015)]:
        data.nodes[id] = OsmNode(id, lon, lat, {})
    data.ways[10] = OsmWay(10, [1, 2, 3], {'waterway': 'river', 'wikidata': 'QTEST'})
    data.ways[21] = OsmWay(21, [6, 7, 4, 5], {'bridge': 'yes', 'highway': '', 'name': 'Brücke 🦦'})
    data.ways[20] = OsmWay(20, [4, 5], {'bridge': 'aqueduct'})
    return data, [1, 2, 3], {1: 0., 2: 1112., 3: 2224.}, {10}

@pytest.mark.parametrize('payload', [
    {}, {'schema_version': 99, 'nodes': [], 'ways': [], 'segments': [], 'main_way_ids': []},
    {'schema_version': 14, 'nodes': [], 'ways': [], 'segments': [], 'main_way_ids': [], 'extra': True},
    {'schema_version': 14, 'nodes': [], 'ways': [], 'segments': [{'nodes': [1, 2], 'length_m': 1, 'start_distance_m': 0}], 'main_way_ids': []},
])
def test_worker_rejects_invalid_contract(payload, worker):
    result = subprocess.run([worker, '--crossings'], input=json.dumps(payload), text=True, capture_output=True)
    assert result.returncode != 0
    assert result.stdout == ''
    assert result.stderr
