import json
from flussdiagramme.osm import OsmDataset

def way_only_dataset():
    dataset = OsmDataset()
    dataset.merge_json({
        "elements": [
            {"type": "node", "id": 1, "lon": 10.0, "lat": 51.0},
            {"type": "node", "id": 2, "lon": 10.0, "lat": 51.001},
            {"type": "node", "id": 3, "lon": 10.0, "lat": 51.002},
            {
                "type": "way",
                "id": 335590941,
                "nodes": [3, 2, 1],
                "tags": {
                    "waterway": "stream",
                    "name": "Hornungstalbach",
                    "wikidata": "Q141505112",
                },
            },
        ],
    })
    return dataset


def test_partial_qid_selects_one_connected_waterway():
    from flussdiagramme.waterway_selection import determine_main_way_ids

    dataset = way_only_dataset()
    dataset.merge_json({"elements": [
        {"type": "way", "id": way, "nodes": nodes,
         "tags": {"waterway": "stream", "name": "Hornungstalbach"}}
        for way, nodes in [(11, [4, 3]), (12, [5, 4]), (13, [7, 6])]
    ]})
    assert determine_main_way_ids(dataset, "Q141505112") == {335590941, 11, 12}
    assert not determine_main_way_ids(dataset, "W11")
    assert determine_main_way_ids(dataset, "W13") == {13}
    dataset.ways[12].tags["wikidata"] = "Q2"
    assert determine_main_way_ids(dataset, "W11") == {11}
