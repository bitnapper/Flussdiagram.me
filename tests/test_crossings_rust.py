"""Crossing semantics, exact decimal rounding and complete model parity."""
import importlib.util
import json
from pathlib import Path
import random
import subprocess

import pytest

from native_pbf_helpers import read_pbf_graph_rust
from riverfahrplan.crossings import find_crossings, find_crossings_python
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay

spec = importlib.util.spec_from_file_location('crossing_fixtures', Path(__file__).with_name('test_graph_rust.py'))
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
worker = fixtures.worker
osmium = fixtures.osmium
reference = fixtures.reference


def synthetic():
    data = OsmDataset()
    for id, lon, lat in [(1, 10., 50.), (2, 10., 50.01), (3, 10., 50.02),
                         (4, 9.99, 50.005), (5, 10.01, 50.005),
                         (6, 9.99, 50.015), (7, 10.01, 50.015)]:
        data.nodes[id] = OsmNode(id, lon, lat, {})
    data.ways[10] = OsmWay(10, [1, 2, 3], {'waterway': 'river', 'wikidata': 'QTEST'})
    data.ways[21] = OsmWay(21, [6, 7, 4, 5], {'bridge': 'yes', 'highway': '', 'name': 'Brücke 🦦'})
    data.ways[20] = OsmWay(20, [4, 5], {'bridge': 'aqueduct'})
    return data, [1, 2, 3], {1: 0., 2: 1112., 3: 2224.}, {10}


@pytest.mark.parametrize('tags', [
    {}, {'bridge': ''}, {'bridge': 'no', 'highway': 'road'},
    {'bridge': 'NO', 'highway': ''}, {'bridge': '0', 'railway': ''},
    {'bridge': 'yes'}, {'bridge': 'yes', 'waterway': ''},
    {'bridge': 'yes', 'waterway': 'stream'}, {'bridge': 'aqueduct'},
    {'bridge': 'yes', 'highway': 'road', 'tunnel': '\u2003CuLvErT\u0085'},
    {'bridge': 'yes', 'railway': 'rail', 'tunnel': 'yes'},
])
def test_tag_contract_and_dataset_order(tags, worker):
    data, path, distances, main = synthetic()
    data.ways[21].tags = tags
    expected = find_crossings_python(data, path, distances, main)
    assert find_crossings(data, path, distances, main, backend='rust', rust_command=worker) == expected
    assert find_crossings(data, path, distances, main, backend='compare', rust_command=worker) == expected


@pytest.mark.parametrize('change', ['missing_crossing', 'missing_stem', 'shared', 'endpoint',
                                   'parallel', 'collapsed', 'main_way', 'reverse_path', 'empty_path'])
def test_geometry_and_multiple_hits(change, worker):
    data, path, distances, main = synthetic()
    if change == 'missing_crossing': del data.nodes[4]
    if change == 'missing_stem': del data.nodes[2]
    if change == 'shared': data.ways[21].node_ids = [4, 2]
    if change == 'endpoint': data.nodes[4].lat = data.nodes[5].lat = 50.
    if change == 'parallel': data.nodes[4].lon = data.nodes[5].lon = 10.01
    if change == 'collapsed': data.nodes[5].lon = data.nodes[4].lon
    if change == 'main_way': main.add(21)
    if change == 'reverse_path': path.reverse(); distances = {3: 0., 2: 1112., 1: 2224.}
    if change == 'empty_path': path = []
    expected = find_crossings_python(data, path, distances, main)
    assert find_crossings(data, path, distances, main, backend='compare', rust_command=worker) == expected
    assert len({e.osm_id for e in expected}) == len(expected)


def test_random_global_intersections_and_rounding(worker):
    rng = random.Random(3409489)
    data, path, distances, main = synthetic()
    # One request exercises many locations and values near decimal rounding edges.
    for i in range(250):
        a, b, c, d = [1000 + 4*i + n for n in range(4)]
        lon, lat = rng.uniform(-170, 170), rng.uniform(-80, 80)
        delta = rng.uniform(0.0001, 0.01)
        fraction = rng.uniform(0.000001, 0.999999)
        for id, x, y in [(a, lon, lat), (b, lon, lat+delta),
                         (c, lon-delta, lat+delta*fraction), (d, lon+delta, lat+delta*fraction)]:
            data.nodes[id] = OsmNode(id, x, y, {})
        path.extend([a, b])
        distances[a] = rng.uniform(0, 1000000); distances[b] = distances[a]+1000
        data.ways[1000+i] = OsmWay(1000+i, [c, d], {'bridge': 'yes', 'highway': 'road'})
    assert find_crossings(data, path, distances, main, backend='compare', rust_command=worker) == find_crossings_python(data, path, distances, main)


