"""Directed ports, relation ranking, bank tolerance and complete model parity."""
from copy import deepcopy
from dataclasses import asdict
import json
import math
import random
import subprocess
import sys
from types import SimpleNamespace
import pytest
import native_test_api as hydrology
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures, module
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)
continuations = module('endpoint_continuation_fixtures', 'test_source_continuation.py')
CASES = ['base', 'none', 'main_excluded', 'mouth_start', 'mouth_end', 'source_start', 'source_interior', 'source_repeated', 'one_node', 'pressure', 'pressure_competitor', 'other_external', 'source_competitor', 'repeated_mouth', 'right_bank', 'collinear', 'missing_downstream', 'missing_upstream', 'single_path', 'relation', 'relation_match', 'relation_qid', 'relation_name', 'relation_numeric', 'index_empty', 'index_duplicate', 'empty_metadata', 'way_name_priority', 'way_kind_priority', 'way_id_map', 'empty_id_map', 'no_wikidata', 'coastline', 'water_area', 'unknown_linear', 'fallback_relation', 'fallback_order', 'string_member', 'null_member', 'same_id', 'large_id', 'unnamed', 'empty_relation_type', 'non_way_member', 'extreme_bank']

def case_data(case):
    d = OsmDataset()
    for n, (x, y) in {1: (0.0, 0.0), 2: (0.0, -1.0), 10: (-1.0, -1.0), 11: (1.0, -1.0), 12: (0.0, 1.0), 13: (2.0, -1.0)}.items():
        d.nodes[n] = OsmNode(n, x, y)
    d.ways[9] = OsmWay(9, [1, 2], {'waterway': 'river', 'wikidata': 'QTEST'})
    d.ways[100] = OsmWay(100, [10, 2, 11], {'waterway': 'river', 'name': 'Unterlauf', 'wikidata': 'QDOWN'})
    d.ways[200] = OsmWay(200, [12, 1], {'waterway': 'stream', 'name': 'Oberlauf', 'wikidata': 'QUP'})
    path = [2, 1]
    main = {9}
    index = None
    mapping = None
    if case == 'none':
        d.ways = {9: d.ways[9]}
    if case == 'main_excluded':
        main |= {100, 200}
    if case == 'mouth_start':
        d.ways[100].node_ids = [2, 11]
    if case == 'mouth_end':
        d.ways[100].node_ids = [10, 2]
    if case == 'source_start':
        d.ways[200].node_ids = [1, 12]
    if case == 'source_interior':
        d.ways[200].node_ids = [12, 1, 13]
    if case == 'source_repeated':
        d.ways[200].node_ids = [1, 12, 1]
    if case == 'one_node':
        d.ways[100].node_ids = [2]
        d.ways[200].node_ids = [1]
    if case == 'pressure':
        d.ways[100].tags['waterway'] = 'pressurised'
        d.ways[200].tags['waterway'] = 'pressurised'
    if case in {'pressure_competitor', 'other_external'}:
        d.ways[100].node_ids = [2, 11]
        d.ways[101] = OsmWay(101, [13, 2], {'waterway': 'pressurised' if case == 'pressure_competitor' else 'stream'})
    if case == 'source_competitor':
        d.ways[201] = OsmWay(201, [13, 1], {'waterway': 'ditch'})
    if case == 'repeated_mouth':
        d.ways[100].node_ids = [10, 2, 11, 2, 13]
    if case == 'right_bank':
        d.ways[100].node_ids.reverse()
    if case == 'collinear':
        d.nodes[1].lon = 1.0
        d.nodes[1].lat = -1.0
    if case == 'missing_downstream':
        del d.nodes[11]
    if case == 'missing_upstream':
        del d.nodes[1]
    if case == 'single_path':
        path = [2]
    rel_cases = {'relation', 'relation_match', 'relation_qid', 'relation_name', 'relation_numeric', 'index_empty', 'index_duplicate', 'empty_metadata', 'way_name_priority', 'way_kind_priority', 'empty_relation_type', 'same_id'}
    if case in rel_cases:
        d.relations[900] = OsmRelation(900, {'type': 'waterway', 'waterway': 'river', 'name': 'Relationsname', 'wikidata': 'QREL'}, [{'type': 'way', 'ref': 100}, {'type': 'way', 'ref': 200}])
    if case in {'relation_match', 'relation_qid', 'relation_name', 'relation_numeric', 'index_duplicate'}:
        d.relations[800] = deepcopy(d.relations[900])
        d.relations[800].osm_id = 800
        if case == 'relation_match':
            d.relations[900].tags['wikidata'] = 'QDOWN'
        if case == 'relation_qid':
            d.relations[800].tags.pop('wikidata')
        if case == 'relation_name':
            d.relations[800].tags.pop('name')
        if case == 'index_duplicate':
            index = {100: [d.relations[900], d.relations[900], d.relations[800]], 200: [d.relations[900]]}
    if case == 'index_empty':
        index = {}
    if case == 'empty_metadata':
        for w in [d.ways[100], d.ways[200]]:
            w.tags.update(name='', wikidata='')
        d.relations[900].tags.update(name='', wikidata='')
    if case == 'way_kind_priority':
        d.relations[900].tags['waterway'] = 'canal'
    if case == 'way_id_map':
        d.ways[200].tags.pop('wikidata')
        mapping = {200: 'WUP'}
    if case == 'empty_id_map':
        d.ways[200].tags.pop('wikidata')
        mapping = {200: ''}
    if case == 'no_wikidata':
        d.ways[100].tags.pop('wikidata')
        d.ways[200].tags.pop('wikidata')
    if case in {'coastline', 'water_area', 'unknown_linear'}:
        d.ways[100].tags = {'natural': 'coastline'} if case == 'coastline' else {'natural': 'water', 'water': 'river'} if case == 'water_area' else {'waterway': 'rapids'}
    if case in {'fallback_relation', 'fallback_order', 'string_member', 'null_member', 'non_way_member'}:
        d.ways[100].tags = {}
        d.relations[900] = OsmRelation(900, {'natural': 'water', 'name': 'Mitgliedssee'}, [{'type': 'way', 'ref': 100}])
        if case == 'fallback_order':
            d.relations[800] = OsmRelation(800, {'natural': 'water', 'name': 'Späterer See'}, [{'type': 'way', 'ref': 100}])
        if case == 'string_member':
            d.relations[900].members[0]['ref'] = '100'
        if case == 'null_member':
            d.relations[900].members[0]['ref'] = None
        if case == 'non_way_member':
            d.relations[900].members[0]['type'] = 'relation'
    if case == 'same_id':
        r = d.relations.pop(900)
        r.osm_id = 100
        d.relations[100] = r
    if case == 'large_id':
        w = d.ways.pop(100)
        w.osm_id = 2 ** 60
        d.ways[w.osm_id] = w
    if case == 'unnamed':
        d.ways[100].tags.pop('name')
        d.ways[200].tags.pop('name')
    if case == 'empty_relation_type':
        d.relations[900].tags = {'waterway': '', 'name': 'Leere Relationsart'}
    if case == 'extreme_bank':
        d.nodes[2].lon = d.nodes[2].lat = -1e+308
        d.nodes[11].lon = d.nodes[11].lat = 1e+308
        d.nodes[1].lon = 1e+308
        d.nodes[1].lat = -1e+308
    return (d, SimpleNamespace(main_way_ids=main), path, index, mapping)

