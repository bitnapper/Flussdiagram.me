"""Terminal area parity: different completeness/contact rules, ordered identities."""
from copy import deepcopy
from dataclasses import asdict
import json
import random
import subprocess
import sys
from types import SimpleNamespace
import pytest
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def ring(data, ident, left=-1.0, right=1.0, bottom=-1.0, top=1.0, tags=None):
    ids = [ident * 10 + i for i in range(4)]
    for n, (x, y) in zip(ids, [(left, bottom), (right, bottom), (right, top), (left, top)]):
        data.nodes[n] = OsmNode(n, x, y)
    data.ways[ident] = OsmWay(ident, ids + ids[:1], tags or {})
CASES = ['base', 'outside', 'boundary', 'near_boundary', 'beyond_tolerance', 'vertex', 'reversed', 'degenerate', 'self_crossing', 'open_way', 'short_way', 'missing_node', 'missing_node_contact', 'main_way', 'relation', 'hole', 'inner_boundary', 'inner_contact', 'split_outer', 'split_reversed', 'split_inner', 'open_outer', 'open_inner', 'missing_way', 'missing_inner', 'duplicate_member', 'missing_ref', 'nested_relation', 'unknown_role', 'unknown_role_contact', 'empty_role', 'null_role', 'wetland', 'wetland_subtype', 'water_only', 'empty_water', 'river', 'stream', 'canal', 'riverbank', 'linear', 'coastline', 'unnamed', 'empty_name', 'empty_wikidata', 'prefer_name', 'prefer_wikidata', 'prefer_relation', 'numeric_tie', 'same_id', 'large_id', 'distinct_coordinate_ids', 'extreme_finite']

