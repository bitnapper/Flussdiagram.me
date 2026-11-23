"""Direct point classification, terminal merging and full-model parity."""
import copy
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys
import pytest
from riverfahrplan import feature_specs
from riverfahrplan.feature_specs import FeatureSpec, FeatureVariant
from native_test_api import build_graph
from native_test_api import build_river_model
from riverfahrplan.osm import OsmDataset, OsmNode

def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result
fixtures = module('events_graph_fixtures', 'test_graph_rust.py')
features = module('events_feature_fixtures', 'test_feature_pipeline.py')
reference = fixtures.reference
worker = fixtures.worker
osmium = fixtures.osmium

def point_case(tags, distances=None):
    dataset = OsmDataset()
    nodes = [9007199254740993 + i for i in range(len(tags))]
    for node, values in zip(nodes, tags):
        dataset.nodes[node] = OsmNode(node, 10.0, 51.0, values)
    distances = distances if distances is not None else [0.0, *[i * 123.456789 for i in range(1, len(tags))]]
    return (dataset, nodes, dict(zip(nodes, distances)))

@pytest.mark.parametrize('change', ['schema', 'empty', 'duplicate', 'negative', 'start', 'order', 'kind', 'extra'])
def test_invalid_worker_requests_are_visible(change, worker):
    request = {'schema_version': 12, 'nodes': [{'id': 1, 'distance_m': 0.0, 'tags': {}}, {'id': 2, 'distance_m': 1.0, 'tags': {}}], 'feature_specs': []}
    if change == 'schema':
        request['schema_version'] = 11
    if change == 'empty':
        request['nodes'] = []
    if change == 'duplicate':
        request['nodes'][1]['id'] = 1
    if change == 'negative':
        request['nodes'][1]['distance_m'] = -1.0
    if change == 'start':
        request['nodes'][0]['distance_m'] = 1.0
    if change == 'order':
        request['nodes'].append({'id': 3, 'distance_m': 0.5, 'tags': {}})
    if change == 'kind':
        request['feature_specs'] = [{'kind': '', 'tags': [], 'present_tags': [], 'variants': []}]
    if change == 'extra':
        request['unexpected'] = True
    output = subprocess.run([worker, '--path-events'], input=json.dumps(request), text=True, capture_output=True, timeout=10)
    assert output.returncode == 1 and output.stdout == '' and output.stderr

