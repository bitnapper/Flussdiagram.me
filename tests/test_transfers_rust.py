"""Directed native transfer graph, contacts, metadata and model parity."""
from copy import deepcopy
from dataclasses import asdict
import json
import random
import subprocess
import sys
import pytest
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from native_test_api import build_graph
from test_passage_nodes_rust import fixtures
from test_transfers import _transfer_data
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def data(case='base'):
    d = OsmDataset()
    d.merge_json(_transfer_data())
    if case == 'reverse':
        d.ways[200].node_ids.reverse()
    if case == 'missing_opposite':
        del d.ways[300]
        del d.relations[901]
    if case == 'missing_inner':
        del d.nodes[10]
    if case == 'duplicate_nodes':
        d.ways[200].node_ids = [2, 2, 10, 20, 20]
    if case == 'string_refs':
        [m.update(ref=str(m['ref'])) for r in d.relations.values() for m in r.members]
    if case == 'float_refs':
        [m.update(ref=float(m['ref']) + 0.1) for r in d.relations.values() for m in r.members]
    if case == 'duplicate_members':
        d.relations[902].members *= 2
    if case == 'no_name':
        d.relations[902].tags.pop('name')
        d.ways[200].tags.pop('name')
    if case == 'same_name':
        d.relations[902].tags['name'] = 'Quellfluss'
    if case == 'empty_tags':
        d.relations[902].tags.update(name='', ref='', wikidata='', waterway='')
    if case == 'destination_fill':
        d.relations[901].tags.pop('name')
        d.ways[300].tags.pop('name')
    if case == 'destination_different':
        d.relations[902].tags['destination'] = 'Other'
    if case == 'external_way_only':
        del d.relations[901]
    if case == 'pressure_external':
        d.ways[300].tags['waterway'] = 'pressurised'
    if case == 'pressure_transfer':
        d.ways[200].tags['waterway'] = 'pressurised'
    if case == 'wrong_relation_type':
        d.relations[902].tags = {'type': 'route', 'name': 'Other'}
    if case == 'waterway_key_only':
        d.relations[902].tags.pop('type')
    if case == 'returning':
        d.ways[200].node_ids = [2, 10, 3]
    if case == 'through_contact':
        d.ways[200].node_ids = [20, 10, 2, 30]
    if case == 'cycle':
        d.ways[200].node_ids = [2, 10, 20, 10]
    if case == 'competing_external':
        d.ways[400] = OsmWay(400, [20, 30], {'waterway': 'stream', 'name': 'Named'})
    if case == 'external_target_rank':
        d.relations[800] = OsmRelation(800, {'waterway': 'river', 'name': 'Wrong', 'wikidata': 'QOTHER'}, [{'type': 'way', 'ref': 300}])
    if case == 'two_components':
        d.nodes[40] = OsmNode(40, 10.03, 50.01)
        d.nodes[41] = OsmNode(41, 10.04, 50.01)
        d.ways[210] = OsmWay(210, [2, 40, 41], {'waterway': 'canal'})
        d.ways[310] = OsmWay(310, [41, 30], {'waterway': 'river', 'name': 'Other', 'wikidata': 'QOTHER'})
        d.relations[902].members.append({'type': 'way', 'ref': 210})
    return d
