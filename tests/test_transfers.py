import json
import xml.etree.ElementTree as ET
from native_test_api import build_graph
from native_test_api import build_river_model
from flussdiagramme.query_loader import QueryLoader
from flussdiagramme.resources import default_query_dir
from native_test_api import render_svg

def _transfer_data():
    return {
        "elements": [
            {"type": "node", "id": 1, "lon": 10.0, "lat": 50.000},
            {"type": "node", "id": 2, "lon": 10.0, "lat": 50.010},
            {"type": "node", "id": 3, "lon": 10.0, "lat": 50.020},
            {"type": "node", "id": 10, "lon": 10.010, "lat": 50.010},
            {"type": "node", "id": 20, "lon": 10.020, "lat": 50.010},
            {"type": "node", "id": 30, "lon": 10.020, "lat": 50.000},
            {
                "type": "way", "id": 100, "nodes": [3, 2, 1],
                "tags": {
                    "waterway": "river", "name": "Quellfluss",
                    "wikidata": "QSOURCE",
                },
            },
            {
                "type": "way", "id": 200, "nodes": [2, 10, 20],
                "tags": {"waterway": "canal", "name": "Überleitungsgraben"},
            },
            {
                "type": "way", "id": 300, "nodes": [20, 30],
                "tags": {
                    "waterway": "river", "name": "Zielbach",
                    "wikidata": "QTARGET",
                },
            },
            {
                "type": "relation", "id": 900,
                "tags": {
                    "type": "waterway", "waterway": "river",
                    "name": "Quellfluss", "wikidata": "QSOURCE",
                },
                "members": [
                    {"type": "way", "ref": 100, "role": "main_stream"}
                ],
            },
            {
                "type": "relation", "id": 901,
                "tags": {
                    "type": "waterway", "waterway": "river",
                    "name": "Zielbach", "wikidata": "QTARGET",
                },
                "members": [
                    {"type": "way", "ref": 300, "role": "main_stream"}
                ],
            },
            {
                "type": "relation", "id": 902,
                "tags": {
                    "type": "waterway", "waterway": "canal",
                    "name": "Überleitungsgraben", "destination": "Zielbach",
                },
                "members": [
                    {"type": "way", "ref": 200, "role": "main_stream"}
                ],
            },
        ]
    }
