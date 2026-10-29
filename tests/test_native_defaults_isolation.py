"""Portable profile generation must not load execution or geometry backends."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class NativeDefaultsIsolationTests(unittest.TestCase):
    def test_generation_without_reference_backends(self):
        code = '''
import importlib.abc, json, runpy, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'src'))
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        blocked = ('networkx', 'shapely', 'pyproj', 'requests',
                   'riverfahrplan.pipeline', 'riverfahrplan.graph', 'riverfahrplan.graph_rust',
                   'riverfahrplan.hydrology', 'riverfahrplan.pbf', 'riverfahrplan.svg_renderer',
                   'riverfahrplan.catalogue_rust', 'riverfahrplan.main_path_rust',
                   'riverfahrplan.worker_session', 'riverfahrplan.path_events',
                   'riverfahrplan.structure_relations', 'riverfahrplan.passage_polygons',
                   'riverfahrplan.underground_flags')
        if any(fullname == name or fullname.startswith(name + '.') for name in blocked):
            raise AssertionError('unexpected execution import: ' + fullname)
sys.meta_path.insert(0, Guard())
export = runpy.run_path(str(root / 'scripts/export-native-defaults.py'))
first = export['defaults']()
encoded = json.dumps(first)
first['casefold']['TEST'] = 'mutated'
first['model_configuration']['start']['feature_specs'].clear()
first['layouts']['metro']['width'] = 1
assert json.dumps(export['defaults']()) == encoded
print(encoded)
'''
        result = subprocess.run([sys.executable, '-I', '-S', '-c', code, str(ROOT)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        profile = json.loads(result.stdout)
        self.assertEqual(profile['schema_version'], 1)
        self.assertEqual(set(profile['layouts']), {'compact', 'wide', 'metro'})
        self.assertEqual(profile['model_configuration']['start']['geodesic_runtime']['library'], None)
        self.assertEqual(profile['model_configuration']['branches']['geos_library'], None)

    def test_portable_configuration_keeps_compensated_sums(self):
        from riverfahrplan.native_configuration import model_configuration
        with patch('builtins.sum', return_value=1e16):
            for stage in ('start', 'transfers', 'side_networks', 'branches'):
                self.assertEqual(model_configuration(stage, portable=True)['sum_mode'], 'compensated')

    def test_runtime_configuration_still_binds_and_validates_host(self):
        from riverfahrplan.native_configuration import model_configuration
        # Fakes are restricted to the host-bound contracts; portable generation
        # must not use them, executable plans must still invoke them.
        from types import SimpleNamespace
        from unittest.mock import Mock
        geod = Mock(return_value={'library': '/proj', 'version': 'test', 'a': 1, 'f': 2})
        order = Mock(return_value='checked-order')
        geos = Mock(return_value=('/geos', 'test'))
        with patch.dict(sys.modules, {
            'riverfahrplan.graph_rust': SimpleNamespace(geodesic_runtime_contract=geod),
            'riverfahrplan.main_path_rust': SimpleNamespace(id_order_contract=order),
            'riverfahrplan.passage_polygons': SimpleNamespace(geos_runtime=geos),
        }):
            start = model_configuration('start', river_id='Q123')
            self.assertEqual(start['river_id'], 'Q123')
            self.assertEqual(start['geodesic_runtime']['library'], '/proj')
            self.assertEqual(start['ordering'], 'checked-order')
            self.assertEqual(model_configuration('features')['geos_library'], '/geos')
            self.assertEqual(model_configuration('branches')['geos_library'], '/geos')
            order.side_effect = ValueError('unsupported host')
            with self.assertRaisesRegex(ValueError, 'unsupported host'):
                model_configuration('start')
            self.assertEqual(model_configuration('start', portable=True)['ordering'],
                             'cpython_64_networkx_filtered_v1')
        self.assertTrue(geod.called)
        self.assertTrue(geos.called)

    def test_identity_mappings_and_invalid_stage(self):
        from riverfahrplan.native_configuration import model_configuration
        expected = [{'way_id': 7, 'river_id': 'Q7'}, {'way_id': 2, 'river_id': 'W2'}]
        for stage in ('connections', 'finalize'):
            self.assertEqual(model_configuration(stage, way_river_ids={7: 'Q7', 2: 'W2'},
                                                 portable=True)['way_river_ids'], expected)
        with self.assertRaisesRegex(ValueError, 'unknown native model stage'):
            model_configuration('invalid', portable=True)


if __name__ == '__main__':
    unittest.main()
