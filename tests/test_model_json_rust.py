"""Lossless native model serialization, ordered metadata and atomic failures."""
import json
from pathlib import Path
import math
import random
import struct
import pytest
from riverfahrplan import json_writer_rust, pipeline
from test_passage_nodes_rust import fixtures

worker = fixtures.worker
reference = fixtures.reference


@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_model_json_bytes_and_roundtrip(name, filename, identity, old, backend, worker, tmp_path):
    dataset = reference.load_case(filename, old)
    snapshots = []
    for choice in ['python', backend]:
        path = tmp_path / choice / 'river.json'
        model = pipeline.process(identity, dataset, path, tmp_path / choice / 'river.svg',
                                 model_json_backend=choice, rust_command=worker)
        assert pipeline.load_river_model_file(path).as_dict() == model.as_dict()
        snapshots.append(path.read_bytes())
    assert snapshots[0] == snapshots[1]


def test_ordered_free_metadata_keys_large_integers_and_float_spelling(worker, tmp_path):
    rng = random.Random(52)
    floats = [0., -0., 1e-4, 1e-5, 1e16, 1e15, 5e-324]
    for _ in range(10000):
        value = struct.unpack('!d', rng.getrandbits(64).to_bytes(8, 'big'))[0]
        if math.isfinite(value): floats.append(value)
    value = {'z': [2**128, -2**128, floats], 'a': {'last': '🦖\n\t\\"', 'first': ()},
             'keys': {None: 1, False: 2, 9: 3, 1.5: 4, 'null': 5}}
    path = json_writer_rust.write_json(value, tmp_path / 'output.json', backend='rust', rust_command=worker)
    assert path.read_bytes() == json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def test_native_writer_uses_text_transport_without_python_file_writer(worker, monkeypatch, tmp_path):
    value = {'wikidata_id': 'Q1', 'metadata': {'z': 0., 'a': -0.}}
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


@pytest.mark.parametrize('failure', ['response', 'bytes', 'timeout', 'compare', 'nonfinite'])
def test_failed_native_serialization_preserves_previous_file(failure, worker, monkeypatch, tmp_path):
    target = tmp_path / 'river.json'
    target.write_bytes(b'previous')
    original = json_writer_rust._run
    def broken(command, flag, request, timeout, *, decoder):
        original(command, flag, request, timeout, decoder=decoder)
        if failure == 'timeout': raise ValueError('timeout')
        if failure == 'response': return decoder({})
        if failure == 'bytes': return decoder({'schema_version': 1, 'bytes': -1})
        Path(request['output_path']).write_bytes(b'corrupt')
    monkeypatch.setattr(json_writer_rust, '_run', broken)
    with pytest.raises(ValueError):
        json_writer_rust.write_json({'v': float('nan') if failure == 'nonfinite' else 1.}, target,
                                   backend='compare', rust_command=worker)
    assert target.read_bytes() == b'previous'
    assert not list(tmp_path.glob('.riverfahrplan-*'))
