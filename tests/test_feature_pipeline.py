import json
from pathlib import Path
from xml.etree import ElementTree

from riverfahrplan.feature_specs import (
    NETWORK_NODE_SCOPE,
    POINT_FEATURES,
    classify_point_feature,
    overpass_point_feature_selectors,
    regional_pbf_feature_filters,
)
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmNode
from riverfahrplan.pbf import REGIONAL_FILTER_EXPRESSIONS, load_pbf_dataset
from riverfahrplan.pipeline import load_dataset_file, load_osm_data
from riverfahrplan.regional import RegionalDatasetIndex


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


def _feature_dataset():
    dataset = load_dataset_file(FIXTURE)
    feature_tags = (
        {"waterway": "weir"},
        {"waterway": "dam"},
        {"waterway": "waterfall"},
        {"waterway": "rapids"},
        {"waterway": "lock_gate"},
        {"waterway": "sluice_gate"},
        {"waterway": "floodgate"},
        {"waterway": "fish_pass"},
        {"barrier": "weir"},
        {"barrier": "dam"},
        {"natural": "spring"},
        {"ford": "yes"},
        {"man_made": "mineshaft", "mineshaft_type": "air", "disused": "yes"},
        {"man_made": "mineshaft", "mineshaft_type": "access"},
        {"name": "Messpunkt"},
    )
    node_ids = []
    for offset, tags in enumerate(feature_tags):
        node_id = 50 + offset
        dataset.nodes[node_id] = OsmNode(
            node_id,
            10.0,
            50.0194 - offset * 0.0006,
            tags,
        )
        node_ids.append(node_id)
    dataset.ways[100].node_ids = [3, *node_ids, 2, 1]
    return dataset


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


def test_feature_specs_drive_classification_overpass_and_pbf_filters():
    selectors = overpass_point_feature_selectors()
    filters = regional_pbf_feature_filters()

    for spec in POINT_FEATURES:
        selector = f"node.main_nodes{spec.overpass_filter()}"
        assert selector in selectors
        relation_selector = f"node(r.river_relations){spec.overpass_filter()}"
        assert (relation_selector in selectors) == (
            spec.scope == NETWORK_NODE_SCOPE
        )
        if spec.osmium_filter is not None:
            assert spec.osmium_filter in filters

    for node_id, expected_kind in EXPECTED_FEATURES.items():
        tags = _feature_dataset().nodes[node_id].tags
        assert classify_point_feature(tags) == expected_kind


def test_json_overpass_and_regional_pbf_paths_have_identical_features(tmp_path):
    source = _feature_dataset()
    payload = source.to_overpass_json()

    json_path = tmp_path / "features.json"
    json_path.write_text(json.dumps(payload), encoding="utf-8")
    stored_json = load_dataset_file(json_path)

    overpass = load_osm_data(
        "QTEST",
        Path(__file__).parents[1] / "src" / "riverfahrplan" / "resources" / "queries",
        tmp_path / "cache",
        use_cache=False,
        client=_OverpassFixtureClient(payload),
    )

    xml_path = tmp_path / "features.osm"
    xml_path.write_text(_dataset_xml(source), encoding="utf-8")
    pbf_path = tmp_path / "features.osm.pbf"
    pbf_path.write_bytes(b"fixture")
    fake_osmium = tmp_path / "osmium"
    fake_osmium.write_text(
        f'#!/bin/sh\ncat "{xml_path}"\n',
        encoding="utf-8",
    )
    fake_osmium.chmod(0o755)
    regional_source = load_pbf_dataset(
        pbf_path,
        fake_osmium,
        expressions=REGIONAL_FILTER_EXPRESSIONS,
    )
    regional = RegionalDatasetIndex(regional_source).subset_for("QTEST")

    expected = sorted(
        (node_id, kind) for node_id, kind in EXPECTED_FEATURES.items()
    )
    results = [_semantics(data) for data in (stored_json, overpass, regional)]

    assert [
        (node_id, kind) for node_id, kind, _km in results[0]
    ] == expected
    assert results[0] == results[1] == results[2]
