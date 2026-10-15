"""Native area geometry, holes, boundaries, suppression and snapshot parity."""
import pytest
from riverfahrplan import areas
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures

worker = fixtures.worker


def data(case):
    d = OsmDataset()
    for ident, point in enumerate([(0, 0), (2, 0), (2, 2), (0, 2),
                                   (.7, .7), (1.3, .7), (1.3, 1.3), (.7, 1.3)], 1):
        d.nodes[ident] = OsmNode(ident, *point)
    tags = {"boundary": "protected_area", "name": "Schutz 🦦", "wikidata": "Q20"}
    d.ways[10] = OsmWay(10, [1, 2, 3, 4, 1], dict(tags))
    d.ways[11] = OsmWay(11, [5, 6, 7, 8, 5])
    if case != "way":
        d.relations[20] = OsmRelation(20, dict(tags), [{"type": "way", "ref": 10, "role": "outer"}])
        members = d.relations[20].members
        if case in {"hole", "missing_inner"}: members.append({"type": "way", "ref": 11, "role": "inner"})
        if case == "missing_inner": del d.ways[11]
        if case == "missing_outer": del d.ways[10]
        if case == "missing_node": del d.nodes[2]
        if case == "nested": members.append({"type": "relation", "ref": 99})
        if case == "node_member": members.append({"type": "node", "ref": 1})
        if case == "unknown_role": members[0]["role"] = "other"
        if case == "empty_role": members[0]["role"] = ""
        if case == "duplicate": members.append(dict(members[0]))
        if case == "string_ref": members[0]["ref"] = "10"
        if case == "fragments":
            d.ways[10].node_ids = [1, 2, 3]
            d.ways[12] = OsmWay(12, [3, 4, 1])
            members.append({"type": "way", "ref": 12})
    if case == "open": d.ways[10].node_ids = [1, 2, 3]
    if case == "bowtie": d.ways[10].node_ids = [1, 3, 2, 4, 1]
    if case == "same_id": d.relations[10] = d.relations.pop(20); d.relations[10].osm_id = 10
    if case in {"admin", "level2", "level4", "missing_level", "empty_level"}:
        for obj in [d.ways[10], d.relations[20]]:
            obj.tags["boundary"] = "administrative"
            if case != "missing_level": obj.tags["admin_level"] = {"admin": "8", "level2": "2", "level4": "4", "empty_level": ""}[case]
    if case == "sort":
        for ident, name, level in [(30, "Z", "8"), (31, "A", "6"), (32, "", "6")]:
            d.ways[ident] = OsmWay(ident, [1, 2, 3, 4, 1], {"boundary": "administrative", "admin_level": level, "name": name})
    if case == "ignored_bad_ref":
        d.relations[20].tags["boundary"] = "other"
        d.relations[20].members.append({"type": "way", "ref": "invalid"})
    if case == "nested_bad_ref":
        d.relations[20].members.append({"type": "relation", "ref": "invalid"})
    if case == "float_ref": d.relations[20].members[0]["ref"] = 10.9
    if case == "whitespace_ref": d.relations[20].members[0]["ref"] = "  +10  "
    if case == "unicode_ref": d.relations[20].members[0]["ref"] = "١٠"
    if case == "underscore_ref": d.relations[20].members[0]["ref"] = "1_0"
    return d


CASES = ["way", "relation", "hole", "missing_inner", "missing_outer", "missing_node",
         "nested", "node_member", "unknown_role", "empty_role", "duplicate", "string_ref",
         "fragments", "open", "bowtie", "same_id", "admin", "level2", "level4",
         "missing_level", "empty_level", "sort", "ignored_bad_ref", "nested_bad_ref", "float_ref", "whitespace_ref", "unicode_ref", "underscore_ref"]


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_complete_area_queries(case, backend, worker):
    dataset = data(case)
    expected = areas.AreaIndex(dataset)
    actual = areas.AreaIndex(dataset, backend=backend, rust_command=worker)
    assert actual.areas == expected.areas
    for coordinates in [[(-1, .5), (3, .5)], [(-1, 0), (3, 0)],
                        [(.8, 1), (1.2, 1)], [(-1, -1), (0, 0)], [], [(0, 0)],
                        [(0, 0), (0, 0)], [(2, 1), (1, 1)]]:
        nodes = {i: OsmNode(i, *p) for i, p in enumerate(coordinates)}
        assert actual.intersect(list(nodes), nodes) == expected.intersect(list(nodes), nodes)
    assert actual.intersect([999], {}) == []
    for point in [(.5, .5), (0, .5), (1, 1), (.7, 1), (2, 2), (3, 3), (None, 1)]:
        assert actual.containing_point(*point) == expected.containing_point(*point)


