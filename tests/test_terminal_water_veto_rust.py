"""Native standing-area veto inside the native terminal-parent proof."""
import json
import pytest
from riverfahrplan.osm import OsmNode, OsmWay, OsmRelation
from native_test_api import build_graph
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def data(case):
    d = full_dataset()
    for n, (x, y) in {1001: (9.998, 50.998), 1002: (10.002, 50.998), 1003: (10.002, 51.002), 1004: (9.998, 51.002)}.items():
        d.nodes[n] = OsmNode(n, x, y)
    d.ways[50] = OsmWay(50, [1001, 1002, 1003, 1004, 1001], {'natural': 'water', 'water': 'lake', 'name': 'Lake'})
    if case == 'none':
        del d.ways[50]
    if case == 'flowing_area':
        d.ways[50].tags['water'] = 'river'
    if case == 'missing_ring':
        del d.nodes[1001]
    if case == 'boundary':
        d.nodes[1001].lat = 51.0
        d.nodes[1002].lat = 51.0
    if case == 'incomplete_parent':
        d.ways[20].node_ids = [1, 6, 3, 5]
    if case == 'multiple_parents':
        d.ways[21] = OsmWay(21, [4, 1, 6, 3, 5], {'waterway': 'river', 'wikidata': 'Q3'})
        d.relations[201] = OsmRelation(201, {'type': 'waterway', 'waterway': 'river', 'wikidata': 'Q3'}, [{'type': 'way', 'ref': 21}])
    return d
