"""Terminal-parent proof must precede distances without changing full models."""
import copy
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys
import networkx as nx
import pytest
from native_test_api import build_graph
from native_test_api import build_river_model
from riverfahrplan.osm import OsmNode, OsmRelation, OsmWay

def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result
fixtures = module('stem_graph_fixtures', 'test_graph_rust.py')
terminals = module('stem_terminal_fixtures', 'test_terminal_connections.py')
reference = fixtures.reference
worker = fixtures.worker
osmium = fixtures.osmium

@pytest.mark.parametrize('change', ['schema', 'duplicate', 'length', 'negative', 'mouth', 'overflow', 'extra'])
def test_invalid_native_position_requests_fail_visibly(change, worker):
    request = {'schema_version': 11, 'path': [1, 2, 3], 'edge_lengths_m': [1.0, 2.0], 'terminal_mouth_node_id': None}
    if change == 'schema':
        request['schema_version'] = 10
    if change == 'duplicate':
        request['path'] = [1, 2, 1]
    if change == 'length':
        request['edge_lengths_m'] = [1.0]
    if change == 'negative':
        request['edge_lengths_m'] = [-1.0, 2.0]
    if change == 'mouth':
        request['terminal_mouth_node_id'] = 2
    if change == 'overflow':
        request['edge_lengths_m'] = [1e+308, 1e+308]
    if change == 'extra':
        request['unexpected'] = True
    result = subprocess.run([worker, '--stem-positions'], input=json.dumps(request), text=True, capture_output=True, timeout=10)
    assert result.returncode == 1 and result.stdout == '' and result.stderr

