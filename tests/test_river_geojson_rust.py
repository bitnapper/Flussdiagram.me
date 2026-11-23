"""Exact mapped geometry, feature ordering, identities and serialized bytes."""
from types import SimpleNamespace as NS
import json
import random
import subprocess
import pytest
from native_test_api import build_graph
from native_test_api import build_river_model
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures
worker = fixtures.worker
reference = fixtures.reference

def prepared(case):
    d = OsmDataset()
    for ident, point in enumerate([(0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (2, 1)], 1):
        d.nodes[ident] = OsmNode(ident, *point)
    d.ways[10] = OsmWay(10, [3, 6, 4, 1], {})
    d.ways[11] = OsmWay(11, [1, 2, 5, 4, 1], {'natural': 'water'})
    d.ways[12] = OsmWay(12, [3, 6], {})
    d.relations[20] = OsmRelation(20, {'type': 'waterway', 'wikidata': 'Q1'}, [{'type': 'way', 'ref': 10}])

    def event(kind='node', ident=2, node=2):
        return NS(object_type=kind, osm_id=ident, node_id=node, kind='weir', label='Wehr 🦦')

    def branch(ident=10, relation=None):
        return NS(way_id=ident, way_ids=[ident], relation_id=relation, kind='side_stream', label='Seite', side_paths=[], side_tributaries=[], side_events=[])
    m = NS(wikidata_id='Q1', name='Fluss Straße 🦦', main_path=[3, 2, 1], source_node_id=1, mouth_node_id=3, main_length_km=2.5, events=[event()], branches=[branch()], passages=[], source_branches=[], mouth_receiver=None, source_waterbody=None)
    if case == 'polygon':
        m.events = [event('way', 11)]
    if case == 'mixed':
        d.relations[21] = OsmRelation(21, {}, [{'type': 'way', 'ref': 11}, {'type': 'way', 'ref': 12}])
        m.branches[0].relation_id = 21
    if case == 'multi':
        m.branches[0].way_ids = [12, 10, 12, 999]
    if case == 'nested':
        d.relations[21] = OsmRelation(21, {}, [{'type': 'way', 'ref': 12}, {'type': 'relation', 'ref': 20}])
        d.relations[20].members = [{'type': 'way', 'ref': 10}, {'type': 'relation', 'ref': 21}, {'type': 'way', 'ref': 10}, {'type': 'relation', 'ref': 999}]
        m.branches[0].relation_id = 20
    if case == 'missing_node':
        del d.nodes[6]
    if case == 'missing_way':
        del d.ways[10]
    if case == 'empty_way':
        d.ways[10].node_ids = []
    if case == 'one_node':
        d.ways[10].node_ids = [1]
    if case == 'line_area':
        d.ways[10].node_ids = [1, 2, 5, 4, 1]
        d.ways[10].tags['area'] = 'yes'
    if case == 'area_yes':
        d.ways[11].tags = {'area': 'yes'}
        m.events = [event('way', 11)]
    if case == 'empty_water':
        d.ways[11].tags = {'water': ''}
        m.events = [event('way', 11)]
    if case == 'null_water':
        d.ways[11].tags = {'water': None}
        m.events = [event('way', 11)]
    if case == 'event_fallback':
        m.events = [event(None, None, 2), event('', None, 1)]
    if case == 'event_missing':
        m.events = [event('way', 999, 2), event(None, None, None)]
    if case == 'duplicate_events':
        m.events *= 2
    if case == 'side':
        m.branches[0].side_paths = [{'way_ids': [12, 10, 12]}]
        child = branch(12)
        child.side_events = [event('way', 11)]
        child.side_tributaries = [branch(11)]
        m.branches[0].side_tributaries = [child]
        m.branches[0].side_events = [event('way', 11), event()]
    if case == 'objects':
        m.passages = [NS(object_type='way', osm_id=11, kind='lake', label='See')]
        m.mouth_receiver = NS(object_type='relation', osm_id=20, kind='river', name='Mündung')
        m.source_waterbody = NS(object_type='way', osm_id=11, kind='lake', name='Quelle')
        m.source_branches = [NS(way_id=12, way_ids=[12, 10], relation_id=None, waterway_type='stream', name='Quellfluss')]
    if case == 'source_relation':
        m.source_branches = [NS(way_id=12, way_ids=[], relation_id=20, waterway_type='stream', name='Quellfluss')]
    if case == 'fallback_relation':
        m.branches[0].relation_id = 999
    if case == 'numeric_ref':
        d.relations[20].members[0]['ref'] = '١_٠'
        m.branches[0].relation_id = 20
    if case == 'identity_R':
        m.wikidata_id = 'R20'
    if case == 'identity_W':
        m.wikidata_id = 'W10'
    if case == 'identity_other':
        m.wikidata_id = 'local'
    if case == 'main_structure':
        d.relations[20].tags['waterway'] = 'dam'
    if case == 'empty_type':
        d.relations[20].tags = {'wikidata': 'Q1', 'waterway': ''}
    if case == 'property_id':
        d.relations[20].osm_id = 21
    if case == 'duplicate_property':
        d.relations[21] = OsmRelation(20, dict(d.relations[20].tags), [])
    if case == 'signed_zero':
        d.nodes[1].lon = -0.0
        d.nodes[2].lat = -0.0
        m.main_length_km = -0.0
    return (d, m)
CASES = ['base', 'polygon', 'mixed', 'multi', 'nested', 'missing_node', 'missing_way', 'empty_way', 'one_node', 'line_area', 'area_yes', 'empty_water', 'null_water', 'event_fallback', 'event_missing', 'duplicate_events', 'side', 'objects', 'source_relation', 'fallback_relation', 'numeric_ref', 'identity_R', 'identity_W', 'identity_other', 'main_structure', 'empty_type', 'property_id', 'duplicate_property', 'signed_zero']

