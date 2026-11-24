"""Separate process lifetimes, verified handoff and recoverable finalization."""
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import pytest
from test_native_river_build import execute, worker, osmium
from test_native_global_publication import checked_site, snapshot

def stage(worker, name, value):
    return subprocess.run([worker, '--native-build-stage', name], input=json.dumps(value),
                          text=True, capture_output=True, timeout=120)

def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
