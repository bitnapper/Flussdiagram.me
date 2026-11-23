"""Directed side topology, adjacency ties and bounded alternatives."""
from copy import deepcopy
import json
import random
import subprocess
import sys
from types import SimpleNamespace
import networkx as nx
import pytest
from riverfahrplan.osm import OsmDataset, OsmWay
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def graph_case(case):
    g = nx.DiGraph()
    edges = [(1, 10, 1.0), (10, 11, 1.0), (10, 12, 1.0), (11, 13, 1.0), (12, 13, 1.0), (13, 2, 1.0)]
    main = {1, 2, 3}
    if case == 'empty':
        edges = []
    if case == 'direct':
        edges = [(1, 2, 1.0), (1, 10, 1.0), (10, 2, 1.0)]
    if case == 'single_inner':
        edges = [(1, 10, 1.0), (10, 2, 1.0)]
    if case == 'self_return':
        edges = [(1, 10, 1.0), (10, 1, 1.0)]
    if case == 'no_path':
        edges = [(1, 10, 1.0), (11, 2, 1.0)]
    if case == 'cycle':
        edges.append((13, 10, 1.0))
    if case == 'self_loop':
        edges.append((12, 12, 0.0))
    if case == 'unrelated_cycle':
        edges += [(50, 51, 1.0), (51, 50, 1.0)]
    if case == 'reverse':
        edges = [(b, a, w) for a, b, w in edges]
    if case == 'zero_weight':
        edges = [(a, b, 0.0) for a, b, w in edges]
    if case == 'unequal':
        edges[2] = (10, 12, 0.5)
    if case == 'incoming_order':
        edges = [edges[i] for i in [0, 2, 4, 1, 3, 5]]
    if case == 'several_ports':
        edges += [(3, 12, 1.0), (11, 3, 1.0)]
    if case in {'limit16', 'limit17', 'inner80', 'inner81'}:
        count = {'limit16': 17, 'limit17': 18, 'inner80': 80, 'inner81': 81}[case]
        if case.startswith('limit'):
            edges = [(1, 10, 1.0), *[(10, n, 1.0) for n in range(20, 20 + count)], *[(n, 100, 1.0) for n in range(20, 20 + count)], (100, 2, 1.0)]
        else:
            edges = [(1, 10, 1.0), *[(n, n + 1, 1.0) for n in range(10, 10 + count - 1)], (10 + count - 1, 2, 1.0)]
    if case == 'isolated':
        g.add_nodes_from([90, 91])
    for i, (a, b, w) in enumerate(edges):
        g.add_edge(a, b, length_m=w, way_ids={100 + i, 200 + i})
    return (g, main)
