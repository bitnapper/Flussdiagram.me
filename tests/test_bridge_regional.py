"""Regional-build regressions for bridges without shared waterway nodes."""
import json
from flussdiagramme.osm import OsmDataset
from flussdiagramme.pbf import REGIONAL_FILTER_EXPRESSIONS
from flussdiagramme.resources import default_web_dir

def _dataset():
    dataset = OsmDataset()
    dataset.merge_json({"elements": [
        {"type": "node", "id": 1, "lon": 10.5420, "lat": 51.7028},
        {"type": "node", "id": 2, "lon": 10.5422, "lat": 51.7030},
        {"type": "node", "id": 3, "lon": 10.5420, "lat": 51.7030},
        {"type": "node", "id": 4, "lon": 10.5422, "lat": 51.7028},
        {"type": "node", "id": 5, "lon": 10.8, "lat": 51.9},
        {"type": "node", "id": 6, "lon": 10.9, "lat": 52.0},
        {"type": "way", "id": 10, "nodes": [1, 2], "tags": {
            "waterway": "stream", "wikidata": "QTEST", "name": "Breitenbeek",
        }},
        {"type": "way", "id": 181726041, "nodes": [3, 4], "tags": {
            "highway": "path", "bridge": "yes", "name": "Liebesallee",
        }},
        {"type": "way", "id": 99, "nodes": [5, 6], "tags": {
            "highway": "path", "bridge": "yes", "name": "Ferne Bruecke",
        }},
    ]})
    return dataset
