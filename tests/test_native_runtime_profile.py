"""Installed native defaults and plans match the independent Python preparation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import pytest
from test_native_river_build import worker, osmium, pbf_fixtures, data

def call(worker, args, env=None, cwd=None):
    return subprocess.run([worker, *args], capture_output=True, text=True, timeout=120, env=env, cwd=cwd)

def test_help_is_native(worker):
    result = call(worker, ['--native-build', '--help'])
    assert result.returncode == 0 and '--runtime-config' in result.stdout
