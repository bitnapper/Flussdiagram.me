"""Resolve file paths from a retained source, without Python views/coordinates."""
from copy import deepcopy
import json
from pathlib import Path
import pytest
from riverfahrplan.osm import OsmDataset
from riverfahrplan.worker_session import RustWorkerSession
from test_areas_rust import worker, data, CASES
from test_area_file_rust import model
from test_area_file_enrichment import encoded
from test_retained_area_index import threads

class ForbiddenNodes:

    def __contains__(self, key):
        raise AssertionError('Python coordinate lookup')

    def __getitem__(self, key):
        raise AssertionError('Python coordinate lookup')

def import_nodes(session, dataset):
    session.import_dataset('source', OsmDataset(nodes=deepcopy(dataset.nodes)))