@pytest.mark.parametrize('name,filename,river_id,old', reference.CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_complete_model_parity(name, filename, river_id, old, backend, worker):
    data = reference.load_case(filename, old)
    if name == 'equal_paths': del data.ways[13]
    actual = reference.snapshot(data, river_id, backend=backend, path_backend=backend, stem_backend=backend,
                                events_backend=backend, projection_backend=backend, crossings_backend=backend,
                                rust_command=worker)
    baseline = json.loads((fixtures.ROOT / 'tests/fixtures/graph_reference.json').read_text())
    assert reference.differences(baseline['cases'][name]['output'], actual) == []


def test_actual_pbf_crossing_model(tmp_path, worker, osmium):
    from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
    from riverfahrplan.hydrology import build_river_model
    data, _, _, _ = synthetic()
    elements = [{'type': 'node', 'id': n.osm_id, 'lon': n.lon, 'lat': n.lat} for n in data.nodes.values()]
    elements += [{'type': 'way', 'id': w.osm_id, 'nodes': w.node_ids, 'tags': w.tags} for w in data.ways.values()]
    pbf = tmp_path / 'crossings.pbf'
    fixtures.pbf_fixtures.make_pbf({'elements': elements}, pbf, osmium)
    loaded = load_pbf_dataset(pbf, osmium_command=osmium, expressions=REGIONAL_FILTER_EXPRESSIONS)
    result = fixtures.build_graph(loaded, 'QTEST')
    expected = build_river_model(loaded, result, 'QTEST').as_dict()
    native_result = read_pbf_graph_rust([pbf], 'QTEST', command=worker, osmium_command=osmium, filters=REGIONAL_FILTER_EXPRESSIONS)
    fixtures.assert_graph_equivalent(result, native_result)
    actual = build_river_model(loaded, native_result, 'QTEST', path_backend='compare',
                               stem_backend='compare', events_backend='compare', projection_backend='compare',
                               crossings_backend='compare', rust_command=worker).as_dict()
    assert actual == expected
    assert any(e['kind'] == 'bridge' for e in actual['events'])


@pytest.mark.parametrize('payload', [
    {}, {'schema_version': 99, 'nodes': [], 'ways': [], 'segments': [], 'main_way_ids': []},
    {'schema_version': 14, 'nodes': [], 'ways': [], 'segments': [], 'main_way_ids': [], 'extra': True},
    {'schema_version': 14, 'nodes': [], 'ways': [], 'segments': [{'nodes': [1, 2], 'length_m': 1, 'start_distance_m': 0}], 'main_way_ids': []},
])
def test_worker_rejects_invalid_contract(payload, worker):
    result = subprocess.run([worker, '--crossings'], input=json.dumps(payload), text=True, capture_output=True)
    assert result.returncode != 0
    assert result.stdout == ''
    assert result.stderr


def test_python_fallback_and_invalid_selector():
    data, path, distances, main = synthetic()
    assert find_crossings(data, path, distances, main, rust_command='missing') == find_crossings_python(data, path, distances, main)
    with pytest.raises(ValueError, match='backend'):
        find_crossings(data, path, distances, main, backend='invalid')


def test_rust_does_not_call_python_intersection_or_reference(monkeypatch, worker):
    from riverfahrplan import crossings
    data, path, distances, main = synthetic()
    expected = find_crossings_python(data, path, distances, main)
    def blocked(*args, **kwargs): raise AssertionError('Python crossing detection called')
    monkeypatch.setattr(crossings, '_intersection', blocked)
    monkeypatch.setattr(crossings, 'find_crossings_python', blocked)
    assert find_crossings(data, path, distances, main, backend='rust', rust_command=worker) == expected


@pytest.mark.parametrize('value', [0.000005, 0.000015, 1.234565, 2.675005, -0.000005, 1000000.123455])
def test_decimal_rounding_parity(value, monkeypatch, worker):
    from riverfahrplan import crossings
    data, path, distances, main = synthetic()
    class ZeroGeodesic:
        @staticmethod
        def inv(*args): return (0, 0, 0)
    monkeypatch.setattr(crossings, 'GEOD', ZeroGeodesic())
    # Isolate decimal rounding with explicit zero lengths in the supported
    # legacy protocol; modern raw requests calculate real WGS84 lengths.
    from riverfahrplan import graph_rust
    original_run = graph_rust._run
    def zero_length_probe(command, mode, request, timeout, **kw):
        request['schema_version'] = 14
        request.pop('geodesic_runtime')
        for segment in request['segments']:
            segment['length_m'] = 0.
        return original_run(command, mode, request, timeout, **kw)
    monkeypatch.setattr(graph_rust, '_run', zero_length_probe)
    distances = {n: value*1000 for n in path}
    assert find_crossings(data, path, distances, main, backend='compare', rust_command=worker) == find_crossings_python(data, path, distances, main)


@pytest.mark.parametrize('change', ['schema', 'bool_id', 'unknown_id', 'duplicate', 'order', 'nan',
                                   'precision', 'label', 'kind', 'extra'])
def test_adapter_rejects_corrupt_responses(change, monkeypatch):
    from riverfahrplan import graph_rust
    data, path, distances, main = synthetic()
    items = [{'osm_id': e.osm_id, 'km': e.km, 'kind': e.kind, 'label': e.label}
             for e in find_crossings_python(data, path, distances, main)]
    payload = {'schema_version': 1, 'events': items}
    if change == 'schema': payload['schema_version'] = True
    if change == 'bool_id': items[0]['osm_id'] = True
    if change == 'unknown_id': items[0]['osm_id'] = 999
    if change == 'duplicate': items.append(items[0])
    if change == 'order': items.reverse()
    if change == 'nan': items[0]['km'] = float('nan')
    if change == 'precision': items[0]['km'] = 1.123456
    if change == 'label': items[0]['label'] = 'incorrect'
    if change == 'kind': items[0]['kind'] = 'unknown'
    if change == 'extra': items[0]['unexpected'] = True
    def run(*args, decoder=None, **kwargs): return decoder(payload)
    monkeypatch.setattr(graph_rust, '_run', run)
    with pytest.raises(ValueError, match='invalid'):
        find_crossings(data, path, distances, main, backend='rust', rust_command='mock')
