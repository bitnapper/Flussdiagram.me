"""Batch model integration keeps publication, cache and source ownership intact."""
from copy import deepcopy
import json
from pathlib import Path
import pytest
from flussdiagramme import native_model, native_publication
from flussdiagramme.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures
from test_native_regional_driver import data, boundary

def semantic(report):
    return {key:value for key,value in report.items() if key not in {'slowest_phase'}}
