"""Native exact PROJ geodesy, relation components and short-circuit tunnel flags."""
from copy import deepcopy
import json
import math
import networkx as nx
import random
import subprocess
import sys
import pytest
import native_test_api as hydrology
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def data(case='base'):
    d = OsmDataset()
    for n, (lon, lat) in {1: (10.0, 51.0), 2: (10.001, 51.0), 3: (10.002, 51.0), 4: (10.003, 51.0), 5: (11.0, 51.0), 6: (11.001, 51.0)}.items():
        d.nodes[n] = OsmNode(n, lon, lat)
    d.ways[10] = OsmWay(10, [1, 2], {'waterway': 'stream', 'tunnel': 'yes'})
    d.ways[20] = OsmWay(20, [2, 3, 4], {'waterway': 'stream', 'tunnel': 'yes'})
    d.ways[30] = OsmWay(30, [5, 6], {'waterway': 'stream', 'tunnel': 'yes'})
    rel = OsmRelation(900, {'type': 'waterway', 'waterway': 'stream'}, [{'type': 'way', 'ref': i} for i in [10, 20, 30]])
    d.relations[900] = rel
    way = d.ways[10]
    if case == 'long_way':
        way.node_ids = [1, 2, 3, 4]
    if case == 'surface_way':
        way.tags['tunnel'] = 'no'
    if case == 'culvert':
        [w.tags.update(tunnel='culvert', covered='yes') for w in d.ways.values()]
    if case == 'covered':
        [w.tags.update(tunnel='no', covered='yes') for w in d.ways.values()]
    if case == 'missing_middle':
        del d.nodes[2]
    if case == 'duplicate_node':
        way.node_ids = [1, 1, 2, 2]
    if case == 'duplicate_members':
        rel.members *= 2
    if case == 'reverse_member':
        d.ways[40] = OsmWay(40, [4, 3, 2], {'tunnel': 'yes'})
        rel.members.append({'type': 'way', 'ref': 40})
    if case == 'missing_way':
        rel.members.append({'type': 'way', 'ref': 999})
    if case == 'node_member':
        rel.members.append({'type': 'node', 'ref': 'ignored'})
    if case == 'string_members':
        [m.update(ref=str(m['ref'])) for m in rel.members]
    if case == 'float_members':
        [m.update(ref=float(m['ref']) + 0.1) for m in rel.members]
    if case == 'empty_members':
        rel.members = []
    if case in {'side_stream', 'anabranch', 'tributary'}:
        rel.members[1]['role'] = case
    if case == 'surface_relation':
        [w.tags.update(tunnel='no') for w in d.ways.values()]
    if case == 'no_relation':
        rel = None
    if case == 'short_circuit':
        way.node_ids = [1, 2, 3, 4]
        d.relations[900].members = [{'type': 'way', 'ref': 'invalid'}]
    return (d, way, rel)
