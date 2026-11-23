"""Mapped tunnel runs, physical thresholds and exact side projection."""
from copy import deepcopy
import json
import math
import random
import subprocess
import sys
from types import SimpleNamespace
import networkx as nx
import pytest
import native_test_api as hydrology
from riverfahrplan.model import RiverBranch
from riverfahrplan.osm import OsmDataset, OsmWay
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def data(case='base'):
    d = OsmDataset()
    g = nx.Graph()
    path = [1, 2, 3, 4, 5]
    dist = {n: (n - 1) * 100.0 for n in path}
    for wid, tags in {10: {'tunnel': 'yes'}, 20: {}, 30: {'tunnel': 'yes'}, 40: {'tunnel': 'yes'}, 50: {'tunnel': 'yes'}}.items():
        d.ways[wid] = OsmWay(wid, [], tags)
    for (a, b), wid in zip(zip(path, path[1:]), [10, 20, 30, 40]):
        g.add_edge(a, b, length_m=100.0, way_ids={wid, 50})
    result = SimpleNamespace(graph=g, main_way_ids={10, 20, 30, 40})
    branch = RiverBranch(10, 'side_stream', 'Side', 1, 0.0, way_ids=[10, 20, 30, 40], path_node_ids=path, path_length_km=0.4, connections=[{'node_id': 1, 'role': 'outlet', 'km': 5.0}, {'node_id': 5, 'role': 'inlet', 'km': 1.0}])
    if case == 'full':
        d.ways[20].tags = {'tunnel': 'yes'}
    if case == 'none':
        [w.tags.clear() for w in d.ways.values()]
    if case == 'culvert':
        [w.tags.update(tunnel=' CULVERT ', covered='yes', location='underground') for w in d.ways.values()]
    if case == 'covered':
        [w.tags.update(tunnel='no', covered='yes') for w in d.ways.values()]
    if case == 'location':
        [w.tags.update(tunnel='false', location='underground') for w in d.ways.values()]
    if case == 'zero_tunnel':
        [w.tags.update(tunnel='0') for w in d.ways.values()]
    if case == 'unicode':
        [w.tags.update(tunnel='\x1cYES\x85\xa0') for w in d.ways.values()]
    if case == 'empty_tunnel':
        [w.tags.update(tunnel='\x1c\x85\xa0', covered='YES') for w in d.ways.values()]
    if case == 'other_tunnel':
        [w.tags.update(tunnel='Kelvin') for w in d.ways.values()]
    if case == 'mixed_way':
        result.main_way_ids = {20}
        branch.way_ids = [20]
    if case == 'empty_path':
        path = []
        branch.path_node_ids = []
    if case == 'singleton':
        path = [1]
        branch.path_node_ids = [1]
    if case == 'no_length':
        branch.path_length_km = None
    if case == 'zero_length':
        branch.path_length_km = 0.0
    if case == 'no_ports':
        branch.connections = []
    if case == 'missing_inlet':
        branch.connections.pop()
    if case == 'duplicate_roles':
        branch.connections.append({'node_id': 5, 'role': 'inlet', 'km': 2.0})
    if case == 'interior_port':
        branch.connections.append({'node_id': 3, 'role': 'outlet', 'km': 99.0})
    if case == 'same_port_km':
        branch.connections[1]['km'] = 5.0
    if case == 'string_port':
        branch.connections[0]['node_id'] = '1'
    if case == 'float_port':
        branch.connections[0]['node_id'] = 1.0
    if case == 'bool_port':
        branch.connections[0]['node_id'] = True
    if case == 'reverse':
        path.reverse()
        branch.path_node_ids = path
    if case == 'nonmonotonic':
        dist = {n: 400.0 - dist[n] for n in dist}
    return (d, result, path, dist, branch)
