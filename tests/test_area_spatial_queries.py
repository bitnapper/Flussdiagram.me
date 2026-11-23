"""A large sparse area index preserves exact matches, ordering and ownership."""
import pytest
from riverfahrplan.osm import OsmNode, OsmWay
from riverfahrplan.worker_session import RustWorkerSession
from test_areas_rust import data, worker

def sparse_dataset(count=2000):
    dataset = data('hole')
    for i in range(count):
        x, y = (10 + i % 100 * 0.02, 10 + i // 100 * 0.02)
        first = 10000 + i * 4
        for offset, (lon, lat) in enumerate(((x, y), (x + 0.01, y), (x + 0.01, y + 0.01), (x, y + 0.01))):
            dataset.nodes[first + offset] = OsmNode(first + offset, lon, lat)
        dataset.ways[10000 + i] = OsmWay(10000 + i, [first, first + 1, first + 2, first + 3, first], {'boundary': 'protected_area', 'name': 'Same name'})
    return dataset
