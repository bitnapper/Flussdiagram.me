"""Text transport bypasses typed Python trees and preserves ordered JSON semantics."""
import json

import pytest

from riverfahrplan import json_writer_rust as writer
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker


@pytest.mark.parametrize("session_mode", [False, True])
def test_text_transport_skips_typed_tree_and_preserves_converted_duplicate_keys(
        session_mode, worker, tmp_path, monkeypatch):
    value = {"z": {7: "integer", "7": "string", None: "null", "null": "text"},
             "big": [2**1000, -2**1000], "floats": [-0.0, 1e-5, 1e16],
             "escapes": "Straße 🦦\u0000\n\t\r\b\f\\\"", "tuple": (False, None)}
    def forbidden(*args, **kwargs):
        raise AssertionError("typed transport must not be constructed")
    monkeypatch.setattr(writer, "ordered", forbidden)
    expected = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    if session_mode:
        with RustWorkerSession(worker) as session:
            writer.write_json(value, tmp_path/"result.json", backend="compare", rust_command=session)
    else:
        writer.write_json(value, tmp_path/"result.json", backend="compare", rust_command=worker)
    assert (tmp_path/"result.json").read_bytes() == expected
    assert b'"7":"integer","7":"string"' in expected


def test_raw_mode_reformats_in_rust_instead_of_copying_text(worker, tmp_path):
    target = tmp_path/"result.json"
    with RustWorkerSession(worker) as session:
        session.call("--raw-ordered-json", {"schema_version": 84,
            "json": ' { "z": [1E-5, -0.00, 2e0, -0, 123456789012345678901234567890], "z": "\\u00df" } ',
            "output_path": str(target), "newline": True})
    assert target.read_text() == '{"z":[1e-05,-0.0,2.0,0,123456789012345678901234567890],"z":"ß"}\n'


@pytest.mark.parametrize("text", ["", "NaN", "Infinity", "01", "1 2", "[1,]",
    '{"x":1e400}', '{"x":NaN}', '{"x":"\\ud800"}'])
def test_invalid_raw_text_never_writes_file(worker, tmp_path, text):
    target = tmp_path/"keep.json"
    target.write_bytes(b"keep")
    with RustWorkerSession(worker) as session:
        with pytest.raises(ValueError):
            session.call("--raw-ordered-json", {"schema_version": 84, "json": text,
                "output_path": str(target), "newline": False})
        # An operation error must leave the session usable.
        session.call("--raw-ordered-json", {"schema_version": 84, "json": "null",
            "output_path": str(tmp_path/"next.json"), "newline": False})
    assert target.read_bytes() == b"keep"
    assert (tmp_path/"next.json").read_bytes() == b"null"
