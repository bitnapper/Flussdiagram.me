from contextlib import nullcontext
import json
import os
from pathlib import Path
import pytest
from shapely.geometry import shape
from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from flussdiagramme.connected_waterbodies import publish_connected_waterbodies
from flussdiagramme.catalogue_tiles import write_web_catalogue
from flussdiagramme.resources import default_web_dir

def fixture():
    dataset = OsmDataset()
    for ident, (lon,lat) in enumerate([(10,51),(10.01,51),(10.02,51),
                                     (10.004,50.999),(10.016,50.999),(10.016,51.001),(10.004,51.001)],1):
        dataset.nodes[ident] = OsmNode(ident,lon,lat)
    dataset.ways[10] = OsmWay(10,[1,2,3],{'waterway':'stream','name':'Bach','wikidata':'Q1'})
    dataset.ways[20] = OsmWay(20,[4,5,6,7,4],{'natural':'water','water':'lake','name':'See','wikidata':'Q2'})
    return dataset


def test_waterbody_cli_uses_one_configured_rust_session(tmp_path, monkeypatch):
    from flussdiagramme import connected_waterbodies, web_assets, worker_session

    worker = object()
    calls = []

    def session(command):
        calls.append(command)
        return nullcontext(worker)

    def render(output, *, backend, rust_command):
        assert (output, backend, rust_command) == (tmp_path, "rust", worker)
        return 1

    monkeypatch.setenv("BUILD_RUST_COMMAND", "configured-worker")
    monkeypatch.setattr(worker_session, "RustWorkerSession", session)
    monkeypatch.setattr(connected_waterbodies, "refresh_waterbody_diagrams", render)
    monkeypatch.setattr(web_assets, "prepare_web_site", lambda *args, **kwargs: ({}, 1))
    assert web_assets.main([str(tmp_path), "--waterbody-diagrams"]) == 0
    assert calls == ["configured-worker"]

def test_geodesic_perimeter_includes_island_shores(worker):
    from shapely.geometry import Polygon, MultiPolygon
    from flussdiagramme.connected_waterbodies_rust import measure
    from shapely.geometry import mapping
    def _perimeter(geometry):return measure([mapping(geometry)],rust_command=worker)[1]
    outer = [(10, 51), (10.01, 51), (10.01, 51.01), (10, 51.01), (10, 51)]
    island = [(10.002, 51.002), (10.004, 51.002), (10.004, 51.004), (10.002, 51.004), (10.002, 51.002)]
    plain, hole = (Polygon(outer), Polygon(outer, [island]))
    assert _perimeter(hole) > _perimeter(plain)
    assert abs(_perimeter(hole) - _perimeter(plain) - _perimeter(Polygon(island))) < 0.0001
    assert abs(_perimeter(MultiPolygon([plain])) - _perimeter(plain)) < 0.0001

from test_graph_rust import worker
