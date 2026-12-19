import json
from pathlib import Path
from xml.etree import ElementTree
from flussdiagramme.feature_specs import (
    NETWORK_NODE_SCOPE,
    POINT_FEATURES,
    classify_point_feature,
    overpass_point_feature_selectors,
    regional_pbf_feature_filters,
)
from native_test_api import build_graph
from native_test_api import build_river_model
from flussdiagramme.osm import OsmNode
from flussdiagramme.pbf import REGIONAL_FILTER_EXPRESSIONS, load_pbf_dataset
FIXTURE = Path(__file__).parent / "fixtures" / "simple_river.json"
EXPECTED_FEATURES = {
    50: "weir",
    51: "dam",
    52: "waterfall",
    53: "rapids",
    54: "lock_gate",
    55: "sluice_gate",
    56: "floodgate",
    57: "fish_pass",
    58: "weir",
    59: "dam",
    60: "spring",
    61: "ford",
    62: "air_shaft",
    63: "mine_shaft",
    64: "named_point",
}

def _dataset_xml(dataset):
    root = ElementTree.Element("osm", {"version": "0.6"})
    for node in dataset.nodes.values():
        element = ElementTree.SubElement(root, "node", {
            "id": str(node.osm_id),
            "lon": str(node.lon),
            "lat": str(node.lat),
        })
        for key, value in node.tags.items():
            ElementTree.SubElement(element, "tag", {"k": key, "v": value})
    for way in dataset.ways.values():
        element = ElementTree.SubElement(root, "way", {"id": str(way.osm_id)})
        for node_id in way.node_ids:
            ElementTree.SubElement(element, "nd", {"ref": str(node_id)})
        for key, value in way.tags.items():
            ElementTree.SubElement(element, "tag", {"k": key, "v": value})
    for relation in dataset.relations.values():
        element = ElementTree.SubElement(
            root, "relation", {"id": str(relation.osm_id)}
        )
        for member in relation.members:
            ElementTree.SubElement(element, "member", {
                "type": member["type"],
                "ref": str(member["ref"]),
                "role": member.get("role", ""),
            })
        for key, value in relation.tags.items():
            ElementTree.SubElement(element, "tag", {"k": key, "v": value})
    return ElementTree.tostring(root, encoding="unicode")

def _semantics(dataset):
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    return sorted(
        (event.osm_id, event.kind, round(event.km, 6))
        for event in model.events
        if event.osm_id in EXPECTED_FEATURES
    )

class _OverpassFixtureClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def query(self, _query):
        self.calls += 1
        return self.payload if self.calls == 1 else {"elements": []}
