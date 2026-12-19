"""Owned regional PBF sources survive only through native area publication."""
from pathlib import Path
import pytest
from flussdiagramme.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_native_regional_driver import data, boundary, artifacts
from test_retained_area_index import threads

def sources(tmp_path,osmium):
    return [pbf_fixtures.make_pbf(dataset.to_overpass_json(),tmp_path/name,osmium)
            for dataset,name in [(data(),'rivers.pbf'),(boundary(),'areas.pbf')]]
