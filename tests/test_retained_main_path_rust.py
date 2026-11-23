"""Native retained graph composition preserves ID collisions and tie order."""
import json
import random
import subprocess
import pytest
from native_test_api import build_graph
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures

def packet(edges, votes=None):
    if votes is None:
        votes = [(a, b, 1) for a, b, length in edges]
    nodes = dict.fromkeys((n for a, b, length in edges for n in (a, b)))
    keys = [tuple(sorted((a, b))) for a, b, length in edges]
    return {'schema_version': 1, 'node_order': list(nodes), 'edges': [{'nodes': [a, b], 'length_m': length, 'way_ids': [1], 'is_main': True} for a, b, length in edges], 'directed_votes': [{'nodes': [a, b], 'votes': n} for a, b, n in votes], 'main_way_ids': [1], 'main_edge_keys': [list(k) for k in sorted(set(keys))], 'main_edge_order': [list(k) for k in dict.fromkeys(keys)], 'main_way_parts': None}
