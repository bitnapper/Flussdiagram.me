from riverfahrplan.osm import OsmDataset, OsmRelation, OsmWay
from riverfahrplan.water_features import (
    waterway_relation_for_ways,
    waterway_relation_index,
)


def test_indexed_relation_lookup_preserves_identity_and_overlap_priority():
    dataset = OsmDataset()
    dataset.ways[1] = OsmWay(1, [1, 2], {"wikidata": "Q7"})
    dataset.ways[2] = OsmWay(2, [2, 3], {})
    dataset.relations[10] = OsmRelation(10, {"type": "waterway", "name": "Named"}, [
        {"type": "way", "ref": 1}, {"type": "way", "ref": 1},
        {"type": "way", "ref": 2},
    ])
    dataset.relations[11] = OsmRelation(11, {"type": "waterway", "wikidata": "Q7"}, [
        {"type": "way", "ref": 1},
    ])
    dataset.relations[12] = OsmRelation(12, {"type": "waterway", "name": "Other"}, [
        {"type": "way", "ref": 1}, {"type": "way", "ref": 2},
    ])
    dataset.relations[13] = OsmRelation(13, {"type": "multipolygon"}, [
        {"type": "way", "ref": 1},
    ])
    index = waterway_relation_index(dataset)
    for ids, expected in [({1}, 11), ({1, 2}, 11), ({2}, 10), ({3}, None)]:
        selected = waterway_relation_for_ways(dataset, ids, index)
        assert (selected.osm_id if selected else None) == expected
        assert selected is waterway_relation_for_ways(dataset, ids)
