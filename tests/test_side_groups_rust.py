"""Exact overlap merge order, path identity and native evidence auditing."""
from copy import deepcopy
import json
import random
import subprocess
import sys
import pytest
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def candidates(case):
    routes = {'empty': [], 'one': [[1, 2]], 'disjoint': [[1, 2], [3, 4]], 'shared_port': [[1, 2], [1, 3]], 'shared_inner': [[1, 9, 2], [3, 9, 4]], 'reverse': [[1, 2], [2, 1]], 'repeat_node': [[1, 1, 2], [2, 2, 3]], 'empty_routes': [[], [], [1], []], 'bridge_two': [[1], [2], [1, 2]], 'bridge_three': [[1], [2], [3], [1, 2, 3]], 'bridge_some': [[1], [2], [3], [4], [1, 3]], 'target_middle': [[9], [1], [2], [3], [1, 2, 3]], 'chain': [[1, 2], [3, 4], [2, 3], [4, 5]], 'equal_copies': [[1, 2], [1, 2]], 'duplicate_object': [[1, 2], [1, 2]], 'big_ids': [[-2 ** 63, 2 ** 60], [2 ** 60, 2 ** 63 - 1]], 'set_collisions': [[0, 8, 16], [1, 9, 17], [2, 10, 18], [0, 1, 2]], 'nonmonotonic': [[10], [8], [6], [4], [2], [10, 6, 2], [8, 4, 6]], 'tuple_nodes': [(1, 2), (2, 3)]}[case]
    result = [{'nodes': nodes, 'outlet': nodes[0] if nodes else None, 'inlet': nodes[-1] if nodes else None, 'length_m': float(i), 'alternatives': [{'opaque': 'preserve'}], 'metadata': {'qa': ['keep'], 'river_id': 'QKEEP'}} for i, nodes in enumerate(routes)]
    if case == 'duplicate_object':
        result[1] = result[0]
    return result

def assert_identity(expected, actual):
    assert len(expected) == len(actual)
    for e, a in zip(expected, actual):
        assert e['nodes'] == a['nodes'] and list(e['nodes']) == list(a['nodes'])
        assert len(e['paths']) == len(a['paths'])
        assert all((x is y for x, y in zip(e['paths'], a['paths'])))
