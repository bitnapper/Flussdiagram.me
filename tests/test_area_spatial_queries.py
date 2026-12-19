"""A large sparse area index preserves exact matches, ordering and ownership."""
import pytest
from flussdiagramme.osm import OsmNode, OsmWay
from flussdiagramme.worker_session import RustWorkerSession
from test_areas_rust import data, worker

def sparse_dataset(count=2000):
    dataset = data('hole')
    for i in range(count):
        x, y = 10 + (i % 100) * .02, 10 + (i // 100) * .02
        first = 10000 + i * 4
        for offset, (lon, lat) in enumerate(((x, y), (x+.01, y), (x+.01, y+.01), (x, y+.01))):
            dataset.nodes[first+offset] = OsmNode(first+offset, lon, lat)
        dataset.ways[10000+i] = OsmWay(10000+i, [first, first+1, first+2, first+3, first],
            {'boundary': 'protected_area', 'name': 'Same name'})
    return dataset
