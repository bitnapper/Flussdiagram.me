"""Native standing-water selection, geodesy, directed ports and full exports."""
from copy import deepcopy
import json
from pathlib import Path
import pytest
from riverfahrplan import connected_waterbodies as water
from riverfahrplan.osm import OsmWay, OsmNode, OsmRelation
from riverfahrplan.resources import default_web_dir
from test_connected_waterbodies import fixture
from test_passage_nodes_rust import fixtures
worker = fixtures.worker

def data(case):
    d = fixture()
    if case == 'nearby':
        for n in [4, 5, 6, 7]:
            d.nodes[n].lat += 0.1
    if case == 'missing_node':
        del d.nodes[4]
    if case == 'nonfinite':
        d.nodes[4].lon = float('nan')
    if case == 'invalid':
        d.ways[20].node_ids = [4, 6, 5, 7, 4]
    if case == 'reservoir':
        d.ways[20].tags = {'landuse': 'reservoir', 'name:de': 'Stausee'}
    if case == 'flowing_area':
        d.ways[20].tags['water'] = 'river'
    if case == 'stream_area':
        d.ways[20].tags['water'] = 'stream'
    if case == 'riverbank':
        d.ways[20].tags['waterway'] = 'riverbank'
    if case == 'bad_qid':
        d.ways[20].tags['wikidata'] = 'Q0'
    if case == 'identity_collision':
        d.ways[20].tags['wikidata'] = 'Q1'
    if case == 'no_success':
        return (d, set())
    if case == 'no_qid':
        d.ways[20].tags.pop('wikidata')
    if case in {'relation', 'island', 'inside_island', 'nested', 'unknown_role', 'missing_member', 'split_relation'}:
        d.relations[30] = OsmRelation(30, {'type': 'multipolygon', 'natural': 'water', 'water': 'lake', 'name': 'See'}, [{'type': 'way', 'ref': 20, 'role': 'outer'}])
        if case == 'nested':
            d.relations[30].members.append({'type': 'relation', 'ref': 31})
        if case == 'unknown_role':
            d.relations[30].members[0]['role'] = 'unknown'
        if case == 'missing_member':
            d.relations[30].members.append({'type': 'way', 'ref': 999, 'role': 'outer'})
        if case in {'island', 'inside_island'}:
            for i, (x, y) in enumerate([(10.007, 50.9995), (10.013, 50.9995), (10.013, 51.0005), (10.007, 51.0005)], 40):
                d.nodes[i] = OsmNode(i, x, y)
            d.ways[40] = OsmWay(40, [40, 41, 42, 43, 40], {})
            d.relations[30].members.append({'type': 'way', 'ref': 40, 'role': 'inner'})
            if case == 'inside_island':
                d.ways[10].node_ids = [44, 45]
                d.nodes[44] = OsmNode(44, 10.008, 51)
                d.nodes[45] = OsmNode(45, 10.012, 51)
        if case == 'split_relation':
            d.ways[20].node_ids = [4, 5, 6]
            d.ways[21] = OsmWay(21, [6, 7, 4], {})
            d.relations[30].members.append({'type': 'way', 'ref': 21, 'role': 'outer'})
    if case in {'grouped', 'separate', 'overlap'}:
        for i, (x, y) in enumerate([(10.017, 50.999), (10.019, 50.999), (10.019, 51.001), (10.017, 51.001)], 40):
            d.nodes[i] = OsmNode(i, x, y)
        d.ways[40] = OsmWay(40, [40, 41, 42, 43, 40], dict(d.ways[20].tags))
        if case == 'overlap':
            for n in [40, 41, 42, 43]:
                d.nodes[n].lon -= 0.005
        if case == 'separate':
            d.ways[20].tags.pop('wikidata')
            d.ways[40].tags.pop('wikidata')
    if case in {'tangent', 'shared_tangent'}:
        d.nodes[1].lon, d.nodes[1].lat = (10.002, 51.003)
        d.nodes[2].lon, d.nodes[2].lat = (10.004, 51.001)
        d.nodes[3].lon, d.nodes[3].lat = (10.002, 51.002)
        if case == 'shared_tangent':
            d.ways[10].node_ids = [1, 7]
    return (d, {'Q1'})

def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}
CASES = ['base', 'nearby', 'missing_node', 'nonfinite', 'invalid', 'reservoir', 'flowing_area', 'stream_area', 'riverbank', 'bad_qid', 'identity_collision', 'no_success', 'no_qid', 'relation', 'island', 'inside_island', 'nested', 'unknown_role', 'missing_member', 'split_relation', 'grouped', 'separate', 'overlap', 'tangent', 'shared_tangent']
