"""Prepare from the owned PBF source and release it before global publication."""
from copy import deepcopy
import json
import weakref
import pytest
from riverfahrplan import connected_waterbodies_rust as native
from riverfahrplan.resources import default_web_dir
from riverfahrplan.worker_session import RustWorkerSession
from test_connected_waterbodies_rust import data
from test_graph_rust import worker, osmium, pbf_fixtures
from test_native_regional_driver import boundary
from test_retained_area_index import threads

def public_files(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*')
            if p.is_file() and not p.name.startswith(('.', 'build-'))}
