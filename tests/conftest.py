"""Expose an explicitly selected native test worker to default CLI resolution."""
import os
import sys
from pathlib import Path
import pytest

@pytest.fixture(autouse=True, scope='session')
def native_worker_path():
    worker=os.environ.get('FLUSSDIAGRAMME_TEST_RUST_COMMAND')
    original=os.environ.get('PATH','')
    os.environ['PATH']=str(Path(sys.executable).parent)+os.pathsep+original
    if worker:os.environ['PATH']=str(Path(worker).resolve().parent)+os.pathsep+os.environ['PATH']
    yield
    os.environ['PATH']=original
