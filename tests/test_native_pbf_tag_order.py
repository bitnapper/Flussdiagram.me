"""PBF key-order provenance survives imports, overlaps, subsets and limits."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
from flussdiagramme.osm import OsmDataset
from flussdiagramme.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from flussdiagramme.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference

def fixture():
    value = reference.load_case('simple_river.json').to_overpass_json()
    for obj in value['elements']:
        obj['tags'] = {'z-extra':'🦦 Straße', **obj.get('tags',{}), 'a-extra':'value'}
    return value

def imported(paths, osmium):
    dataset = OsmDataset()
    for path in paths:
        dataset.merge_dataset(load_pbf_dataset(path,osmium,REGIONAL_FILTER_EXPRESSIONS))
    return dataset

def assert_order(actual, expected):
    assert actual.to_overpass_json() == expected.to_overpass_json()
    for name in ('nodes','ways','relations'):
        for oid, obj in getattr(expected,name).items():
            assert list(getattr(actual,name)[oid].tags.items()) == list(obj.tags.items())

def test_missing_provenance_is_an_explicit_read_only_error(worker,osmium,tmp_path):
    path = pbf_fixtures.make_pbf(fixture(),tmp_path/'input.pbf',osmium)
    with RustWorkerSession(worker) as session:
        session.import_pbf('source',[path],osmium_command=osmium)
        before = session.stats()
        with pytest.raises(ValueError,match='tag-key order unavailable'):
            session.dataset_records('source',node_ids=[1],preserve_tag_order=True)
        assert session.stats() == before
        assert session.dataset_records('source',node_ids=[1])['elements']


def test_native_filter_keeps_nested_members_and_direct_nodes(worker, osmium, tmp_path, monkeypatch):
    objects = [
        {"type": "node", "id": n, "lat": 49, "lon": n,
         "tags": {"natural": "spring"} if n == 3 else {}}
        for n in range(1, 5)
    ]
    objects.extend([
        {"type": "way", "id": 5, "nodes": [1, 2], "tags": {"z": "x", "a": "y"}},
        {"type": "relation", "id": 6, "members": [{"type": "way", "ref": 5}]},
        {"type": "relation", "id": 7, "tags": {"type": "waterway"},
         "members": [{"type": "relation", "ref": 6}]},
    ])
    path = pbf_fixtures.make_pbf({"elements": objects}, tmp_path / "nested.pbf", osmium)
    results = []
    for mode in ("0", "1"):
        monkeypatch.setenv("FLUSSDIAGRAMME_NATIVE_PBF", mode)
        with RustWorkerSession(worker) as session:
            result = session.import_pbf("source", [path, path], preserve_tag_order=True,
                                        osmium_command=osmium if mode == "0" else "no-osmium")
            records = session.dataset_records("source", node_ids=[1, 2, 3], way_ids=[5],
                                              relation_ids=[6, 7], preserve_tag_order=True)
            results.append((result["dataset_counts"], records))
    assert results[0] == results[1]
    assert results[1][0] == {"nodes": 3, "ways": 1, "relations": 2}


def test_native_filter_delegates_wildcards_to_osmium(worker, osmium, tmp_path, monkeypatch):
    path = pbf_fixtures.make_pbf(fixture(), tmp_path / "wildcard.pbf", osmium)
    monkeypatch.setenv("FLUSSDIAGRAMME_NATIVE_PBF", "1")
    with RustWorkerSession(worker) as session:
        with pytest.raises(ValueError, match="osmium"):
            session.import_pbf("source", [path], filters=["w/waterway=ri*"],
                               osmium_command=tmp_path / "missing-osmium")
        result = session.import_pbf("source", [path], filters=["w/waterway=ri*"],
                                    osmium_command=osmium)
        assert result["dataset_counts"]["ways"] > 0


def test_native_way_index_preserves_direct_and_indirect_nodes(worker, osmium, tmp_path, monkeypatch):
    objects = [{"type": "node", "id": n, "lat": 49, "lon": n} for n in range(1, 7)]
    objects.extend([
        {"type": "way", "id": 10, "nodes": [2, 1], "tags": {"waterway": "river"}},
        {"type": "way", "id": 11, "nodes": [3, 4], "tags": {"highway": "track"}},
        {"type": "way", "id": 12, "nodes": [6, 5], "tags": {"name": "Nebenarm"}},
        {"type": "relation", "id": 20, "tags": {"type": "waterway"},
         "members": [{"type": "way", "ref": n} for n in (10, 12, 999)]},
    ])
    path = pbf_fixtures.make_pbf({"elements": objects}, tmp_path / "indexed.pbf", osmium)
    monkeypatch.setenv("FLUSSDIAGRAMME_NATIVE_PBF", "1")
    with RustWorkerSession(worker) as session:
        for key, filters, counts in [
            ("direct", ["w/waterway=stream,river"], (2, 1, 0)),
            ("mixed", ["w/waterway", "r/type=waterway"], (4, 2, 1)),
            ("indirect", ["r/type=waterway"], (4, 2, 1)),
        ]:
            info = session.import_pbf(key, [path], filters=filters, osmium_command="no-osmium")
            assert info["dataset_counts"] == dict(zip(("nodes", "ways", "relations"), counts))
        records = session.dataset_records("mixed", node_ids=[1, 2, 5, 6], way_ids=[10, 12])
        assert [e["nodes"] for e in records["elements"] if e["type"] == "way"] == [[2, 1], [6, 5]]


def test_duplicate_ways_merge_only_within_the_same_extract(worker, osmium, tmp_path, monkeypatch):
    monkeypatch.setenv("FLUSSDIAGRAMME_NATIVE_PBF", "1")
    nodes = [{"type": "node", "id": i, "lat": 49, "lon": i} for i in [1, 2]]

    def extract(name, extra):
        ways = [
            {"type": "way", "id": 10, "nodes": [1, 2],
             "tags": {"waterway": "river", extra: "yes", "name": "old"}},
            {"type": "way", "id": 10, "nodes": [],
             "tags": {"waterway": "stream", "name": name}},
        ]
        return pbf_fixtures.make_pbf({"elements": nodes + ways}, tmp_path / f"{name}.pbf", osmium)

    first = extract("First", "tunnel")
    second = extract("Second", "bridge")
    with RustWorkerSession(worker) as session:
        for name, paths, extra in [("First", [first], "tunnel"), ("Second", [first, second], "bridge")]:
            session.import_pbf(name, paths, filters=["w/waterway"], preserve_tag_order=True,
                               osmium_command="no-osmium")
            way, = session.dataset_records(name, way_ids=[10], preserve_tag_order=True)["elements"]
            assert way["nodes"] == [1, 2]
            assert way["tags"] == {"waterway": "stream", extra: "yes", "name": name}
