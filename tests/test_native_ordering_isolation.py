"""The native host contract must not import the NetworkX implementation."""
import os
from pathlib import Path
import subprocess
import sys
import pytest

def test_native_stage_configuration_without_networkx_import():
    script = """
import importlib.abc
import sys
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'networkx' or fullname.startswith('networkx.'):
            raise AssertionError('reference implementation imported: ' + fullname)
sys.meta_path.insert(0, Guard())
from flussdiagramme.native_configuration import STAGES, model_configuration
from flussdiagramme.native_contracts import ID_ORDER_CONTRACT
for stage in STAGES:
    config = model_configuration(stage, river_id='QTEST')
    if 'ordering' in config:
        assert config['ordering'] == ID_ORDER_CONTRACT
assert not any(n == 'networkx' or n.startswith('networkx.') for n in sys.modules)
"""
    env = os.environ.copy()
    env['PYTHONPATH'] = os.pathsep.join([
        str(Path(__file__).parents[1] / 'src'), env.get('PYTHONPATH', '')])
    result = subprocess.run([sys.executable, '-c', script], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
