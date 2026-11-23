"""Public retained model APIs and opt-in pipeline integration."""
from copy import deepcopy
import json
import pytest
import native_test_api as hydrology
import native_test_api as graph
import native_test_api as qa
from riverfahrplan.native_model import build_native_river_model, read_native_river_model
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference

@pytest.mark.parametrize('name,filename,identity,old', reference.CASES)
def test_public_direct_pbf_entry(name, filename, identity, old, worker, osmium, tmp_path, monkeypatch):
    from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
    source = pbf_fixtures.make_pbf(reference.load_case(filename, old).to_overpass_json(), tmp_path / 'input.pbf', osmium)
    loaded = load_pbf_dataset(source, osmium, REGIONAL_FILTER_EXPRESSIONS)
    expected = hydrology.build_river_model(loaded, graph.build_graph(loaded, identity), identity).as_dict()

    def forbidden(*a, **k):
        raise AssertionError('Python dataset/model executed')
    pass
    monkeypatch.setattr('riverfahrplan.osm.OsmDataset', forbidden)
    assert read_native_river_model([source], identity, rust_command=worker, osmium_command=osmium).as_dict() == expected

@pytest.mark.parametrize('seed', range(20))
def test_generated_full_precision_inputs(seed, worker):
    from test_model_side_networks_rust import topology_data
    from riverfahrplan.osm import OsmNode, OsmWay
    import random
    rng = random.Random(seed)
    d = topology_data('empty')
    nodes = [1, 2, 3, *range(10, 16)]
    for n in nodes:
        d.nodes[n] = OsmNode(n, 10 + rng.random() * 0.01, 51 + rng.random() * 0.01)
    edges = [(a, b) for a in nodes for b in nodes if a != b and rng.random() < 0.18]
    for wid, (a, b) in zip(rng.sample(range(1000, 10000), len(edges)), edges):
        d.ways[wid] = OsmWay(wid, [a, b], {'waterway': 'stream', 'name': 'Side'})
    expected = hydrology.build_river_model(d, graph.build_graph(d, 'QMAIN'), 'QMAIN').as_dict()
    assert build_native_river_model(d, 'QMAIN', rust_command=worker).as_dict() == expected

def test_reused_session_cleanup(worker):
    data = reference.load_case('simple_river.json')
    with RustWorkerSession(worker) as s:
        s.put('keep', {'message': 'owned by caller'})
        before = s.stats()
        for _ in range(3):
            assert build_native_river_model(data, 'QTEST', rust_command=s).name == 'Testfluss'
        assert s.stats() == before
        with pytest.raises(ValueError):
            build_native_river_model(data, 'QABSENT', rust_command=s)
        assert s.stats() == before and s.get('keep') == {'message': 'owned by caller'}

@pytest.mark.parametrize('change', ['schema', 'duplicate_node', 'duplicate_way', 'duplicate_relation', 'bad_member', 'bad_node_id', 'non_object', 'extra', 'key_collision', 'limit'])
def test_import_failures_keep_existing_dataset(change, worker):
    d = reference.load_case('simple_river.json')
    with RustWorkerSession(worker, cache_limit_bytes=1024 if change == 'limit' else 256 * 1024 * 1024) as s:
        if change == 'limit':
            with pytest.raises(ValueError, match='limit'):
                s.import_dataset('data', d)
            assert s.stats()['retained_datasets'] == 0
            return
        s.import_dataset('data', d)
        before = s.stats()
        original = s.operation
        packets = []
        s.operation = lambda operation, **kwargs: packets.append(operation)
        s.import_dataset('data', d)
        s.operation = original
        packet = packets[0]
        raw = packet['dataset']
        if change == 'schema':
            raw['schema_version'] = 0
        if change == 'duplicate_node':
            raw['nodes'].append(raw['nodes'][0])
        if change == 'duplicate_way':
            raw['ways'].append(raw['ways'][0])
        if change == 'duplicate_relation':
            raw['relations'].append(raw['relations'][0])
        if change == 'bad_member':
            raw['relations'][0]['members'][0]['ref'] = True
        if change == 'bad_node_id':
            raw['nodes'][0]['id'] = 1.5
        if change == 'non_object':
            packet['dataset'] = []
        if change == 'extra':
            raw['nodes'][0]['extra'] = 0
        if change == 'key_collision':
            s.put('value', {})
            packet['key'] = 'value'
            before = s.stats()
        with pytest.raises(ValueError):
            s.operation(packet)
        assert s.stats() == before
        s.dataset_model_start('data', 'QTEST', save_as='proof')

def test_cli_rerenders_existing_model(worker, tmp_path, monkeypatch):
    import sys
    from riverfahrplan import cli
    d = reference.load_case('simple_river.json')
    model = build_native_river_model(d, 'QTEST', rust_command=worker)
    source = tmp_path / 'input.json'
    source.write_text(json.dumps(model.as_dict()))
    outputs = []
    for backend in ('first', 'repeat'):
        path = tmp_path / (backend + '.svg')
        monkeypatch.setattr(sys, 'argv', ['riverfahrplan', '--river-json-input', str(source), '--svg-output', str(path), '--rust-command', str(worker), '--quiet'])
        assert cli.main() == 0
        outputs.append(path.read_bytes())
    assert outputs[0] == outputs[1]
