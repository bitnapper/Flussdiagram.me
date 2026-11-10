import json

from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pipeline import process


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


def test_way_only_waterway_is_rendered_and_catalogued_with_identity(tmp_path):
    dataset = way_only_dataset()

    model = process(
        "Q141505112",
        dataset,
        tmp_path / "river.json",
        tmp_path / "river.svg",
    )
    catalogue = build_catalogue(dataset, {"Q141505112"})

    assert model.name == "Hornungstalbach"
    assert model.main_path == [1, 2, 3]
    main_way = next(
        item for item in model.metadata["osm_objects"]
        if item["object_type"] == "way"
    )
    assert main_way == {
        "object_type": "way",
        "osm_id": 335590941,
        "roles": ["main"],
        "tags": {
            "waterway": "stream",
            "name": "Hornungstalbach",
            "wikidata": "Q141505112",
        },
    }
    assert json.loads((tmp_path / "river.json").read_text(encoding="utf-8"))[
        "wikidata_id"
    ] == "Q141505112"

    feature = catalogue["features"][0]
    assert feature["properties"]["wikidata_id"] == "Q141505112"
    assert feature["properties"]["osm_relation_ids"] == []
    assert feature["properties"]["osm_way_ids"] == [335590941]
    assert feature["properties"]["diagram_available"] is True


def test_way_only_waterway_records_the_downstream_way(tmp_path):
    from riverfahrplan.osm import OsmWay

    dataset = way_only_dataset()
    del dataset.ways[335590941]
    tags = {"waterway": "stream", "name": "Hornungstalbach"}
    dataset.ways[10] = OsmWay(10, [3, 2], tags)
    dataset.ways[20] = OsmWay(20, [2, 1], tags)

    model = process("W10", dataset, tmp_path / "river.json", tmp_path / "river.svg")

    assert model.main_path == [1, 2, 3]
    assert model.metadata["mouth_way_id"] == 20
