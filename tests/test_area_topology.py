"""Regression for overlapping rings in OSM boundary relations."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from test_graph_rust import worker


@pytest.mark.parametrize('role', ['outer', 'inner'])
def test_crossing_rings_preserve_area_membership(worker, tmp_path, role):
    runtime = tmp_path / 'runtime.json'
    script = Path(__file__).resolve().parents[1] / 'scripts/create-native-runtime-config.py'
    subprocess.run([sys.executable, script, runtime], check=True)
    config = json.loads(runtime.read_text())
    nodes, ways, members = [], [], []
    # Polygonizing nested, overlapping rings produces a shell with crossing holes.
    for i, (low, high) in enumerate([(0, 12), (1, 11), (2, 7), (5, 9)], 1):
        ids = []
        for x, y in [(low, low), (high, low), (high, high), (low, high)]:
            ids.append(len(nodes) + 1)
            nodes.append(dict(id=ids[-1], lon=x, lat=y))
        ways.append(dict(key=i, id=i, nodes=ids + ids[:1], tags={}))
        members.append(dict(object_type='way', reference=i, role='outer' if i == 1 else role))
    relation = dict(id=42, tags={'boundary': 'protected_area'}, members=members)
    for point, expected in [([6, 6], role == 'outer'), ([0.5, 0.5], True), ([13, 13], False)]:
        request = dict(schema_version=44, geos_library=config['geos_library'], geos_version=config['geos_version'],
                       nodes=nodes, ways=ways, relations=[relation], mode='point', coordinates=[point])
        result = subprocess.run([worker, '--areas'], input=json.dumps(request), text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        assert bool(json.loads(result.stdout)['areas']) == expected
