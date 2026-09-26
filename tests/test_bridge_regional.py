"""Regional-build regressions for bridges without shared waterway nodes."""

import json

from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.regional import RegionalDatasetIndex, build_regional_site
from riverfahrplan.resources import default_web_dir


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


def test_regional_subset_keeps_only_geometrically_near_bridge():
    assert "w/bridge" in REGIONAL_FILTER_EXPRESSIONS
    subset = RegionalDatasetIndex(_dataset()).subset_for("QTEST")
    assert 181726041 in subset.ways
    assert 99 not in subset.ways


def test_regional_build_renders_way_181726041(tmp_path):
    output = tmp_path / "site"
    build_regional_site(
        _dataset(), output, default_web_dir(), wikidata_ids=["QTEST"], jobs=1,
    )
    case = output / "rivers" / "QTEST"
    river = json.loads((case / "river.json").read_text(encoding="utf-8"))
    assert any(
        event["osm_id"] == 181726041 and event["kind"] == "bridge"
        for event in river["events"]
    )
    assert 'id="event-way-181726041"' in (
        case / "QTEST.svg"
    ).read_text(encoding="utf-8")
