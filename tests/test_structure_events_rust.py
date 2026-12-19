"""Exact Way/relation projection, boundary ties and full-model migration proof."""
import copy
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import pytest
from flussdiagramme import structure_relations
from flussdiagramme.model import RiverEvent, RiverPassage
from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
spec = importlib.util.spec_from_file_location('structure_fixtures', Path(__file__).with_name('test_graph_rust.py'))
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
worker = fixtures.worker
osmium = fixtures.osmium
reference = fixtures.reference

def synthetic():
    data = OsmDataset()
    for id, lon, lat in [(1, 10.0, 50.0), (2, 10.0, 50.01), (3, 10.0, 50.02), (4, 10.0, 50.03), (10, 9.99, 50.005), (11, 10.01, 50.005), (12, 9.99, 50.025), (13, 10.01, 50.025), (14, 9.99, 50.015), (15, 10.01, 50.015)]:
        data.nodes[id] = OsmNode(id, lon, lat, {})
    data.ways[100] = OsmWay(100, [4, 3, 2, 1], {'waterway': 'river', 'wikidata': 'QTEST', 'name': 'Testfluss'})
    data.ways[500] = OsmWay(500, [10, 11], {'waterway': 'dam', 'name': 'Abschlussdamm 🦦'})
    data.ways[502] = OsmWay(502, [3, 2, 3], {'barrier': 'weir', 'name': 'Wehr'})
    data.ways[501] = OsmWay(501, [14, 15], {'waterway': 'dam'})
    data.ways[600] = OsmWay(600, [10, 12, 13, 11, 10], {'natural': 'water', 'water': 'reservoir', 'name': 'See'})
    data.relations[800] = OsmRelation(800, {'waterway': 'security_lock', 'name': 'Bauwerk'}, [{'type': 'way', 'ref': 501}])
    water = RiverPassage('way', 600, 'reservoir', 'See', 2, 3, 1.0, 2.0, matched_node_ids=[2, 3])
    return (data, [1, 2, 3, 4], {1: 0.0, 2: 1000.0, 3: 2000.0, 4: 3000.0}, {}, [water])
