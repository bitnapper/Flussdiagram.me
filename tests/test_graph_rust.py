"""Shared native integration fixtures."""
import os
from pathlib import Path
from types import SimpleNamespace
import json
import pytest
from flussdiagramme.osm import OsmDataset

@pytest.fixture
def worker():
    command = os.environ.get("FLUSSDIAGRAMME_TEST_RUST_COMMAND")
    if not command:
        pytest.skip("optional Rust worker required")
    return str(Path(command).resolve())

CASES=[('simple','simple_river.json','QTEST',False),('side_stream','multiway_side_stream.json','QTEST',False),('osm_relation','multiway_side_stream.json','R901',False),('rhumekanal','rhumekanal_terminal_connections.json','Q141637948',False),('rhumekanal_old','rhumekanal_terminal_connections.json','W202939662',True),('muehlengraben','muehlengraben_terminal_and_lake.json','Q89992007',False),('edge_cases','graph_contract_edges.json','R100',False),('equal_paths','graph_contract_edges.json','R100',False)]
def load_case(filename,old=False):
    data=OsmDataset();data.merge_json(json.loads(Path(__file__).with_name('fixtures').joinpath(filename).read_text()))
    if old:
        del data.relations[21484910]
        for ident in (323027049,323027051,323027052,323027053):data.ways[ident].node_ids.reverse()
    return data
reference=SimpleNamespace(CASES=CASES,load_case=load_case)
@pytest.fixture
def osmium():
    import shutil
    value=shutil.which('osmium')
    if not value:pytest.skip('osmium required')
    return value
import test_catalogue_pbf as pbf_fixtures

ROOT = Path(__file__).parents[1]
from native_test_api import build_graph,build_river_model
