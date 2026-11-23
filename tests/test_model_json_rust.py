"""Lossless native model serialization, ordered metadata and atomic failures."""
import json
from pathlib import Path
import math
import random
import struct
import pytest
from riverfahrplan import json_writer_rust
from test_passage_nodes_rust import fixtures
worker = fixtures.worker
reference = fixtures.reference

def test_ordered_free_metadata_keys_large_integers_and_float_spelling(worker, tmp_path):
    rng = random.Random(52)
    floats = [0.0, -0.0, 0.0001, 1e-05, 1e+16, 1000000000000000.0, 5e-324]
    for _ in range(10000):
        value = struct.unpack('!d', rng.getrandbits(64).to_bytes(8, 'big'))[0]
        if math.isfinite(value):
            floats.append(value)
    value = {'z': [2 ** 128, -2 ** 128, floats], 'a': {'last': '🦖\n\t\\"', 'first': ()}, 'keys': {None: 1, False: 2, 9: 3, 1.5: 4, 'null': 5}}
    path = json_writer_rust.write_json(value, tmp_path / 'output.json', backend='rust', rust_command=worker)
    assert path.read_bytes() == json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()

def test_native_writer_uses_text_transport_without_python_file_writer(worker, monkeypatch, tmp_path):
    value = {'wikidata_id': 'Q1', 'metadata': {'z': 0.0, 'a': -0.0}}
    expected = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()
    original = json_writer_rust._run
    captured = []

    def checked(command, mode, request, timeout, *, decoder):
        captured.append((mode, request.copy()))
        return original(command, mode, request, timeout, decoder=decoder)
    monkeypatch.setattr(json_writer_rust, '_run', checked)
    monkeypatch.setattr(Path, 'write_text', lambda *a, **k: pytest.fail('Python artifact writer executed'))
    path = json_writer_rust.write_json(value, tmp_path / 'native.json', backend='rust', rust_command=worker)
    assert path.read_bytes() == expected
    assert len(captured) == 1 and captured[0][0] == '--raw-ordered-json'
    assert captured[0][1]['schema_version'] == 84
    assert captured[0][1]['json'].encode('utf-8') == expected
