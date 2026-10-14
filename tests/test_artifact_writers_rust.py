"""Native JSON spelling and filesystem writes preserve exact public artifacts."""
import json
import math
import random
import struct
import subprocess
from pathlib import Path
import pytest
from riverfahrplan import geojson, manifest
from test_river_geojson_rust import prepared, CASES
from test_manifest_rust import complete
from test_passage_nodes_rust import fixtures

worker = fixtures.worker


def encoded(worker, value):
    process = subprocess.run([str(worker), "--artifact-json"], input=json.dumps({"schema_version": 49, "value": value}),
                             text=True, capture_output=True, check=True)
    result = json.loads(process.stdout)
    assert result["schema_version"] == 1
    return result["json"]


def test_exact_float_and_integer_spelling(worker):
    rng = random.Random(49)
    values = [0., -0., 0, 1, -1, 2**63-1, 2**64-1, 9007199254740993,
              1e-4, 1e-5, 1e15, 1e16, 1e20, 1e-300, 5e-324, 1.7976931348623157e308]
    for exponent in range(-323, 309):
        value = float("1e" + str(exponent))
        for adjacent in [value, math.nextafter(value, 0.), math.nextafter(value, math.inf)]:
            if math.isfinite(adjacent): values.extend([adjacent, -adjacent])
    for _ in range(100_000):
        value = struct.unpack("!d", rng.getrandbits(64).to_bytes(8, "big"))[0]
        if math.isfinite(value): values.append(value)
    actual = encoded(worker, values)
    expected = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    if actual != expected:
        actual_parts = actual[1:-1].split(","); expected_parts = expected[1:-1].split(",")
        differences = [(repr(v), a, e) for v, a, e in zip(values, actual_parts, expected_parts) if a != e]
        pytest.fail(str(differences[:10]))


@pytest.mark.parametrize("value", ["Straße 🦦", "\"\\\n\r\t\b\f", "".join(chr(i) for i in range(32)),
                                  "\u007f\u0085\u2028\u2029", {"z": [None, True, False], "ä": "Wasser"}])
def test_string_escaping_and_scalars(value, worker):
    assert encoded(worker, value) == json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_geojson_native_writer_bytes(case, backend, worker, tmp_path):
    dataset, model = prepared(case)
    expected = geojson.write_river_geojson(model, dataset, tmp_path / "python.geojson")
    actual = geojson.write_river_geojson(model, dataset, tmp_path / "nested/rust.geojson", backend=backend, rust_command=worker)
    assert actual.read_bytes() == expected.read_bytes()


@pytest.mark.parametrize("backend", ["rust", "compare"])
def test_manifest_native_writer_bytes(backend, worker, tmp_path):
    directory = complete(tmp_path)
    expected, _ = manifest.write_manifest([directory], tmp_path / "python.json")
    actual, _ = manifest.write_manifest(iter([directory]), tmp_path / "rust.json", backend=backend, rust_command=worker)
    assert actual.read_bytes() == expected.read_bytes()


def test_native_writers_do_not_call_python_file_or_artifact_json_writers(worker, monkeypatch, tmp_path):
    dataset, model = prepared("objects")
    directory = complete(tmp_path)
    expected_geo = geojson.write_river_geojson(model, dataset, tmp_path / "python.geojson").read_bytes()
    expected_manifest = manifest.write_manifest([directory], tmp_path / "python.json")[0].read_bytes()
    def forbidden(*args, **kwargs): raise AssertionError("Python artifact file writer executed")
    original_dumps = json.dumps
    def checked_dumps(value, *args, **kwargs):
        if isinstance(value, dict) and (value.get("type") == "FeatureCollection" or "generator" in value and "rivers" in value):
            raise AssertionError("Python artifact JSON serializer executed")
        return original_dumps(value, *args, **kwargs)
    monkeypatch.setattr(Path, "write_text", forbidden)
    monkeypatch.setattr(Path, "write_bytes", forbidden)
    monkeypatch.setattr(json, "dumps", checked_dumps)
    geo = geojson.write_river_geojson(model, dataset, tmp_path / "native.geojson", backend="rust", rust_command=worker)
    result, _ = manifest.write_manifest([directory], tmp_path / "native.json", backend="rust", rust_command=worker)
    assert geo.read_bytes() == expected_geo and result.read_bytes() == expected_manifest


def test_bare_filename_and_empty_manifest_parent(worker, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    dataset, model = prepared("base")
    target = geojson.write_river_geojson(model, dataset, "bare.geojson", backend="rust", rust_command=worker)
    assert target.is_file()
    target, result = manifest.write_manifest([], tmp_path / "nested/manifest.json", backend="rust", rust_command=worker)
    assert target.is_file() and result["rivers"] == []


@pytest.mark.parametrize("corruption", ["schema", "extra"])
def test_json_probe_rejects_invalid_requests(corruption, worker):
    payload = {"schema_version": 49, "value": []}
    if corruption == "schema": payload["schema_version"] = 48
    else: payload["extra"] = True
    process = subprocess.run([str(worker), "--artifact-json"], input=json.dumps(payload), text=True, capture_output=True)
    assert process.returncode != 0


@pytest.mark.parametrize("artifact", ["geojson", "manifest"])
@pytest.mark.parametrize("failure", ["file_mismatch", "protocol", "timeout", "missing_output"])
def test_failed_native_write_preserves_existing_artifact(artifact, failure, worker, monkeypatch, tmp_path):
    from riverfahrplan import manifest_rust, river_geojson_rust
    adapter = manifest_rust if artifact == "manifest" else river_geojson_rust
    original_run = adapter._run
    directory = complete(tmp_path)
    dataset, model = prepared("objects")
    target = tmp_path / "published.json"
    target.write_bytes(b"previous successful artifact")

    def interrupted(command, flag, request, timeout, *, decoder):
        result = original_run(command, flag, request, timeout, decoder=decoder)
        staged = Path(request["output_path"])
        assert staged != target
        if failure == "file_mismatch":
            staged.write_bytes(b"incorrect artifact")
        elif failure == "protocol":
            return decoder({})
        elif failure == "timeout":
            raise ValueError("Rust worker timeout after writing")
        else:
            staged.unlink()
        return result

    monkeypatch.setattr(adapter, "_run", interrupted)
    backend = "compare" if failure == "file_mismatch" else "rust"
    with pytest.raises((ValueError, FileNotFoundError)):
        if artifact == "manifest":
            manifest.write_manifest([directory], target, backend=backend, rust_command=worker)
        else:
            geojson.write_river_geojson(model, dataset, target, backend=backend, rust_command=worker)
    assert target.read_bytes() == b"previous successful artifact"
    assert not list(tmp_path.glob(".riverfahrplan-*"))
