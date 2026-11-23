"""Native area geometry, holes, boundaries, suppression and snapshot parity."""
import pytest
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures
worker = fixtures.worker

def data(case):
    d = OsmDataset()
    for ident, point in enumerate([(0, 0), (2, 0), (2, 2), (0, 2), (0.7, 0.7), (1.3, 0.7), (1.3, 1.3), (0.7, 1.3)], 1):
        d.nodes[ident] = OsmNode(ident, *point)
    tags = {'boundary': 'protected_area', 'name': 'Schutz 🦦', 'wikidata': 'Q20'}
    d.ways[10] = OsmWay(10, [1, 2, 3, 4, 1], dict(tags))
    d.ways[11] = OsmWay(11, [5, 6, 7, 8, 5])
    if case != 'way':
        d.relations[20] = OsmRelation(20, dict(tags), [{'type': 'way', 'ref': 10, 'role': 'outer'}])
        members = d.relations[20].members
        if case in {'hole', 'missing_inner'}:
            members.append({'type': 'way', 'ref': 11, 'role': 'inner'})
        if case == 'missing_inner':
            del d.ways[11]
        if case == 'missing_outer':
            del d.ways[10]
        if case == 'missing_node':
            del d.nodes[2]
        if case == 'nested':
            members.append({'type': 'relation', 'ref': 99})
        if case == 'node_member':
            members.append({'type': 'node', 'ref': 1})
        if case == 'unknown_role':
            members[0]['role'] = 'other'
        if case == 'empty_role':
            members[0]['role'] = ''
        if case == 'duplicate':
            members.append(dict(members[0]))
        if case == 'string_ref':
            members[0]['ref'] = '10'
        if case == 'fragments':
            d.ways[10].node_ids = [1, 2, 3]
            d.ways[12] = OsmWay(12, [3, 4, 1])
            members.append({'type': 'way', 'ref': 12})
    if case == 'open':
        d.ways[10].node_ids = [1, 2, 3]
    if case == 'bowtie':
        d.ways[10].node_ids = [1, 3, 2, 4, 1]
    if case == 'same_id':
        d.relations[10] = d.relations.pop(20)
        d.relations[10].osm_id = 10
    if case in {'admin', 'level2', 'level4', 'missing_level', 'empty_level'}:
        for obj in [d.ways[10], d.relations[20]]:
            obj.tags['boundary'] = 'administrative'
            if case != 'missing_level':
                obj.tags['admin_level'] = {'admin': '8', 'level2': '2', 'level4': '4', 'empty_level': ''}[case]
    if case == 'sort':
        for ident, name, level in [(30, 'Z', '8'), (31, 'A', '6'), (32, '', '6')]:
            d.ways[ident] = OsmWay(ident, [1, 2, 3, 4, 1], {'boundary': 'administrative', 'admin_level': level, 'name': name})
    if case == 'ignored_bad_ref':
        d.relations[20].tags['boundary'] = 'other'
        d.relations[20].members.append({'type': 'way', 'ref': 'invalid'})
    if case == 'nested_bad_ref':
        d.relations[20].members.append({'type': 'relation', 'ref': 'invalid'})
    if case == 'float_ref':
        d.relations[20].members[0]['ref'] = 10.9
    if case == 'whitespace_ref':
        d.relations[20].members[0]['ref'] = '  +10  '
    if case == 'unicode_ref':
        d.relations[20].members[0]['ref'] = '١٠'
    if case == 'underscore_ref':
        d.relations[20].members[0]['ref'] = '1_0'
    return d
CASES = ['way', 'relation', 'hole', 'missing_inner', 'missing_outer', 'missing_node', 'nested', 'node_member', 'unknown_role', 'empty_role', 'duplicate', 'string_ref', 'fragments', 'open', 'bowtie', 'same_id', 'admin', 'level2', 'level4', 'missing_level', 'empty_level', 'sort', 'ignored_bad_ref', 'nested_bad_ref', 'float_ref', 'whitespace_ref', 'unicode_ref', 'underscore_ref']
