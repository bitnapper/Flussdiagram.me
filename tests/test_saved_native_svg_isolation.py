"""Saved-model native SVG keeps reference imports out of the child process."""
import json
import os
from pathlib import Path
import subprocess
import sys
import pytest
from riverfahrplan.model import RiverModel
from native_test_api import render_svg
from test_graph_rust import worker

@pytest.mark.parametrize('layout', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('mode', ['direct', 'host', 'none', 'standalone'])
def test_saved_native_cli_isolated_output_parity(layout, mode, worker, tmp_path):
    model = RiverModel('Q123', 'Testfluss', 1, 2, 1.0, [1, 2])
    source = tmp_path / 'river.json'
    source.write_text(json.dumps(model.as_dict()))
    expected, actual = (tmp_path / 'expected.svg', tmp_path / 'actual.svg')
    render_svg(model, expected, backend='rust', rust_command=worker, layout_preset=layout, waterway_link_mode=mode, legend=True, debug=True)
    code = "\nimport importlib.abc\nimport sys\nclass Guard(importlib.abc.MetaPathFinder):\n    def find_spec(self, fullname, path=None, target=None):\n        forbidden = ('networkx', 'riverfahrplan.svg_renderer', 'riverfahrplan.pipeline',\n                     'riverfahrplan.graph', 'riverfahrplan.hydrology')\n        if any(fullname == n or fullname.startswith(n + '.') for n in forbidden):\n            raise AssertionError('reference import: ' + fullname)\nsys.meta_path.insert(0, Guard())\nfrom riverfahrplan.cli import main\nraise SystemExit(main())\n"
    env = os.environ.copy()
    env['PYTHONPATH'] = os.pathsep.join([str(Path(__file__).parents[1] / 'src'), env.get('PYTHONPATH', '')])
    result = subprocess.run([sys.executable, '-c', code, '--river-json-input', str(source), '--svg-output', str(actual), '--rust-command', worker, '--layout-preset', layout, '--waterway-link-mode', mode, '--legend', '--debug', '--quiet'], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert actual.read_bytes() == expected.read_bytes()
