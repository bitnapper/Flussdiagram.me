"""Publish native artifacts only after decoding and comparison succeed."""
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile


@contextmanager
def staged_artifact(path):
    if path is None:
        yield None
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".flussdiagramme-", dir=target.parent) as directory:
        staged = Path(directory) / target.name
        yield staged
        os.replace(staged, target)
