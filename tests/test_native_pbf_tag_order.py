"""PBF key-order provenance survives imports, overlaps, subsets and limits."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference

def fixture():
    value = reference.load_case('simple_river.json').to_overpass_json()
    for obj in value['elements']:
        obj['tags'] = {'z-extra': '🦦 Straße', **obj.get('tags', {}), 'a-extra': 'value'}
    return value

def imported(paths, osmium):
    dataset = OsmDataset()
    for path in paths:
        dataset.merge_dataset(load_pbf_dataset(path, osmium, REGIONAL_FILTER_EXPRESSIONS))
    return dataset

def assert_order(actual, expected):
    assert actual.to_overpass_json() == expected.to_overpass_json()
    for name in ('nodes', 'ways', 'relations'):
        for oid, obj in getattr(expected, name).items():
            assert list(getattr(actual, name)[oid].tags.items()) == list(obj.tags.items())

def test_missing_provenance_is_an_explicit_read_only_error(worker, osmium, tmp_path):
    path = pbf_fixtures.make_pbf(fixture(), tmp_path / 'input.pbf', osmium)
    with RustWorkerSession(worker) as session:
        session.import_pbf('source', [path], osmium_command=osmium)
        before = session.stats()
        with pytest.raises(ValueError, match='tag-key order unavailable'):
            session.dataset_records('source', node_ids=[1], preserve_tag_order=True)
        assert session.stats() == before
        assert session.dataset_records('source', node_ids=[1])['elements']
