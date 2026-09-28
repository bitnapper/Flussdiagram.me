from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay
from riverfahrplan.passages import find_passages


def test_two_same_named_ponds_crossed_between_main_nodes_stay_distinct():
    dataset = OsmDataset()
    for node_id, lon, lat in [(1, 0, 0), (2, 2, 0), (3, 4, 0)]:
        dataset.nodes[node_id] = OsmNode(node_id, lon, lat)
    for way_id, west in [(100, 0.5), (101, 2.5), (102, 10)]:
        ids = [way_id * 10 + n for n in range(4)]
        for node_id, (lon, lat) in zip(ids, [
            (west, -0.1), (west + 1, -0.1),
            (west + 1, 0.1), (west, 0.1),
        ]):
            dataset.nodes[node_id] = OsmNode(node_id, lon, lat)
        dataset.ways[way_id] = OsmWay(
            way_id, [*ids, ids[0]], {"natural": "water", "water": "pond", "name": "Teich"},
        )
    passages = find_passages(dataset, [1, 2, 3], {1: 0, 2: 200, 3: 400}, None)
    assert [passage.osm_id for passage in passages] == [100, 101]
    assert all(passage.match_method == "polygon_intersection" for passage in passages)
