"""Standalone backend selection: one import, atomic publication, explicit fallback."""
import json
from pathlib import Path
import pytest
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import OSMIUM_FILTER_EXPRESSIONS
FIXTURES = Path(__file__).parent / 'fixtures'

@pytest.fixture(autouse=True)
def mock_worker_executable(tmp_path, monkeypatch):
    worker = tmp_path / 'bin/worker'
    worker.parent.mkdir()
    worker.write_text('#!/bin/sh\nexit 0\n')
    worker.chmod(493)
    monkeypatch.setenv('PATH', str(worker.parent))
