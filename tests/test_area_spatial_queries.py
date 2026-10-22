"""A large sparse area index preserves exact matches, ordering and ownership."""
import pytest

from riverfahrplan.areas import AreaIndex
from riverfahrplan.osm import OsmNode, OsmWay
from riverfahrplan.worker_session import RustWorkerSession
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


@pytest.mark.parametrize('coordinates', [
    [(-1, .5), (3, .5)],  # interior through polygon
    [(-1, 0), (3, 0)],  # boundary-only: excluded
    [(.8, 1), (1.2, 1)],  # hole: excluded
    [(-1, -1), (0, 0)],  # point contact: excluded
    [(0, 0), (0, 0)],  # degenerate line
    [(9.99, 10.005), (12.01, 10.005)],  # many sorted matches
])
def test_sparse_index_matches_python(coordinates, worker):
    dataset = sparse_dataset()
    reference = AreaIndex(dataset)
    nodes = {i: OsmNode(i, *point) for i, point in enumerate(coordinates)}
    points = [(0, .5), (.5, .5), (1, 1), (.7, 1), (3, 3),
              (10.005, 10.005), (10, 10), (10.015, 10.005), (None, 1)]
    expected = {'traversed_areas': reference.intersect(list(nodes), nodes),
                'junction_areas': [reference.containing_point(*p) for p in points]}
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with AreaIndex(dataset, backend='rust', rust_command=session) as index:
            assert index.areas == reference.areas
            assert index.intersect_and_points(list(nodes), nodes, points) == expected
            assert index.intersect_and_points(list(nodes), nodes, points) == expected
        assert session.stats() == before
