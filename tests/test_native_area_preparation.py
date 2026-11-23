"""Prepare one budgeted area index before regional/model memory grows."""
import gzip
import json
import pytest
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_native_regional_driver import data, boundary, artifacts
from test_retained_area_index import threads

def source(tmp_path, osmium):
    return pbf_fixtures.make_pbf(boundary().to_overpass_json(), tmp_path / 'boundaries.pbf', osmium)