def case_data(case):
    d = OsmDataset()
    d.nodes[1] = OsmNode(1, 0.0, 0.0)
    ring(d, 100, tags={'natural': 'water', 'water': 'pond', 'name': 'Quellsee 🦖🐈', 'wikidata': 'QLAKE'})
    main = set()
    relation_cases = {'relation', 'hole', 'inner_boundary', 'inner_contact', 'split_outer', 'split_reversed', 'split_inner', 'open_outer', 'open_inner', 'missing_way', 'missing_inner', 'duplicate_member', 'missing_ref', 'nested_relation', 'unknown_role', 'unknown_role_contact', 'empty_role', 'null_role', 'same_id'}
    if case in relation_cases:
        d.relations[200] = OsmRelation(200, dict(d.ways[100].tags, type='multipolygon'), [{'type': 'way', 'ref': 100, 'role': 'outer'}])
    if case in {'hole', 'inner_boundary', 'inner_contact', 'split_inner', 'open_inner', 'missing_inner'}:
        ring(d, 101, -0.25, 0.25, -0.5, 0.5)
        d.relations[200].members.append({'type': 'way', 'ref': 101, 'role': 'inner'})
    if case == 'outside':
        d.nodes[1].lon = 2.0
    if case == 'boundary':
        d.nodes[1].lon = -1.0
    if case == 'near_boundary':
        d.nodes[1].lon = -1.0 - 2e-13
    if case == 'beyond_tolerance':
        d.nodes[1].lon = -1.0 - 2e-12
    if case == 'vertex':
        d.nodes[1].lon = d.nodes[1].lat = -1.0
    if case == 'reversed':
        d.ways[100].node_ids.reverse()
    if case == 'degenerate':
        for n in d.ways[100].node_ids:
            d.nodes[n].lat = 0.0
    if case == 'self_crossing':
        d.ways[100].node_ids = [1000, 1002, 1001, 1003, 1000]
    if case == 'open_way':
        d.ways[100].node_ids.pop()
    if case == 'short_way':
        d.ways[100].node_ids = [1000, 1001, 1000]
    if case in {'missing_node', 'missing_node_contact'}:
        del d.nodes[1001]
    if case == 'missing_node_contact':
        d.ways[100].node_ids[0] = d.ways[100].node_ids[-1] = 1
    if case == 'main_way':
        main.add(100)
    if case == 'inner_boundary':
        d.nodes[1].lon = -0.25
    if case == 'inner_contact':
        d.ways[101].node_ids[0] = d.ways[101].node_ids[-1] = 1
    if case in {'split_outer', 'split_reversed', 'split_inner'}:
        ident = 101 if case == 'split_inner' else 100
        ids = d.ways[ident].node_ids
        d.ways[ident].node_ids = ids[:3]
        d.ways[102] = OsmWay(102, ids[2:][::-1] if case == 'split_reversed' else ids[2:], {})
        d.relations[200].members.append({'type': 'way', 'ref': 102, 'role': 'inner' if ident == 101 else 'outer'})
    if case in {'open_outer', 'open_inner'}:
        d.ways[101 if case == 'open_inner' else 100].node_ids.pop()
    if case == 'missing_way':
        d.relations[200].members.append({'type': 'way', 'ref': 999, 'role': 'outer'})
    if case == 'missing_inner':
        del d.nodes[1010]
    if case == 'duplicate_member':
        d.relations[200].members *= 2
    if case == 'missing_ref':
        d.relations[200].members.append({'type': 'way', 'role': 'inner'})
    if case == 'nested_relation':
        d.relations[200].members.append({'type': 'relation', 'ref': 999, 'role': 'outer'})
    if case in {'unknown_role', 'unknown_role_contact'}:
        d.relations[200].members[0]['role'] = 'other'
    if case == 'unknown_role_contact':
        d.ways[100].node_ids[0] = d.ways[100].node_ids[-1] = 1
    if case == 'empty_role':
        d.relations[200].members[0]['role'] = ''
    if case == 'null_role':
        d.relations[200].members[0]['role'] = None
    if case in {'wetland', 'wetland_subtype'}:
        d.ways[100].tags = {'natural': 'wetland', 'name': 'Moor'}
        if case == 'wetland_subtype':
            d.ways[100].tags['wetland'] = 'bog'
    if case == 'water_only':
        d.ways[100].tags = {'water': 'lake'}
    if case == 'empty_water':
        d.ways[100].tags = {'water': ''}
    if case in {'river', 'stream', 'canal'}:
        d.ways[100].tags['water'] = case
    if case == 'riverbank':
        d.ways[100].tags['waterway'] = 'riverbank'
    if case == 'linear':
        d.ways[100].tags['waterway'] = 'stream'
    if case == 'coastline':
        d.ways[100].tags['natural'] = 'coastline'
    if case == 'unnamed':
        d.ways[100].tags.pop('name')
    if case == 'empty_name':
        d.ways[100].tags['name'] = ''
    if case == 'empty_wikidata':
        d.ways[100].tags['wikidata'] = ''
    if case in {'prefer_name', 'prefer_wikidata', 'numeric_tie', 'prefer_relation'}:
        ring(d, 99, tags={'natural': 'water', 'water': 'lake', 'name': 'Zweiter See'})
        if case == 'prefer_name':
            d.ways[100].tags['name'] = ''
        if case == 'prefer_wikidata':
            d.ways[99].tags['wikidata'] = ''
        if case == 'prefer_relation':
            d.relations[200] = OsmRelation(200, {'type': 'multipolygon', 'natural': 'water'}, [{'type': 'way', 'ref': 100}])
    if case == 'same_id':
        r = d.relations.pop(200)
        r.osm_id = 100
        d.relations[100] = r
    if case == 'large_id':
        w = d.ways.pop(100)
        w.osm_id = 2 ** 60
        d.ways[w.osm_id] = w
    if case == 'distinct_coordinate_ids':
        d.nodes[1999] = deepcopy(d.nodes[1000])
        d.nodes[1999].osm_id = 1999
        d.ways[100].node_ids[-1] = 1999
    if case == 'extreme_finite':
        d.nodes[1].lon, d.nodes[1].lat = (1e+308, -1e+308)
        d.nodes[1000].lon = d.nodes[1000].lat = -1e+308
        d.nodes[1001].lon = d.nodes[1001].lat = 1e+308
        d.ways[100].node_ids = [1000, 1001, 1000, 1000]
    return (d, main)
