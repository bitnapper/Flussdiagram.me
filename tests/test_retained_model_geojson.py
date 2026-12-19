"""Held-model GeoJSON keeps exact mapped geometry and transactional publication."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import pytest
from flussdiagramme.worker_session import RustWorkerSession
from flussdiagramme.native_model import read_retained_native_publication
from test_graph_rust import worker, reference
from test_river_geojson_rust import prepared, CASES
from test_native_regional_batch import prepare, job
from test_native_regional_driver import data
from test_retained_model_qa import Writes

def retained(model):
    value = json.loads(json.dumps(model, default=vars))
    if value['wikidata_id'].startswith(('R', 'W')):
        value['river_id'] = value['wikidata_id']; value['wikidata_id'] = None
    return {'model': value, 'graph': {'schema_version': 1, 'node_order': [], 'edges': [],
        'directed_votes': [], 'main_way_ids': [], 'main_way_parts': None,
        'main_edge_keys': [], 'main_edge_order': []}}
