import json
from pathlib import Path

from riverfahrplan.areas import AreaIndex
from riverfahrplan.osm import OsmDataset, OsmNode, OsmRelation, OsmWay
from riverfahrplan.pipeline import load_dataset_file
from riverfahrplan.regional import build_regional_site
from riverfahrplan.resources import default_web_dir


def test_area_index_uses_interior_and_excludes_holes_and_boundary_lines():
    boundaries = OsmDataset()
    coordinates = {
        1: (0, 0), 2: (2, 0), 3: (2, 2), 4: (0, 2),
        5: (0.7, 0.7), 6: (1.3, 0.7), 7: (1.3, 1.3), 8: (0.7, 1.3),
    }
    for node_id, (lon, lat) in coordinates.items():
        boundaries.nodes[node_id] = OsmNode(node_id, lon, lat)
    boundaries.ways[10] = OsmWay(10, [1, 2, 3, 4, 1])
    boundaries.ways[11] = OsmWay(11, [5, 6, 7, 8, 5])
    boundaries.relations[20] = OsmRelation(20, {
        "boundary": "protected_area", "name": "Schutzgebiet", "wikidata": "Q20",
    }, [{"type": "way", "ref": 10, "role": "outer"},
        {"type": "way", "ref": 11, "role": "inner"}])
    index = AreaIndex(boundaries)

    def hits(coordinates):
        nodes = {n: OsmNode(n, *coord) for n, coord in enumerate(coordinates)}
        return index.intersect(list(nodes), nodes)

    assert [area["osm_id"] for area in hits([(-1, 0.5), (3, 0.5)])] == [20]
    assert hits([(-1, 0), (3, 0)]) == []
    assert hits([(0.8, 1), (1.2, 1)]) == []
    assert hits([(-1, -1), (0, 0)]) == []
    assert index.containing_point(0.5, 0.5)[0]["match"] == "interior"
    assert index.containing_point(0, 0.5)[0]["match"] == "boundary"
    assert index.containing_point(1, 1) == []


def test_unclosed_boundary_does_not_create_a_partial_area():
    data = OsmDataset()
    data.nodes = {n: OsmNode(n, *point) for n, point in
                  enumerate([(0, 0), (1, 0), (1, 1)])}
    data.ways[10] = OsmWay(10, [0, 1, 2])
    data.relations[20] = OsmRelation(20, {
        "boundary": "administrative", "admin_level": "8",
    }, [{"type": "way", "ref": 10, "role": "outer"}])
    assert AreaIndex(data).intersect([0, 1], data.nodes) == []


def test_regional_build_persists_areas_without_copying_boundaries_to_workers(tmp_path):
    fixture = Path(__file__).parent / "fixtures" / "simple_river.json"
    river_data = load_dataset_file(fixture)
    boundaries = OsmDataset()
    lon = [node.lon for node in river_data.nodes.values()]
    lat = [node.lat for node in river_data.nodes.values()]
    coordinates = [(min(lon) - 1, min(lat) - 1),
                   (max(lon) + 1, min(lat) - 1),
                   (max(lon) + 1, max(lat) + 1),
                   (min(lon) - 1, max(lat) + 1)]
    for node_id, (x, y) in enumerate(coordinates, 1):
        boundaries.nodes[node_id] = OsmNode(node_id, x, y)
    boundaries.ways[100] = OsmWay(100, [1, 2, 3, 4, 1], {
        "boundary": "administrative", "admin_level": "8", "name": "Teststadt",
    })
    output = tmp_path / "site"
    build_regional_site(river_data, output, default_web_dir(),
                        wikidata_ids=["QTEST"], boundary_dataset=boundaries,
                        jobs=2)
    model = json.loads((output / "rivers" / "QTEST" / "river.json").read_text())
    assert model["metadata"]["traversed_areas"] == [{
        "object_type": "way", "osm_id": 100, "category": "administrative",
        "name": "Teststadt", "wikidata_id": None, "admin_level": "8",
        "boundary": "administrative",
    }]
    tributary = next(
        branch for branch in model["branches"]
        if branch["kind"] == "tributary"
    )
    assert tributary["junction_lon"] is not None
    assert tributary["junction_lat"] is not None
    assert tributary["junction_areas"] == [{
        "object_type": "way", "osm_id": 100, "category": "administrative",
        "name": "Teststadt", "wikidata_id": None, "admin_level": "8",
        "boundary": "administrative", "match": "interior",
    }]
