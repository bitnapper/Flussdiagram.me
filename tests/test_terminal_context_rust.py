"""Terminal assignment parity independently of the preceding parent proof."""
from copy import deepcopy
import json
import math
import random
import subprocess
import sys
import pytest
import native_test_api as hydrology
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def synthetic(case='base'):
    d = OsmDataset()
    for n, (x, y) in {1: (10.0, 51.0), 2: (10.0, 51.01), 3: (10.0, 51.02), 4: (10.01, 51.0), 5: (10.01, 51.02), 6: (9.99, 51.02)}.items():
        d.nodes[n] = OsmNode(n, x, y)
    d.ways[20] = OsmWay(20, [1, 4], {})
    d.ways[10] = OsmWay(10, [1, 4], {})
    d.relations[200] = OsmRelation(200, {'name': 'Parent', 'waterway': 'river', 'wikidata': 'Q2'}, [])
    path = [1, 2, 3]
    ctx = {'relation_id': 200, 'route': [3, 5, 4, 1]}
    ids = {20, 10, 99}
    if case == 'empty_tags':
        d.relations[200].tags = {'name': '', 'waterway': '', 'wikidata': ''}
    if case == 'missing_tags':
        d.relations[200].tags = {}
    if case == 'sorted_choice':
        d.ways[10].node_ids = [1, 6]
    if case == 'first_mouth_visit':
        d.ways[10].node_ids = [1, 1, 4]
    if case == 'last_contact':
        d.ways[10].node_ids = [4, 1]
    if case == 'no_way':
        ids = {99}
    if case == 'missing_outer':
        del d.nodes[5]
    if case == 'no_outer':
        ctx['route'] = [3, 2, 1]
    if case == 'no_source_contact':
        ctx['route'] = [5, 4, 1]
    if case == 'first_source_visit':
        ctx['route'] = [3, 2, 3, 5, 1]
    if case == 'previous_before_next':
        ctx['route'] = [6, 3, 5, 1]
    if case == 'repeated_path':
        path = [1, 2, 3, 2, 3]
    if case == 'missing_downstream':
        del d.nodes[4]
    if case == 'missing_upstream':
        del d.nodes[2]
        ctx['route'] = []
    if case == 'collinear':
        d.nodes[4].lon = 10.0
        d.nodes[5].lon = 10.0
    if case == 'extreme':
        d.nodes[4].lon = 1e+308
        d.nodes[5].lon = 1e+308
        d.nodes[3].lon = -1e+308
    if case == 'big_ids':
        d.relations[2 ** 60] = d.relations.pop(200)
        d.relations[2 ** 60].osm_id = 2 ** 60
        ctx['relation_id'] = 2 ** 60
    return (d, path, ctx, ids)
