"""Native main selection must preserve exact topology and tie decisions."""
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
from flussdiagramme.pbf import REGIONAL_FILTER_EXPRESSIONS, load_pbf_dataset
SPEC = importlib.util.spec_from_file_location("path_graph_fixtures", Path(__file__).with_name("test_graph_rust.py"))
fixtures = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixtures)
reference = fixtures.reference
worker = fixtures.worker
osmium = fixtures.osmium

@pytest.mark.parametrize("mode,payload", [
    ("--main-components", {"schema_version": 7, "edges": []}),
    ("--main-components", {"schema_version": 8, "edges": [{"nodes": [1, 1], "length_m": 1}]}),
    ("--main-components", {"schema_version": 8, "edges": [{"nodes": [1, 2], "length_m": -1}]}),
    ("--main-components", {"schema_version": 8, "edges": [{"nodes": [1, 2], "length_m": 1}, {"nodes": [2, 1], "length_m": 1}]}),
    ("--main-components", {"schema_version": 8, "edges": [], "unexpected": True}),
    ("--main-path", {"schema_version": 8, "components": [], "sum_mode": "plain", "directed_votes": []}),
    ("--main-path", {"schema_version": 9, "components": [], "sum_mode": "unknown", "directed_votes": []}),
    ("--main-path", {"schema_version": 9, "components": [{"node_order": [1, 2], "adjacency": [[{"node": 2, "length_m": 1}], []]}], "sum_mode": "plain", "directed_votes": []}),
])
def test_native_rejects_invalid_request(mode, payload, worker):
    output = subprocess.run([worker, mode], input=json.dumps(payload), capture_output=True, text=True, timeout=10)
    assert output.returncode == 1 and output.stdout == "" and output.stderr

