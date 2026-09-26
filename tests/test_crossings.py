from riverfahrplan.crossings import find_crossings
from riverfahrplan.osm import OsmDataset


def test_grade_separated_crossing_without_shared_nodes():
    dataset = OsmDataset()
    dataset.merge_json({"elements": [
        {"type": "node", "id": 1, "lon": 10, "lat": 50},
        {"type": "node", "id": 2, "lon": 10, "lat": 50.01},
        {"type": "node", "id": 3, "lon": 9.99, "lat": 50.005},
        {"type": "node", "id": 4, "lon": 10.01, "lat": 50.005},
        {"type": "way", "id": 10, "nodes": [1, 2],
         "tags": {"waterway": "river"}},
        {"type": "way", "id": 20, "nodes": [3, 4],
         "tags": {"highway": "residential", "bridge": "yes", "name": "Testbrücke"}},
        {"type": "way", "id": 21, "nodes": [3, 4],
         "tags": {"waterway": "canal", "bridge": "aqueduct"}},
        {"type": "way", "id": 22, "nodes": [3, 4],
         "tags": {"highway": "residential"}},
        {"type": "way", "id": 23, "nodes": [3, 4],
         "tags": {"waterway": "stream", "bridge": "yes",
                  "tunnel": "culvert"}},
    ]})
    events = find_crossings(dataset, [1, 2], {1: 0, 2: 1112}, {10})
    assert [(event.osm_id, event.kind) for event in events] == [
        (20, "bridge"), (21, "aqueduct")
    ]
    assert all(0.4 < event.km < 0.7 for event in events)
    assert all(event.match_method == "geometric_intersection" for event in events)


def test_culvert_is_not_a_bridge_or_aqueduct_event():
    dataset = OsmDataset()
    dataset.merge_json({"elements": [
        {"type": "node", "id": 1, "lon": 10, "lat": 50},
        {"type": "node", "id": 2, "lon": 10, "lat": 50.01},
        {"type": "node", "id": 3, "lon": 9.99, "lat": 50.005},
        {"type": "node", "id": 4, "lon": 10.01, "lat": 50.005},
        {"type": "way", "id": 10, "nodes": [1, 2],
         "tags": {"waterway": "river"}},
        {"type": "way", "id": 20, "nodes": [3, 4],
         "tags": {"waterway": "stream", "bridge": "yes",
                  "tunnel": "culvert"}},
    ]})

    assert find_crossings(dataset, [1, 2], {1: 0, 2: 1112}, {10}) == []


def test_touching_way_with_shared_node_is_not_geometric_crossing():
    dataset = OsmDataset()
    dataset.merge_json({"elements": [
        {"type": "node", "id": 1, "lon": 10, "lat": 50},
        {"type": "node", "id": 2, "lon": 10, "lat": 50.01},
        {"type": "node", "id": 3, "lon": 9.99, "lat": 50.005},
        {"type": "way", "id": 10, "nodes": [1, 2], "tags": {"waterway": "river"}},
        {"type": "way", "id": 20, "nodes": [3, 2],
         "tags": {"highway": "path", "bridge": "yes"}},
    ]})
    assert find_crossings(dataset, [1, 2], {1: 0, 2: 1112}, {10}) == []
