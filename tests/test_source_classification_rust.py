"""Named-source grouping, Unicode, source origins and complete-model parity."""
from copy import deepcopy
from dataclasses import asdict
import json
import random
import subprocess
import sys
import pytest
from riverfahrplan.model import MouthReceiver, RiverBranch, SourceBranch
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures, module
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)
hydrology = module('source_model_fixtures', 'test_graph_hydrology.py')
FORMATION_CASES = ['base', 'empty', 'one', 'unnamed', 'empty_name', 'wrong_junction', 'rejoining', 'outflow', 'destination_transfer', 'origin_transfer', 'same_name', 'folded_name', 'target_name', 'target_wikidata', 'relation', 'missing_relation', 'same_relation', 'fragmented', 'first_metadata', 'way_wikidata_order', 'relation_wikidata', 'empty_relation_wikidata', 'empty_way_ids', 'duplicate_way_ids', 'no_metadata', 'null_target', 'whitespace', 'unicode_expansion', 'greek_sigma', 'combining', 'side_order', 'name_order', 'representative_order', 'large_ids', 'empty_metadata', 'nul_label']

def formation_case(case):
    d = OsmDataset()
    d.nodes[1] = OsmNode(1, 10.0, 51.0)
    branches = [RiverBranch(100, 'tributary', 'Kleine Oker', 1, 0.0, side='left', waterway_type='stream'), RiverBranch(200, 'tributary', 'Große Oker', 1, 0.0, side='right', waterway_type='river')]
    for b in branches:
        d.ways[b.way_id] = OsmWay(b.way_id, [], {'wikidata': 'Q' + str(b.way_id)})
    river, target = ('Oker', 'QOKER')
    if case == 'empty':
        branches = []
    if case == 'one':
        branches.pop()
    if case == 'unnamed':
        branches[0].label = None
    if case == 'empty_name':
        branches[0].label = ''
    if case == 'wrong_junction':
        branches[0].junction_node_id = 2
    if case == 'rejoining':
        branches[0].rejoin_node_id = 3
    if case == 'outflow':
        branches[0].kind = 'outflow'
    if case in {'destination_transfer', 'origin_transfer'}:
        branches[0].kind = 'transfer'
        branches[0].transfer_role = 'destination' if case == 'destination_transfer' else 'origin'
    if case == 'same_name':
        branches[1].label = branches[0].label
    if case == 'folded_name':
        branches[0].label = 'Straße'
        branches[1].label = 'STRASSE'
    if case == 'target_name':
        branches[0].label = 'OKER'
    if case == 'target_wikidata':
        d.ways[100].tags['wikidata'] = target
    if case in {'relation', 'missing_relation', 'same_relation', 'fragmented', 'first_metadata', 'relation_wikidata', 'empty_relation_wikidata', 'empty_metadata'}:
        branches[0].relation_id = 900
        d.relations[900] = OsmRelation(900, {'wikidata': 'QREL', 'waterway': 'canal', 'destination': 'Oker'}, [])
    if case == 'missing_relation':
        del d.relations[900]
    if case == 'same_relation':
        branches[1].relation_id = 900
    if case in {'fragmented', 'first_metadata'}:
        extra = deepcopy(branches[0])
        extra.way_id = 101
        extra.way_ids = [101, 102]
        branches.append(extra)
        d.ways[101] = OsmWay(101, [], {'wikidata': 'QLATER'})
        if case == 'first_metadata':
            extra.label = 'Anderer Name'
            extra.side = 'right'
            extra.waterway_type = 'ditch'
    if case == 'way_wikidata_order':
        branches[0].way_ids = [100, 99, 100, 98]
        d.ways[99] = OsmWay(99, [], {'wikidata': 'QFIRST'})
        d.ways[98] = OsmWay(98, [], {'wikidata': ''})
    if case == 'relation_wikidata':
        d.relations[900].tags['wikidata'] = target
    if case == 'empty_relation_wikidata':
        d.relations[900].tags['wikidata'] = ''
    if case == 'empty_way_ids':
        branches[0].way_ids = []
    if case == 'duplicate_way_ids':
        branches[0].way_ids = [100, 100, 99]
    if case == 'no_metadata':
        d.ways.clear()
    if case == 'null_target':
        d.ways.clear()
        target = None
    if case == 'whitespace':
        branches[0].label = 'Oker '
        branches[1].label = ' Oker'
    if case == 'unicode_expansion':
        branches[0].label = 'İß'
        branches[1].label = 'i̇ss'
    if case == 'greek_sigma':
        branches[0].label = 'ΟΣ'
        branches[1].label = 'ος'
    if case == 'combining':
        branches[0].label = 'Ä'
        branches[1].label = 'Ä'
    if case == 'side_order':
        branches[0].side = 'right'
        branches[1].side = None
    if case == 'name_order':
        branches[0].side = branches[1].side = 'unknown'
    if case == 'representative_order':
        branches[0].relation_id = 900
        branches[1].relation_id = 901
        extra = deepcopy(branches[0])
        extra.relation_id = 902
        extra.way_id = 50
        branches.append(extra)
        branches[0].side = branches[1].side = extra.side = None
    if case == 'large_ids':
        d.ways.clear()
        for i, b in enumerate(branches):
            b.way_id = 2 ** 60 + i
            d.ways[b.way_id] = OsmWay(b.way_id, [], {})
    if case == 'empty_metadata':
        d.relations[900].tags = {'waterway': '', 'destination': '', 'wikidata': ''}
        branches[0].waterway_type = ''
    if case == 'nul_label':
        branches[0].label = 'Quelle\x00🐈'
    return (d, branches, river, target)
DESCRIPTION_CASES = ['point', 'named', 'empty_name', 'spring', 'hot_spring', 'spring_type', 'empty_spring_type', 'named_spring', 'other_natural', 'wikidata', 'empty_wikidata', 'way_area', 'relation_area', 'wetland_area', 'empty_area_metadata', 'confluence', 'confluence_over_area', 'area_over_spring']

def description_case(case):
    d = OsmDataset()
    d.nodes[1] = OsmNode(1, 10.0, 51.0)
    tags = d.nodes[1].tags
    area = None
    branches = []
    if case in {'named', 'named_spring'}:
        tags['name'] = 'Katzenquelle'
    if case == 'empty_name':
        tags['name'] = ''
    if case in {'spring', 'spring_type', 'empty_spring_type', 'named_spring', 'area_over_spring'}:
        tags['natural'] = 'spring'
    if case == 'hot_spring':
        tags['natural'] = 'hot_spring'
    if case == 'spring_type':
        tags['spring:type'] = 'artesian'
    if case == 'empty_spring_type':
        tags['spring:type'] = ''
    if case == 'other_natural':
        tags['natural'] = 'wetland'
    if case in {'wikidata', 'empty_wikidata'}:
        tags['wikidata'] = 'QSPRING' if case == 'wikidata' else ''
    if case in {'way_area', 'relation_area', 'wetland_area', 'empty_area_metadata', 'confluence_over_area', 'area_over_spring'}:
        area = MouthReceiver('relation' if case == 'relation_area' else 'way', 200, 'Quellsee', 'lake', wikidata_id='QAREA')
        if case == 'wetland_area':
            area.kind = 'bog'
        if case == 'empty_area_metadata':
            area.name = ''
            area.kind = None
            area.wikidata_id = ''
    if case in {'confluence', 'confluence_over_area'}:
        branches = [SourceBranch('Quellbach', 100)]
    return (d, area, branches)
