"""Full serial regional output, cache contracts and retained-source ownership."""
from copy import deepcopy
import json
import pytest
from flussdiagramme import native_publication
from flussdiagramme.native_model import native_model_result
from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from flussdiagramme.resources import default_web_dir
from flussdiagramme.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference

def data():
    result = reference.load_case('simple_river.json')
    second = deepcopy(result.to_overpass_json())
    for item in second['elements']:
        item['id'] += 100000
        if item['type'] == 'node':
            item['lon'] += .1
        if 'nodes' in item:
            item['nodes'] = [node + 100000 for node in item['nodes']]
        for member in item.get('members', []):
            member['ref'] = int(member['ref']) + 100000
        if item.get('tags', {}).get('wikidata') == 'QTEST':
            item['tags']['wikidata'] = 'QOTHER'
    result.merge_json(second)
    return result

def boundary():
    result = OsmDataset()
    for oid, lon, lat in [(1, -180, -89), (2, 180, -89), (3, 180, 89), (4, -180, 89)]:
        result.nodes[oid] = OsmNode(oid, lon, lat)
    result.ways[50] = OsmWay(50, [1, 2, 3, 4, 1], {})
    result.relations[60] = OsmRelation(60, {'type': 'boundary', 'boundary': 'administrative', 'admin_level': '8', 'name': 'Testgebiet'}, [{'type': 'way', 'ref': 50, 'role': 'outer'}])
    return result

def artifacts(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*')
            if p.is_file() and (p.name in {'river.json', 'manifest.json', 'catalogue.geojson'}
                               or p.suffix in {'.svg', '.geojson'})}

def test_retained_model_preserves_source_on_success_and_failure(worker):
    dataset = data()
    with RustWorkerSession(worker) as session:
        session.import_dataset('caller', dataset)
        before = session.stats()
        native_model_result(dataset, 'QTEST', rust_command=session, retained_dataset_key='caller')
        assert session.stats() == before
        with pytest.raises(ValueError):
            native_model_result(dataset, 'QMISSING', rust_command=session, retained_dataset_key='caller')
        assert session.stats() == before
        session.dataset_model_start('caller', 'QTEST', save_as='still-usable')
    with pytest.raises(ValueError, match='caller-owned'):
        native_model_result(dataset, 'QTEST', rust_command=worker, retained_dataset_key='caller')
