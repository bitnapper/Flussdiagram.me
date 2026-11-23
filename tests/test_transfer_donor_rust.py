"""Transfer donor evidence, input-position identity and full model parity."""
from copy import deepcopy
from dataclasses import asdict
import json
import subprocess
import sys
import pytest
import native_test_api as hydrology
from riverfahrplan.model import MouthReceiver, RiverBranch
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)
CASES = ['base', 'empty', 'no_receiver', 'relation_receiver', 'unnamed_receiver', 'empty_receiver_name', 'same_node', 'wrong_kind', 'no_relation', 'unnamed_branch', 'empty_label', 'target_name', 'receiver_name', 'case_sensitive', 'whitespace_name', 'wrong_junction', 'wrong_rejoin', 'missing_receiver_way', 'empty_path', 'wrong_path_end', 'reverse_path', 'no_connections', 'reverse_roles', 'missing_outlet', 'missing_inlet', 'wrong_role_case', 'duplicate_roles', 'intermediate_role', 'string_node', 'float_node', 'boolean_node', 'null_node', 'large_ids', 'duplicate_object', 'duplicate_value', 'two_donors', 'invalid_before', 'invalid_after', 'oversized_node']

def case_data(case):
    source, mouth = (1, 2)
    receiver = MouthReceiver('way', 100, 'Oker', 'river')
    name = 'Eckergraben'
    b = RiverBranch(10, 'side_stream', 'Ecker', mouth, 0.0, rejoin_node_id=source, relation_id=900, way_ids=[10, 100], path_node_ids=[source, 5, mouth], connections=[{'node_id': source, 'role': 'outlet'}, {'node_id': mouth, 'role': 'inlet'}])
    branches = [b]
    if case == 'empty':
        branches = []
    if case == 'no_receiver':
        receiver = None
    if case == 'relation_receiver':
        receiver.object_type = 'relation'
    if case == 'unnamed_receiver':
        receiver.name = None
    if case == 'empty_receiver_name':
        receiver.name = ''
    if case == 'same_node':
        source = mouth
    if case == 'wrong_kind':
        b.kind = 'transfer'
    if case == 'no_relation':
        b.relation_id = None
    if case == 'unnamed_branch':
        b.label = None
    if case == 'empty_label':
        b.label = ''
    if case == 'target_name':
        b.label = name
    if case == 'receiver_name':
        b.label = receiver.name
    if case == 'case_sensitive':
        b.label = name.upper()
    if case == 'whitespace_name':
        b.label = ' ' + name
    if case == 'wrong_junction':
        b.junction_node_id = 7
    if case == 'wrong_rejoin':
        b.rejoin_node_id = 7
    if case == 'missing_receiver_way':
        b.way_ids = [10]
    if case == 'empty_path':
        b.path_node_ids = []
    if case == 'wrong_path_end':
        b.path_node_ids[-1] = 7
    if case == 'reverse_path':
        b.path_node_ids.reverse()
    if case == 'no_connections':
        b.connections = []
    if case == 'reverse_roles':
        b.connections[0]['role'] = 'inlet'
        b.connections[1]['role'] = 'outlet'
    if case == 'missing_outlet':
        b.connections.pop(0)
    if case == 'missing_inlet':
        b.connections.pop()
    if case == 'wrong_role_case':
        b.connections[0]['role'] = 'Outlet'
    if case == 'duplicate_roles':
        b.connections *= 2
    if case == 'intermediate_role':
        b.connections.append({'node_id': 5, 'role': 'outlet'})
    if case == 'string_node':
        b.connections[0]['node_id'] = '1'
    if case == 'float_node':
        b.connections[0]['node_id'] = 1.0
    if case == 'boolean_node':
        b.connections[0]['node_id'] = True
    if case == 'null_node':
        b.connections[0]['node_id'] = None
    if case == 'large_ids':
        source, mouth = (2 ** 60, 2 ** 60 + 1)
        b.junction_node_id = mouth
        b.rejoin_node_id = source
        b.path_node_ids = [source, 5, mouth]
        b.connections = [{'node_id': source, 'role': 'outlet'}, {'node_id': mouth, 'role': 'inlet'}]
    if case == 'oversized_node':
        source = -2 ** 63
        b.rejoin_node_id = source
        b.path_node_ids[0] = source
        b.connections[0]['node_id'] = source - 1
    if case == 'duplicate_object':
        branches = [b, b]
    if case == 'duplicate_value':
        branches = [b, deepcopy(b)]
    if case == 'two_donors':
        other = deepcopy(b)
        other.relation_id = 901
        other.label = 'Anderer Fluss'
        branches.append(other)
    if case in {'invalid_before', 'invalid_after'}:
        other = deepcopy(b)
        other.kind = 'tributary'
        branches = [other, b] if case == 'invalid_before' else [b, other]
    return (branches, source, mouth, receiver, name)

def full_dataset(case='base'):
    d = OsmDataset()
    for n, (x, y) in {1: (10.0, 51.01), 2: (10.0, 51.0), 10: (10.01, 51.005), 11: (10.0, 50.99)}.items():
        d.nodes[n] = OsmNode(n, x, y)
    d.ways[9] = OsmWay(9, [1, 2], {'waterway': 'canal', 'name': 'Überleitung', 'wikidata': 'QMAIN'})
    d.ways[100] = OsmWay(100, [1, 10, 2, 11], {'waterway': 'canal', 'name': 'Zielkanal', 'wikidata': 'QDONOR'})
    d.relations[900] = OsmRelation(900, {'type': 'waterway', 'waterway': 'canal', 'name': 'Speisekanal', 'wikidata': 'QDONOR'}, [{'type': 'way', 'ref': 100}])
    if case == 'reversed':
        d.ways[100].node_ids.reverse()
    if case == 'same_name':
        d.relations[900].tags['name'] = 'Überleitung'
    return d

