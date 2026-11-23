"""Stable side ports, first maximal representative and alternate segments."""
from copy import deepcopy
import json
import random
import subprocess
import sys
import networkx as nx
import pytest
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def data(case='base'):
    g = nx.DiGraph()
    for a, b, wid in [(1, 10, 10), (10, 11, 20), (11, 2, 30), (1, 12, 40), (12, 11, 50), (10, 13, 60), (13, 11, 70), (3, 14, 80), (14, 4, 90), (11, 12, 40), (12, 10, 50)]:
        g.add_edge(a, b, length_m=1000.0, way_ids={wid})
    paths = [{'nodes': [1, 10, 11, 2], 'outlet': 1, 'inlet': 2, 'length_m': 3000.0, 'opaque': 'first'}, {'nodes': [3, 14, 4], 'outlet': 3, 'inlet': 4, 'length_m': 2000.0, 'opaque': 'second'}]
    alternatives = [{'nodes': [1, 12, 11, 2]}, {'nodes': [1, 10, 13, 11, 2]}]
    index = {2: 0, 4: 1, 3: 2, 1: 3}
    dist = {2: 0.0, 4: 1000.0, 3: 2000.0, 1: 3000.0}
    if case == 'equal_representative':
        paths[1]['length_m'] = 3000.0
    if case == 'second_representative':
        paths[1]['length_m'] = 4000.0
    if case == 'same_ports':
        paths[1] = dict(paths[0], nodes=[1, 12, 11, 2])
    if case == 'duplicate_object':
        paths.append(paths[0])
    if case == 'no_alternatives':
        alternatives = []
    if case == 'same_primary':
        alternatives = [{'nodes': paths[0]['nodes']}]
    if case == 'new_first':
        alternatives = [{'nodes': [12, 11, 2]}]
    if case == 'new_last':
        alternatives = [{'nodes': [1, 10, 13]}]
    if case == 'reverse_alternate':
        alternatives = [{'nodes': [11, 12, 10]}]
    if case == 'duplicate_alternative':
        alternatives.append(alternatives[0])
    if case == 'same_section_identity':
        g[10][13]['way_ids'] = {40}
        g[13][11]['way_ids'] = {50}
        alternatives.append(alternatives[1])
    if case == 'equal_km':
        dist = {n: 0.0 for n in dist}
    if case == 'nonmonotonic_km':
        dist = {2: 3000.0, 4: -1000.0, 3: 0.0, 1: 1000.0}
    if case == 'index_ties':
        index = {n: 0 for n in index}
        dist = {n: 0.0 for n in dist}
    if case == 'zero_span':
        g[1][10]['length_m'] = 0.0
        g[10][11]['length_m'] = 0.0
    if case == 'float_sequence':
        g[1][10]['length_m'] = 1e+16
        g[10][11]['length_m'] = 1.0
        g[11][2]['length_m'] = 1.0
    if case == 'repeated_primary':
        g.add_edge(11, 10, length_m=1000.0, way_ids={20})
        paths[0]['nodes'] = [1, 10, 11, 10, 11, 2]
    if case == 'repeated_alternate':
        g.add_edge(12, 1, length_m=1000.0, way_ids={40})
        alternatives[0]['nodes'] = [1, 12, 1, 12, 11, 2]
    return (g, paths, alternatives, index, dist)