def test_native_does_not_construct_python_geometry(worker, monkeypatch):
    dataset = data("hole")
    expected = areas.AreaIndex(dataset).containing_point(0, .5)
    def forbidden(*args, **kwargs):
        raise AssertionError("Python area geometry executed")
    for name in ["LineString", "Point", "polygonize", "unary_union", "STRtree", "_relation_polygon", "_rings"]:
        monkeypatch.setattr(areas, name, forbidden)
    actual = areas.AreaIndex(dataset, backend="rust", rust_command=worker)
    assert actual.containing_point(0, .5) == expected


def test_geometry_snapshot_survives_dataset_mutation(worker):
    dataset = data("hole")
    index = areas.AreaIndex(dataset, backend="compare", rust_command=worker)
    dataset.nodes[1].lon = 99
    dataset.ways.clear()
    dataset.relations.clear()
    assert index.containing_point(.5, .5)


def test_regional_build_native_areas(worker, tmp_path):
    from riverfahrplan.pipeline import load_dataset_file
    from riverfahrplan.regional import build_regional_site
    from riverfahrplan.resources import default_web_dir
    import json
    dataset = load_dataset_file(fixtures.ROOT / "tests/fixtures/simple_river.json")
    boundaries = OsmDataset()
    xs = [n.lon for n in dataset.nodes.values()]
    ys = [n.lat for n in dataset.nodes.values()]
    for ident, point in enumerate([(min(xs)-1, min(ys)-1), (max(xs)+1, min(ys)-1),
                                   (max(xs)+1, max(ys)+1), (min(xs)-1, max(ys)+1)], 1):
        boundaries.nodes[ident] = OsmNode(ident, *point)
    boundaries.ways[100] = OsmWay(100, [1, 2, 3, 4, 1], {"boundary": "protected_area", "name": "Test"})
    outputs = []
    for backend in ["python", "rust"]:
        root = tmp_path / backend
        build_regional_site(dataset, root, default_web_dir(), wikidata_ids=["QTEST"],
                            boundary_dataset=boundaries, areas_backend=backend, rust_command=worker)
        model = json.loads((root / "rivers/QTEST/river.json").read_text())
        outputs.append((model["metadata"]["traversed_areas"],
                        [(b["way_id"], b["junction_areas"]) for b in model["branches"]]))
    assert outputs[0] == outputs[1]


@pytest.mark.parametrize("corruption", ["schema", "identity", "category", "name", "extra", "match"])
def test_rejects_invalid_responses(corruption, worker, monkeypatch):
    from riverfahrplan import areas_rust
    from copy import deepcopy
    index = areas.AreaIndex(data("way"), backend="rust", rust_command=worker)
    area = deepcopy(index.areas[0])
    area["match"] = "interior"
    response = {"schema_version": 1, "areas": [area]}
    if corruption == "schema": response["schema_version"] = True
    if corruption == "identity": area["osm_id"] = 999
    if corruption == "category": area["category"] = "unknown"
    if corruption == "name": area["name"] = "invented"
    if corruption == "extra": response["extra"] = True
    if corruption == "match": area["match"] = "unknown"
    def fake(command, flag, payload, timeout, *, decoder):
        return decoder(response)
    monkeypatch.setattr(areas_rust, "_run", fake)
    with pytest.raises(ValueError):
        index.containing_point(1, 1)


def test_explicit_backend_contract():
    assert areas.AreaIndex(data("way"), rust_command="missing").areas
    with pytest.raises(ValueError, match="backend"):
        areas.AreaIndex(data("way"), backend="invalid")


@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_intersection_preserves_area_record_identity(backend, worker):
    index = areas.AreaIndex(data("way"), backend=backend, rust_command=worker)
    nodes = {1: OsmNode(1, -1, 1), 2: OsmNode(2, 3, 1)}
    result = index.intersect([1, 2], nodes)
    assert result[0] is index.areas[0]
    result[0]["name"] = "Changed"
    assert index.intersect([1, 2], nodes)[0]["name"] == "Changed"
    point = index.containing_point(1, 1)[0]
    assert point["name"] == "Changed"
    assert point is not index.areas[0]
