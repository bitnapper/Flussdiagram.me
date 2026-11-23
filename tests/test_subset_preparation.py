import random
import pytest
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation

def network(seed):
    rng = random.Random(seed)
    d = OsmDataset()
    for i in range(100):
        d.nodes[i] = OsmNode(i, 10 + i * 1e-05, 51)
    d.ways[1] = OsmWay(1, [0, 1], {'waterway': 'stream', 'wikidata': 'Q1'})
    for i in range(2, 100):
        d.ways[i] = OsmWay(i, rng.sample(range(100), 3), {'waterway': 'stream'})
    return d
