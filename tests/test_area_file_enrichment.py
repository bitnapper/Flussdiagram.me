"""Held GEOS queries and file publication share one bounded native operation."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from flussdiagramme.worker_session import RustWorkerSession
from test_areas_rust import worker, data, CASES
from test_area_file_rust import model
from test_retained_area_index import threads

def encoded(source, index, nodes):
    expected = deepcopy(source)
    expected.setdefault('metadata', {})['traversed_areas'] = index.intersect(source['main_path'], nodes)
    for branch in expected.get('branches', []):
        branch['junction_areas'] = index.containing_point(branch.get('junction_lon'), branch.get('junction_lat'))
    return json.dumps(expected, ensure_ascii=False, separators=(',', ':')).encode()
