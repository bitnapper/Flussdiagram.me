"""Exercise entry points in a fresh interpreter without build dependencies."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1] / 'src'
GUARD = '''
import importlib.abc
import sys
from pathlib import Path
sys.path.insert(0, sys.argv.pop(1))
class BlockBuildImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        blocked = ('networkx', 'shapely', 'pyproj', 'riverfahrplan.pipeline',
                   'riverfahrplan.graph', 'riverfahrplan.hydrology', 'riverfahrplan.pbf')
        if any(fullname == name or fullname.startswith(name + '.') for name in blocked):
            raise AssertionError('unexpected build import: ' + fullname)
sys.meta_path.insert(0, BlockBuildImports())
'''


class SingleCliIsolationTests(unittest.TestCase):
    def run_isolated(self, code, *args):
        result = subprocess.run(
            [sys.executable, '-I', '-S', '-c', GUARD + code, str(SRC), *map(str, args)],
            text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("unexpected build import:", result.stdout + result.stderr)
        return result

    def test_parser_without_renderer_or_build_dependencies(self):
        self.run_isolated('''
from riverfahrplan.cli import make_parser
parser = make_parser()
args = parser.parse_args([])
assert args.model_backend == 'native'
assert args.layout_preset == 'compact'
assert '--river-json-input' in parser.format_help()
assert 'riverfahrplan.svg_renderer' not in sys.modules
''')

    def test_saved_model_rendering_without_graph_pipeline(self):
        with tempfile.TemporaryDirectory() as directory:
            self.run_isolated('''
import json
from riverfahrplan.model import RiverModel
from riverfahrplan.cli import main
from riverfahrplan.svg_renderer import render_svg
root = Path(sys.argv[1])
model = RiverModel('Q123', 'Testfluss', 1, 2, 1.0, [1, 2])
source = root / 'river.json'
source.write_text(json.dumps(model.as_dict()))
for preset in ('compact', 'wide', 'metro'):
    output = root / (preset + '.svg')
    expected = root / (preset + '-expected.svg')
    sys.argv = ['riverfahrplan', '--model-backend', 'python', '--river-json-input', str(source),
                '--svg-output', str(output), '--layout-preset', preset,
                '--embedded', '--legend', '--quiet']
    assert main() == 0
    render_svg(model, expected, layout_preset=preset, embedded=True,
               legend=True, waterway_link_mode='host')
    assert output.read_bytes() == expected.read_bytes()
''', directory)

    def test_invalid_saved_model_options_do_not_load_pipeline(self):
        self.run_isolated('''
from riverfahrplan.cli import main
sys.argv = ['riverfahrplan', '--river-json-input', 'unused.json', '--no-cache']
try:
    main()
except SystemExit as exc:
    assert exc.code == 2
else:
    raise AssertionError('invalid combination accepted')
''')

    def test_native_transport_decoder_without_networkx(self):
        with tempfile.TemporaryDirectory() as directory:
            worker = Path(directory) / 'worker'
            worker.write_text('#!' + sys.executable + '\nimport json, sys\njson.load(sys.stdin)\nprint(\'{"ok": true}\')\n')
            worker.chmod(0o755)
            self.run_isolated('''
from riverfahrplan.graph_rust import _run
assert _run(Path(sys.argv[1]), '--test', {}, 5, decoder=lambda value: value) == {'ok': True}
''', worker)

    def test_native_svg_rejects_invalid_worker_response_without_graph_imports(self):
        with tempfile.TemporaryDirectory() as directory:
            worker = Path(directory) / 'worker'
            worker.write_text('#!' + sys.executable + '\nimport json, sys\njson.load(sys.stdin)\nfrom pathlib import Path\nPath(__file__).with_suffix(".called").touch()\nprint("{}")\n')
            worker.chmod(0o755)
            self.run_isolated('''
import json
from riverfahrplan.model import RiverModel
from riverfahrplan.cli import main
root = Path(sys.argv[1])
source = root / 'river.json'
source.write_text(json.dumps(RiverModel('Q123', 'Test', 1, 2, 1.0, [1, 2]).as_dict()))
output = root / 'output.svg'
output.write_text('previous valid output')
for backend in ('rust', 'native', 'compare'):
    sys.argv = ['riverfahrplan', '--river-json-input', str(source), '--svg-output', str(output),
                '--model-backend', backend, '--rust-command', str(root / 'worker'), '--quiet']
    assert main() == 1
    assert (root / 'worker.called').exists()
    (root / 'worker.called').unlink()
    assert output.read_text() == 'previous valid output'
''', directory)


if __name__ == '__main__':
    unittest.main()
