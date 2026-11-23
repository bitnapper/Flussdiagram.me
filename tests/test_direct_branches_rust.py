"""Complete direct branch metadata, contact proof, missing evidence and ordering."""
from copy import deepcopy
from dataclasses import asdict
import json
import subprocess
import pytest
import native_test_api as hydrology
from native_test_api import build_graph
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def data(case='tributary'):
    d = OsmDataset()
    for i in range(1, 6):
        d.nodes[i] = OsmNode(i, 10.0, 50.0 + i * 0.001)
    for i, x, y in [(10, 9.99, 50.002), (11, 10.01, 50.002), (12, 9.995, 50.003), (13, 10.005, 50.003)]:
        d.nodes[i] = OsmNode(i, x, y)
    d.ways[100] = OsmWay(100, [5, 4, 3, 2, 1], {'waterway': 'river', 'wikidata': 'Q1', 'name': 'Main'})
    d.relations[900] = OsmRelation(900, {'type': 'waterway', 'waterway': 'river', 'wikidata': 'Q1', 'name': 'Main'}, [{'type': 'way', 'ref': 100}])
    route = {'tributary': [10, 2], 'distributary': [2, 10], 'mouth': [10, 1], 'source': [10, 5], 'interior_cross': [10, 2, 11], 'interior_same': [10, 2, 12], 'missing_incoming': [10, 2, 11], 'missing_outgoing': [10, 2, 11], 'side_complete': [4, 10, 11, 2], 'side_reverse': [2, 11, 10, 4], 'same_main_name': [4, 10, 11, 2], 'lost_segment': [4, 10, 11, 2], 'foreign_membership': [4, 10, 11, 2], 'mouth_incomplete': [3, 10, 1], 'repeated_adjacent': [10, 10, 2, 2], 'repeated_nonadjacent': [10, 2, 11, 2, 12], 'unknown_nodes': [4, 10, 999, 11, 2], 'empty': [], 'singleton': [2]}.get(case, [10, 2])
    d.ways[200] = OsmWay(200, route, {'waterway': 'stream', 'name': 'Side', 'ref': 'Ref'})
    if case == 'same_main_name':
        d.ways[200].tags['name'] = 'Main'
    if case == 'missing_incoming':
        del d.nodes[10]
    if case == 'missing_outgoing':
        del d.nodes[11]
    if case == 'pressure':
        d.ways[200].tags['waterway'] = 'pressurised'
    if case == 'no_flow':
        d.ways[200].tags['waterway'] = 'dam'
    if case == 'tunnel':
        d.ways[200].tags['tunnel'] = 'yes'
    if case == 'relation_name':
        d.ways[200].tags.pop('name')
        d.relations[901] = OsmRelation(901, {'type': 'waterway', 'waterway': 'stream', 'name': 'Named relation'}, [{'type': 'way', 'ref': 200}])
    return d
CASES = ['tributary', 'distributary', 'mouth', 'source', 'interior_cross', 'interior_same', 'missing_incoming', 'missing_outgoing', 'side_complete', 'side_reverse', 'same_main_name', 'lost_segment', 'foreign_membership', 'mouth_incomplete', 'repeated_adjacent', 'repeated_nonadjacent', 'unknown_nodes', 'empty', 'singleton', 'pressure', 'no_flow', 'tunnel', 'relation_name']
