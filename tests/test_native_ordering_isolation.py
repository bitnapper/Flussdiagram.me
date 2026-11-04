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
from riverfahrplan.native_configuration import STAGES, model_configuration
from riverfahrplan.native_contracts import ID_ORDER_CONTRACT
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


@pytest.mark.parametrize('version,accepted', [
    ('2.8.8', False), ('3.0', True), ('3.7', True), ('3.8', False),
])
def test_ordering_contract_preserves_supported_versions(monkeypatch, version, accepted):
    from riverfahrplan import main_path_rust
    from riverfahrplan.native_contracts import ID_ORDER_CONTRACT
    monkeypatch.setattr(main_path_rust, 'distribution_version', lambda name: version)
    if accepted:
        assert main_path_rust.id_order_contract() == ID_ORDER_CONTRACT
    else:
        with pytest.raises(ValueError, match='ordering contract'):
            main_path_rust.id_order_contract()
