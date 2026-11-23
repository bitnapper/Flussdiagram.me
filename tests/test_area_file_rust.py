"""Compact views, hash-bound updates and streaming file validation."""
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from riverfahrplan.worker_session import RustWorkerSession
from test_areas_rust import worker, data

def model(identity='Q1'):
    return {'wikidata_id': identity if identity.startswith('Q') else None, **({'river_id': identity} if identity.startswith(('R', 'W')) else {}), 'main_path': [1, 2, 3], 'name': 'Straße 🦖', 'metadata': {'keep': [2 ** 200, -0.0, 1e-05, 5e-324]}, 'branches': [{'junction_lon': 0.0, 'junction_lat': 0.0, 'label': 'x'}, {'junction_lon': None, 'junction_lat': 1.0}]}

@pytest.mark.parametrize('failure', ['schema', 'identity', 'limit', 'node', 'branches', 'branch', 'missing_path', 'extra'])
def test_bad_native_views(worker, tmp_path, failure):
    path = tmp_path / 'river.json'
    source = model()
    request = {'schema_version': 99, 'river_id': 'Q1', 'input_path': str(path), 'input_limit_bytes': 100000}
    if failure == 'schema':
        request['schema_version'] = 98
    elif failure == 'identity':
        request['river_id'] = 'Q2'
    elif failure == 'limit':
        request['input_limit_bytes'] = 2
    elif failure == 'node':
        source['main_path'] = [1.0]
    elif failure == 'branches':
        source['branches'] = None
    elif failure == 'branch':
        source['branches'] = [None]
    elif failure == 'missing_path':
        source.pop('main_path')
    elif failure == 'extra':
        request['model'] = source
    path.write_text(json.dumps(source))
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with pytest.raises(ValueError):
            session.run('--river-area-view', request, 300, decoder=lambda v: v)
        assert session.stats() == before
