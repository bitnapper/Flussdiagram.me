"""Held-model metadata keeps exact adapter availability, tags and owner state."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import pytest
from flussdiagramme.worker_session import RustWorkerSession
from flussdiagramme.native_model import read_retained_native_publication
from test_graph_rust import worker, reference
from test_osm_metadata_rust import example
from test_native_regional_batch import prepare, job
from test_native_regional_driver import data
from test_retained_model_qa import Writes

def retained(model, ids=(10, 10, 999)):
    model = json.loads(json.dumps(model, default=vars))
    if model['wikidata_id'].startswith(('R', 'W')):
        model['river_id'] = model['wikidata_id']; model['wikidata_id'] = None
    return {'model': model, 'graph': {'schema_version': 1, 'node_order': [], 'edges': [],
        'directed_votes': [], 'main_way_ids': list(ids), 'main_way_parts': None,
        'main_edge_keys': [], 'main_edge_order': []}}
