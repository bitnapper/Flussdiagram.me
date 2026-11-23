"""Inverse canal proof, graph edit ordering, identities and full model parity."""
from copy import deepcopy
import json
import subprocess
import pytest
from riverfahrplan import river_identity
import native_test_api as graph_module
from native_test_api import build_graph
from riverfahrplan.osm import OsmWay, OsmNode, OsmRelation
from test_terminal_connections import dataset
from test_passage_nodes_rust import fixtures
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def data(case):
    d = dataset(reverse=case != 'correct')
    if case == 'all_reverse':
        d.ways[11].node_ids.reverse()
    if case == 'way_only':
        del d.relations[100]
        [d.ways[w].tags.pop('wikidata') for w in (10, 11)]
    if case == 'relation_only':
        d.relations[100].tags.pop('wikidata')
        [d.ways[w].tags.pop('wikidata') for w in (10, 11)]
    if case == 'colocated':
        d.ways[40] = OsmWay(40, [2, 1], {'waterway': 'stream', 'name': 'Other'})
    if case == 'ambiguous_contact':
        d.ways[20].node_ids = [4, 1, 2, 6, 3, 5]
    if case == 'incomplete_parent':
        d.ways[20].node_ids = [1, 6, 3, 5]
    if case == 'uncertain_parent':
        d.ways[20].node_ids = [4, 1, 6, 3, 6, 1, 5]
    if case == 'wrong_way_identity':
        d.ways[10].tags['wikidata'] = 'Q99'
    if case == 'conflicting_relation':
        d.relations[101] = OsmRelation(101, {'type': 'waterway', 'waterway': 'canal', 'wikidata': 'Q99'}, [{'type': 'way', 'ref': 10}])
    if case == 'excluded_member':
        d.relations[100].members[0]['role'] = 'side_stream'
    if case == 'duplicate_member':
        d.relations[100].members *= 2
    if case == 'nested_coverage':
        del d.relations[100]
        [d.ways[w].tags.pop('wikidata') for w in (10, 11)]
        d.relations[101] = OsmRelation(101, {'type': 'waterway', 'waterway': 'stream'}, [{'type': 'way', 'ref': 10}])
        d.relations[102] = OsmRelation(102, {'type': 'waterway', 'waterway': 'stream'}, [{'type': 'relation', 'ref': 101}])
    if case == 'missing_node':
        del d.nodes[2]
    if case == 'orphan_segment':
        d.nodes[100] = OsmNode(100, 10.01, 51.03)
        d.nodes[101] = OsmNode(101, 10.010001, 51.03)
        d.ways[10].node_ids += [999, 100, 101]
    if case == 'mixed_way_only_minimum':
        del d.relations[100]
        [d.ways[w].tags.pop('wikidata') for w in (10, 11)]
        d.ways[5] = OsmWay(5, [2, 1], {'waterway': 'stream', 'name': 'Canal'})
    if case == 'unicode_way_only':
        del d.relations[100]
        [d.ways[w].tags.pop('wikidata') for w in (10, 11)]
        d.ways[10].tags['name'] = ' Straße '
        d.ways[11].tags['name'] = 'STRASSE'
    return d
CASES = ['correct', 'reverse', 'all_reverse', 'way_only', 'relation_only', 'colocated', 'ambiguous_contact', 'incomplete_parent', 'uncertain_parent', 'wrong_way_identity', 'conflicting_relation', 'excluded_member', 'duplicate_member', 'nested_coverage', 'missing_node', 'orphan_segment', 'mixed_way_only_minimum', 'unicode_way_only']

@pytest.mark.parametrize('payload', [{}, {'schema_version': 40, 'mode': 'unknown'}, {'schema_version': 39, 'mode': 'inspect', 'way_ids': [], 'main_nodes': [], 'node_order': [], 'edges': []}, {'schema_version': 40, 'mode': 'inspect', 'way_ids': [], 'main_nodes': [], 'node_order': [1, 1], 'edges': []}, {'schema_version': 40, 'mode': 'inspect', 'way_ids': [], 'main_nodes': [], 'node_order': [1, 2], 'edges': [{'a': 1, 'b': 2, 'way_ids': [1], 'length_m': -1.0}]}])
def test_strict_protocol(payload, worker):
    result = subprocess.run([str(worker), '--canal-orientation'], input=json.dumps(payload), text=True, capture_output=True)
    assert result.returncode != 0 and (not result.stdout)
