"""Input handling must work without loading model-building dependencies."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GUARD = '''
import importlib.abc, json, sys
from pathlib import Path
root, work = map(Path, sys.argv[1:3])
sys.path.insert(0, str(root / 'src'))
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        blocked = ('networkx', 'pyproj', 'shapely', 'requests',
                   'riverfahrplan.graph', 'riverfahrplan.hydrology',
                   'riverfahrplan.pipeline', 'riverfahrplan.svg_renderer')
        if any(fullname == name or fullname.startswith(name + '.') for name in blocked):
            raise AssertionError('unexpected model import: ' + fullname)
sys.meta_path.insert(0, Guard())
'''


class OsmAcquisitionIsolationTests(unittest.TestCase):
    def isolated(self, code):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, '-I', '-S', '-c', GUARD + code,
                                     str(ROOT), directory], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('unexpected model import:', result.stdout + result.stderr)

    def test_local_input_roundtrip(self):
        self.isolated('''
from riverfahrplan.osm_acquisition import load_dataset_file, write_dataset_file
messages = []
source = root / 'tests/fixtures/simple_river.json'
dataset = load_dataset_file(source, progress=messages.append)
output = write_dataset_file(dataset, work / 'nested/osm.json', progress=messages.append)
assert load_dataset_file(output).to_overpass_json() == dataset.to_overpass_json()
assert messages and 'OSM-Rohdaten' in messages[0]
assert 'riverfahrplan.overpass' not in sys.modules
''')

    def test_overpass_expansion_cache_refresh_and_no_cache(self):
        self.isolated('''
from riverfahrplan.osm_acquisition import load_osm_data
payload = json.loads((root / 'tests/fixtures/simple_river.json').read_text())
payload['elements'].append({'type': 'relation', 'id': 901,
    'tags': {'type': 'waterway', 'waterway': 'river', 'destination': 'Another river'},
    'members': [{'type': 'way', 'ref': 300, 'role': 'side_stream'}]})
class Client:
    def __init__(self): self.queries = []
    def query(self, text):
        self.queries.append(text)
        return payload
client = Client()
queries = root / 'src/riverfahrplan/resources/queries'
cache = work / 'cache'
first = load_osm_data('QTEST', queries, cache, client=client)
assert len(client.queries) == 4
assert 'relation(id:901)->.selected' in client.queries[-1]
assert 'relation(id:901)->.transfer_candidates' in client.queries[-1]
assert '{{' not in client.queries[-1]
second = load_osm_data('QTEST', queries, cache, client=client)
assert len(client.queries) == 4
assert first.to_overpass_json() == second.to_overpass_json()
load_osm_data('QTEST', queries, cache, client=client, refresh_cache=True)
assert len(client.queries) == 8
load_osm_data('QTEST', queries, work / 'disabled', client=client, use_cache=False)
assert len(client.queries) == 12 and not (work / 'disabled').exists()
assert 'riverfahrplan.overpass' not in sys.modules
''')

    def test_default_http_client_is_loaded_only_for_download(self):
        self.isolated('''
from types import SimpleNamespace
from riverfahrplan.osm_acquisition import load_osm_data
assert 'riverfahrplan.overpass' not in sys.modules
payload = json.loads((root / 'tests/fixtures/simple_river.json').read_text())
calls = []
def post(endpoint, **kwargs):
    calls.append((endpoint, kwargs))
    return SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)
sys.modules['requests'] = SimpleNamespace(post=post, RequestException=RuntimeError)
result = load_osm_data('QTEST', root / 'src/riverfahrplan/resources/queries', work / 'cache')
assert len(calls) == 3 and 100 in result.ways
assert 'riverfahrplan.overpass' in sys.modules
assert all('data' in kwargs['data'] and kwargs['timeout'] == 210 for _, kwargs in calls)
''')

    def test_selection_preserves_explicit_roles_and_inferred_members(self):
        self.isolated('''
from riverfahrplan.osm import OsmDataset, OsmWay, OsmRelation
from riverfahrplan.waterway_selection import determine_main_way_ids, inferred_main_way_ids
from riverfahrplan.waterway_selection import is_flowing_waterway, untyped_waterway_member
source = OsmDataset()
source.ways = {1: OsmWay(1, [1, 2], {'wikidata': 'Q1', 'waterway': 'river'}),
               2: OsmWay(2, [2, 3], {'wikidata': 'Q1', 'waterway': 'river'}),
               3: OsmWay(3, [3, 4], {})}
source.relations[10] = OsmRelation(10, {'type': 'waterway', 'waterway': 'river', 'wikidata': 'Q1'},
    [{'type': 'way', 'ref': 1, 'role': 'tributary'},
     {'type': 'way', 'ref': 2, 'role': 'main_stream'},
     {'type': 'way', 'ref': 3, 'role': ''}])
assert determine_main_way_ids(source, 'Q1') == {2, 3}
assert inferred_main_way_ids(source, 'Q1') == {3}
source.relations[10].members.append({'type': 'way', 'ref': 1, 'role': 'main_stream'})
assert determine_main_way_ids(source, 'Q1') == {1, 2, 3}
assert is_flowing_waterway({'waterway': 'pressurised'}, is_main=True)
assert not is_flowing_waterway({'waterway': 'pressurised'})
assert not untyped_waterway_member({'highway': 'track'})
source.relations[10].tags.pop('wikidata')
assert determine_main_way_ids(source, 'R10') == {1, 2, 3}
''')

    def test_cli_bad_raw_input_fails_before_loading_pipeline(self):
        self.isolated('''
from riverfahrplan.cli import main
sys.argv = ['riverfahrplan', '--model-backend', 'python', '--osm-input', str(work / 'missing.json'), '--quiet']
assert main() == 1
assert 'riverfahrplan.pipeline' not in sys.modules
''')


if __name__ == '__main__':
    unittest.main()
