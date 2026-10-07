"""Fingerprint optimization must preserve existing cache signatures exactly."""
import random
from types import SimpleNamespace

from riverfahrplan.build_cache import DatasetFingerprints, SCHEMA_VERSION, digest
from riverfahrplan.osm import OsmNode, OsmWay, OsmRelation


def reference_signature(dataset, links, options):
    groups = []
    for kind, objects in [('node', dataset.nodes), ('way', dataset.ways), ('relation', dataset.relations)]:
        values = []
        for ident, obj in sorted(objects.items()):
            data = {'tags': obj.tags}
            if kind == 'node':
                data.update(lon=obj.lon, lat=obj.lat)
            elif kind == 'way':
                data['nodes'] = obj.node_ids
            else:
                data['members'] = obj.members
            values.append((ident, digest(data)))
        groups.append((kind, values))
    return digest({'schema': SCHEMA_VERSION, 'objects': groups, 'links': links, 'options': options})


def test_signatures_match_reference_for_shared_objects_order_and_unicode():
    rng = random.Random(41)
    nodes = {i: OsmNode(i, rng.random(), rng.random(), {'name': 'Söse "Quelle"'}) for i in range(100)}
    ways = {i: OsmWay(i, [i, i+1], {'waterway': 'stream'}) for i in range(99)}
    relations = {1: OsmRelation(1, {'name': 'Größe'}, [{'type': 'way', 'ref': 7, 'role': 'main_stream'}])}
    cache = DatasetFingerprints()
    for count in [0, 100, 12, 50, 100]:
        ids = list(range(count))
        rng.shuffle(ids)
        dataset = SimpleNamespace(nodes={i:nodes[i] for i in ids},
                                  ways={i:ways[i] for i in ids if i in ways},
                                  relations=relations if count else {})
        links = {7: {'wikidata': 'Q1', 'name': 'Ä\nB'}}
        options = {'spacing': 'equal', 'nested': {'flag': True, 'value': None}}
        assert cache.signature(dataset, links, options) == reference_signature(dataset, links, options)


def test_member_and_way_order_and_content_changes_still_change_signature():
    def signature(node_ids, members, tags):
        dataset = SimpleNamespace(nodes={}, ways={1: OsmWay(1, node_ids, tags)},
                                  relations={2: OsmRelation(2, {}, members)})
        return DatasetFingerprints().signature(dataset, {}, {})
    members = [{'type': 'way', 'ref': 1}, {'type': 'node', 'ref': 3}]
    initial = signature([1,2], members, {})
    assert initial != signature([2,1], members, {})
    assert initial != signature([1,2], list(reversed(members)), {})
    assert initial != signature([1,2], members, {'name': 'neu'})
