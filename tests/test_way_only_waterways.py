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
