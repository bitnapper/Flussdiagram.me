"""Native JSON spelling with an explicit ordered, lossless transport tree."""
import json
import math
import os
from pathlib import Path

from .artifact_writes import staged_artifact
from .backend_selection import validate_backend
from .graph_rust import _run


def ordered(value):
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "bool", "value": value}
    if isinstance(value, int):
        return {"type": "int", "value": str(value)}
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("native JSON requires finite numbers")
        return {"type": "float", "value": value}
    if isinstance(value, str):
        return {"type": "string", "value": value}
    if isinstance(value, (list, tuple)):
        return {"type": "array", "value": [ordered(item) for item in value]}
    if isinstance(value, dict):
        if any(key is not None and not isinstance(key, (str, int, float)) for key in value):
            raise TypeError("unsupported JSON object key")
        return {"type": "object", "value": [[ordered(key), ordered(item)] for key, item in value.items()]}
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def write_json(value, path, *, backend="python", rust_command=None, newline=False):
    validate_backend(backend, rust_command)
    path = Path(path)
    if backend == "python":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + ("\n" if newline else ""), encoding="utf-8")
        return path
    request = {"schema_version": 52, "value": ordered(value), "newline": newline}
    with staged_artifact(path) as staged:
        request["output_path"] = os.fspath(staged)
        def decode(result):
            if (type(result) is not dict or set(result) != {"schema_version", "bytes"}
                    or type(result["schema_version"]) is not int or result["schema_version"] != 1
                    or type(result["bytes"]) is not int or result["bytes"] != staged.stat().st_size):
                raise ValueError("invalid native JSON write response")
        _run(rust_command, "--ordered-json", request, 300, decoder=decode)
        if backend == "compare":
            expected = (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + ("\n" if newline else "")).encode("utf-8")
            if staged.read_bytes() != expected:
                raise ValueError("Rust/Python ordered JSON byte mismatch")
    return path
