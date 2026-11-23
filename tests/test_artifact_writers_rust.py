"""Native JSON spelling and filesystem writes preserve exact public artifacts."""
import json
import math
import random
import struct
import subprocess
from pathlib import Path
import pytest
from riverfahrplan import manifest
from test_river_geojson_rust import prepared, CASES
from test_passage_nodes_rust import fixtures
worker = fixtures.worker

def encoded(worker, value):
    process = subprocess.run([str(worker), '--artifact-json'], input=json.dumps({'schema_version': 49, 'value': value}), text=True, capture_output=True, check=True)
    result = json.loads(process.stdout)
    assert result['schema_version'] == 1
    return result['json']

def test_exact_float_and_integer_spelling(worker):
    rng = random.Random(49)
    values = [0.0, -0.0, 0, 1, -1, 2 ** 63 - 1, 2 ** 64 - 1, 9007199254740993, 0.0001, 1e-05, 1000000000000000.0, 1e+16, 1e+20, 1e-300, 5e-324, 1.7976931348623157e+308]
    for exponent in range(-323, 309):
        value = float('1e' + str(exponent))
        for adjacent in [value, math.nextafter(value, 0.0), math.nextafter(value, math.inf)]:
            if math.isfinite(adjacent):
                values.extend([adjacent, -adjacent])
    for _ in range(100000):
        value = struct.unpack('!d', rng.getrandbits(64).to_bytes(8, 'big'))[0]
        if math.isfinite(value):
            values.append(value)
    actual = encoded(worker, values)
    expected = json.dumps(values, ensure_ascii=False, separators=(',', ':'))
    if actual != expected:
        actual_parts = actual[1:-1].split(',')
        expected_parts = expected[1:-1].split(',')
        differences = [(repr(v), a, e) for v, a, e in zip(values, actual_parts, expected_parts) if a != e]
        pytest.fail(str(differences[:10]))

@pytest.mark.parametrize('value', ['Straße 🦦', '"\\\n\r\t\x08\x0c', ''.join((chr(i) for i in range(32))), '\x7f\x85\u2028\u2029', {'z': [None, True, False], 'ä': 'Wasser'}])
def test_string_escaping_and_scalars(value, worker):
    assert encoded(worker, value) == json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))

@pytest.mark.parametrize('corruption', ['schema', 'extra'])
def test_json_probe_rejects_invalid_requests(corruption, worker):
    payload = {'schema_version': 49, 'value': []}
    if corruption == 'schema':
        payload['schema_version'] = 48
    else:
        payload['extra'] = True
    process = subprocess.run([str(worker), '--artifact-json'], input=json.dumps(payload), text=True, capture_output=True)
    assert process.returncode != 0
