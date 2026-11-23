"""The native host contract must not import the NetworkX implementation."""
import os
from pathlib import Path
import subprocess
import sys
import pytest

def test_native_stage_configuration_without_networkx_import():
    script = "\nimport importlib.abc\nimport sys\nclass Guard(importlib.abc.MetaPathFinder):\n    def find_spec(self, fullname, path=None, target=None):\n        if fullname == 'networkx' or fullname.startswith('networkx.'):\n            raise AssertionError('reference implementation imported: ' + fullname)\nsys.meta_path.insert(0, Guard())\nfrom riverfahrplan.native_configuration import STAGES, model_configuration\nfrom riverfahrplan.native_contracts import ID_ORDER_CONTRACT\nfor stage in STAGES:\n    config = model_configuration(stage, river_id='QTEST')\n    if 'ordering' in config:\n        assert config['ordering'] == ID_ORDER_CONTRACT\nassert not any(n == 'networkx' or n.startswith('networkx.') for n in sys.modules)\n"
    env = os.environ.copy()
    env['PYTHONPATH'] = os.pathsep.join([str(Path(__file__).parents[1] / 'src'), env.get('PYTHONPATH', '')])
    result = subprocess.run([sys.executable, '-c', script], env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
