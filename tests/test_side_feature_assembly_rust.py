"""Complete native side association, physical metrics, metadata and alias replay."""
from copy import deepcopy
from dataclasses import asdict
import json
import subprocess
import pytest
import native_test_api as hydrology
from native_test_api import build_graph
from riverfahrplan.model import RiverBranch, RiverEvent
from riverfahrplan.osm import OsmRelation
from test_side_point_events_rust import side_data
from test_side_point_events_rust import TAGS
from test_passage_nodes_rust import fixtures
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def prepared(fork=True):
    d = side_data(fork)
    g = build_graph(d, 'QTEST')
    m = hydrology.build_river_model(d, g, 'QTEST')
    branches = deepcopy(m.branches)
    for b in branches:
        b.side_events.clear()
        b.side_tributaries.clear()
    return (d, g, m, branches)

@pytest.mark.parametrize('payload', [{}, {'schema_version': 41, 'mode': 'unknown'}, {'schema_version': 40, 'mode': 'finish', 'frames': [], 'external': [], 'assigned_events': []}, {'schema_version': 41, 'mode': 'finish', 'frames': [], 'external': [{}], 'assigned_events': []}, {'schema_version': 41, 'mode': 'finish', 'frames': [], 'external': [], 'assigned_events': [], 'extra': 1}])
def test_invalid_requests(payload, worker):
    out = subprocess.run([str(worker), '--side-feature-assembly'], input=json.dumps(payload), text=True, capture_output=True)
    assert out.returncode != 0 and (not out.stdout)
