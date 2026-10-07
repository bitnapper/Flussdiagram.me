"""Candidate indexing must preserve complete passages and their ordering."""
from dataclasses import asdict
import random

import pytest

from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
import riverfahrplan.passages as passages


class LinearMainPathCandidates:
    """The previous full-path candidate enumeration, before spatial filtering."""
    def __init__(self, dataset, path):
        self.path = path

    def nodes_in(self, bounds):
        return self.path

    def segments_in(self, bounds):
        return list(zip(self.path, self.path[1:]))


def dataset_case(seed):
    rng = random.Random(seed)
    dataset = OsmDataset()
    path = list(range(1, 152))
    for node_id in path:
        dataset.nodes[node_id] = OsmNode(node_id, node_id / 10, rng.uniform(-.2, .2))
    distances = {node_id: (node_id - 1) * 100 for node_id in path}
    next_node = 1000

    def boundary(way_id, west, east, south, north, tags=None):
        nonlocal next_node
        ids = list(range(next_node, next_node + 4))
        next_node += 4
        for ident, (lon, lat) in zip(ids, [(west,south),(east,south),(east,north),(west,north)]):
            dataset.nodes[ident] = OsmNode(ident, lon, lat)
        dataset.ways[way_id] = OsmWay(way_id, ids + ids[:1], tags or {})

    for ident in range(200, 230):
        west = rng.uniform(0, 20)
        boundary(ident, west, west+rng.uniform(.03, 1), -.3, .3,
                 {'natural':'water','water':'pond','name':'Teich'})
    # Multipolygon with an island; river enters/exits its hole.
    boundary(300, 4, 8, -.5, .5)
    boundary(301, 5, 6, -.4, .4)
    dataset.relations[400] = OsmRelation(400, members=[
        {'type':'way','ref':300,'role':'outer'},
        {'type':'way','ref':301,'role':'inner'}],
        tags={'type':'multipolygon','natural':'water','water':'reservoir'})
    # Polygon crossed strictly between vertices, no contained main nodes.
    boundary(500, .14, .16, -1, 1, {'natural':'water','water':'pond'})
    # Exact boundary nodes, tangency, an invalid polygon and a missing vertex.
    dataset.ways[501] = OsmWay(501, [1,2,3,1], {'natural':'water'})
    boundary(502, 15.1, 16, dataset.nodes[151].lat, 1, {'natural':'water'})
    dataset.ways[503] = OsmWay(503, [1000,1002,1001,1003,1000], {'natural':'water'})
    dataset.ways[504] = OsmWay(504, [999999,1000,1001,999999], {'natural':'water'})
    dataset.ways[505] = OsmWay(505, [1,2,3], {'waterway':'rapids'})
    return dataset, path, distances


@pytest.mark.parametrize('seed', [0, 17, 92])
def test_indexed_passages_equal_full_path_candidates(monkeypatch, seed):
    dataset, path, distances = dataset_case(seed)
    actual = passages.find_passages(dataset, path, distances, None)
    monkeypatch.setattr(passages, '_MainPathSpatialIndex', LinearMainPathCandidates)
    expected = passages.find_passages(dataset, path, distances, None)
    assert actual
    assert [asdict(p) for p in actual] == [asdict(p) for p in expected]
    assert any(p.osm_id == 400 for p in actual)
    assert any(p.osm_id == 500 and p.match_method == 'polygon_intersection' for p in actual)


def test_index_keeps_touching_zero_length_and_missing_node_candidates():
    dataset = OsmDataset()
    dataset.nodes[1] = OsmNode(1, 0, 0)
    dataset.nodes[2] = OsmNode(2, 0, 0)
    dataset.nodes[3] = OsmNode(3, 1, 0)
    index = passages._MainPathSpatialIndex(dataset, [1,2,999,3,1])
    assert index.nodes_in((0,0,0,0)) == [1,2,1]
    assert index.segments_in((0,0,0,0)) == [(1,2),(3,1)]
    empty = passages._MainPathSpatialIndex(dataset, [])
    assert empty.nodes_in((0,0,1,1)) == []
    assert empty.segments_in((0,0,1,1)) == []
