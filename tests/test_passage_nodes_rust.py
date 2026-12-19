"""Exact passage hit plans, holes, candidate suppression and polygon transition."""
from copy import deepcopy
import importlib.util
import json
import math
from pathlib import Path
import subprocess
from types import SimpleNamespace
import pytest
from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay, OsmRelation

def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded
fixtures = module("passage_graph_fixtures", "test_graph_rust.py")
indexed = module("passage_indexed_fixtures", "test_passage_index_equivalence.py")
worker, osmium, reference = fixtures.worker, fixtures.osmium, fixtures.reference

def synthetic():
    data = OsmDataset()
    path = list(range(1, 6))
    distances = {n: (n - 1) * 1000. for n in path}
    for ident, lon in zip(path, [-2., -1., 0., 1., 2.]):
        data.nodes[ident] = OsmNode(ident, lon, 0.)
    for ident, (lon, lat) in zip(range(10, 14), [(-.5, -1.), (1.5, -1.), (1.5, 1.), (-.5, 1.)]):
        data.nodes[ident] = OsmNode(ident, lon, lat)
    data.ways[100] = OsmWay(100, [10, 11, 12, 13, 10],
                            {"natural": "water", "water": "pond", "name": "Teich 🦖"})
    return data, path, distances

def relation(data, inner=False):
    data.relations[200] = OsmRelation(200, {"type": "multipolygon", "natural": "water", "name": "See"},
                                     [{"type": "way", "ref": 100, "role": "outer"}])
    if inner:
        for ident, (lon, lat) in zip(range(20, 24), [(-.25, -.5), (.25, -.5), (.25, .5), (-.25, .5)]):
            data.nodes[ident] = OsmNode(ident, lon, lat)
        data.ways[101] = OsmWay(101, [20, 21, 22, 23, 20], {})
        data.relations[200].members.append({"type": "way", "ref": 101, "role": "inner"})

def test_stream_area_is_ignored_in_retained_model(worker):
    from flussdiagramme.native_model import build_native_river_model

    data, path, _ = synthetic()
    data.ways[1] = OsmWay(1, list(reversed(path)), {"waterway": "river", "wikidata": "QTEST"})
    control = build_native_river_model(data, "QTEST", rust_command=worker)
    assert any(p.osm_id == 100 for p in control.passages)
    data.ways[100].tags["water"] = "stream"
    actual = build_native_river_model(data, "QTEST", rust_command=worker)
    assert not actual.passages

    data = reference.load_case("muehlengraben_terminal_and_lake.json")
    control = build_native_river_model(data, "Q89992007", rust_command=worker)
    assert any(e.kind == "waterbody" and e.osm_id == 72168
               for branch in control.branches for e in branch.side_events)
    data.relations[72168].tags["water"] = "stream"
    actual = build_native_river_model(data, "Q89992007", rust_command=worker)
    assert all(e.kind != "waterbody" or e.osm_id != 72168
               for branch in actual.branches for e in branch.side_events)
