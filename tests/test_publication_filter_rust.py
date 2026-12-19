"""Publication filters preserve evidence, ordering and original branch aliases."""
from copy import deepcopy
import pytest
from flussdiagramme.model import RiverBranch
from test_passage_nodes_rust import fixtures
worker = fixtures.worker
reference = fixtures.reference

def branch():
    return RiverBranch(10, "side_stream", "Canal", 1, 0., rejoin_node_id=3,
                       relation_id=20, connections=[{"node_id": 1}, {"node_id": 3}])
