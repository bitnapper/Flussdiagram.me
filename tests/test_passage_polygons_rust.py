"""Native GEOS assembly/overlay parity, runtime ownership and complete models."""
from copy import deepcopy
from dataclasses import asdict
import json
import math
from pathlib import Path
import subprocess
import sys
import pytest
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures, indexed, module
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)
node_fixtures = module('polygon_node_fixtures', 'test_passage_nodes_rust.py')

def case_data(case):
    data = OsmDataset()
    path = [1, 2, 3]
    for ident, lon in [(1, -2.0), (2, 0.0), (3, 2.0)]:
        data.nodes[ident] = OsmNode(ident, lon, 0.0)
    distances = {1: 0.0, 2: 2000.0, 3: 4000.0}

    def ring(ident, left, right, bottom, top):
        ids = [ident * 10 + i for i in range(4)]
        for n, (lon, lat) in zip(ids, [(left, bottom), (right, bottom), (right, top), (left, top)]):
            data.nodes[n] = OsmNode(n, lon, lat)
        data.ways[ident] = OsmWay(ident, ids + ids[:1], {})
        return ident
    ring(100, -1.0, 1.0, -1.0, 1.0)
    data.ways[100].tags = {'natural': 'water', 'water': 'pond', 'name': 'Teich 🦖🐈'}
    object_type, obj = ('way', data.ways[100])
    relation_cases = {'relation', 'hole', 'inner_boundary', 'split_outer', 'split_inner', 'multi_outer', 'overlap_outer', 'duplicate_outer', 'duplicate_inner', 'missing_member', 'nested_member', 'unknown_role', 'empty_role', 'inner_only', 'incomplete_inner', 'empty_inner', 'invalid_relation'}
    if case in relation_cases:
        data.relations[200] = OsmRelation(200, dict(obj.tags), [{'type': 'way', 'ref': 100, 'role': 'outer'}])
        object_type, obj = ('relation', data.relations[200])
    if case in {'hole', 'inner_boundary', 'split_inner', 'duplicate_inner', 'incomplete_inner', 'empty_inner'}:
        ring(101, -0.25, 0.25, -0.5, 0.5)
        obj.members.append({'type': 'way', 'ref': 101, 'role': 'inner'})
    if case == 'between_vertices':
        path = [1, 3]
    if case == 'boundary':
        for n in path:
            data.nodes[n].lat = 1.0
    if case == 'touch':
        path = [1, 3]
        data.nodes[3].lon = 0.0
        data.nodes[3].lat = 2.0
    if case == 'inner_boundary':
        data.nodes[2].lon = -0.25
    if case in {'split_outer', 'split_inner'}:
        ident = 100 if case == 'split_outer' else 101
        ids = data.ways[ident].node_ids
        data.ways[ident].node_ids = ids[:3]
        data.ways[102] = OsmWay(102, ids[2:], {})
        obj.members.append({'type': 'way', 'ref': 102, 'role': 'outer' if ident == 100 else 'inner'})
    if case in {'multi_outer', 'overlap_outer'}:
        ring(101, 3.0 if case == 'multi_outer' else 0.5, 4.0, -1.0, 1.0)
        obj.members.append({'type': 'way', 'ref': 101, 'role': 'outer'})
        data.nodes[3].lon = 6.0
    if case == 'duplicate_outer':
        obj.members *= 2
    if case == 'duplicate_inner':
        obj.members.append(dict(obj.members[-1]))
    if case == 'missing_member':
        obj.members.append({'type': 'way', 'ref': 999, 'role': 'inner'})
    if case == 'nested_member':
        obj.members.append({'type': 'relation', 'ref': 999, 'role': 'outer'})
    if case == 'unknown_role':
        obj.members[0]['role'] = 'other'
    if case == 'empty_role':
        obj.members[0]['role'] = ''
    if case == 'inner_only':
        obj.members[0]['role'] = 'inner'
    if case == 'incomplete_inner':
        del data.nodes[data.ways[101].node_ids[0]]
    if case == 'empty_inner':
        data.ways[101].node_ids = data.ways[101].node_ids[:2]
    if case in {'invalid_way', 'invalid_relation'}:
        ids = data.ways[100].node_ids
        data.ways[100].node_ids = [ids[0], ids[2], ids[1], ids[3], ids[0]]
    if case == 'degenerate':
        for n in data.ways[100].node_ids:
            data.nodes[n].lat = 0.0
    if case == 'missing_node':
        del data.nodes[data.ways[100].node_ids[0]]
    if case == 'rapids_area':
        obj.tags['waterway'] = 'rapids'
    if case == 'unnamed':
        obj.tags.pop('name')
    if case == 'empty_label':
        obj.tags['name'] = ''
    if case == 'zero_span':
        distances = {n: 0.0 for n in path}
    if case == 'repeated_path':
        path = [1, 2, 1, 3, 2]
    if case == 'reversed_path':
        path.reverse()
    if case == 'negative_km':
        distances = {n: d - 5000 for n, d in distances.items()}
    if case == 'zero_segment':
        data.nodes[1].lon = data.nodes[2].lon
        path = [1, 2]
    if case == 'large_ids':
        data.ways[2 ** 60] = data.ways.pop(100)
        obj.osm_id = 2 ** 60
    if case == 'nearly_boundary':
        data.nodes[2].lon = math.nextafter(1.0, math.inf)
    if case == 'multi_crossing':
        path = [1, 3, 2, 1]
    return (data, path, distances, object_type, obj)
CASES = ['square', 'between_vertices', 'boundary', 'touch', 'relation', 'hole', 'inner_boundary', 'split_outer', 'split_inner', 'multi_outer', 'overlap_outer', 'duplicate_outer', 'duplicate_inner', 'missing_member', 'nested_member', 'unknown_role', 'empty_role', 'inner_only', 'incomplete_inner', 'empty_inner', 'invalid_way', 'invalid_relation', 'degenerate', 'missing_node', 'rapids_area', 'unnamed', 'empty_label', 'zero_span', 'repeated_path', 'reversed_path', 'negative_km', 'zero_segment', 'large_ids', 'nearly_boundary', 'multi_crossing']
