"""Downstream dam alignment, stable ties, strict transport and model parity."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import pytest
from flussdiagramme.model import RiverEvent, RiverPassage
spec = importlib.util.spec_from_file_location(
    "dam_graph_fixtures", Path(__file__).with_name("test_graph_rust.py"))
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
worker = fixtures.worker
osmium = fixtures.osmium
reference = fixtures.reference

def passage(node=1, lower=1., upper=2., kind="way", ident=100):
    return RiverPassage(kind, ident, "reservoir", "See 🦖", node, node + 1, lower, upper)

def event(nodes=(1,), kind="dam"):
    return RiverEvent(None, 8., kind, "Staumauer 🐈", object_type="relation", osm_id=2**60,
                      match_method="shared_main_nodes", matched_node_ids=list(nodes),
                      matched_km_range=[7., 9.], side_distance_km=2., side_route_index=3)

@pytest.mark.parametrize("change", ["schema", "unknown", "field", "boolean_id", "reversed", "infinite"])
def test_native_request_rejection(change, worker):
    request = {"schema_version": 16, "events": [{"kind": "dam", "matched_node_ids": [1]}],
               "passages": [{"object_type": "way", "osm_id": 2, "downstream_node_id": 1,
                             "downstream_km": 1., "upstream_km": 2.}]}
    if change == "schema": request["schema_version"] = 15
    if change == "unknown": request["extra"] = 0
    if change == "field": request["events"][0]["extra"] = 0
    if change == "boolean_id": request["passages"][0]["osm_id"] = True
    if change == "reversed": request["passages"][0]["upstream_km"] = 0.
    if change == "infinite": request["passages"][0]["downstream_km"] = float("inf")
    result = subprocess.run([worker, "--dam-boundaries"], input=json.dumps(request),
                            text=True, capture_output=True)
    assert result.returncode != 0
    assert not result.stdout
