"""A smaller adapter request must preserve full-source standing-water results."""
from copy import deepcopy
import json

import pytest

from riverfahrplan import connected_waterbodies as water
from riverfahrplan import connected_waterbodies_rust as native
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.osm import OsmNode, OsmWay, OsmRelation
from test_connected_waterbodies_rust import CASES, data, worker


def add_unrelated_objects(dataset):
    for ident in range(10000, 11000):
        dataset.nodes[ident] = OsmNode(ident, 12., 52.)
    for ident, tags in [(900, {'highway': 'path'}),
                        (901, {'natural': 'water', 'water': 'river'}),
                        (902, {'natural': 'water', 'waterway': 'riverbank'})]:
        dataset.ways[ident] = OsmWay(ident, [10000, 10001, 10002, 10003, 10000], tags)
    dataset.ways[903] = OsmWay(903, [10004, 10005], {'natural': 'water', 'water': 'pond'})
    dataset.relations[904] = OsmRelation(904, {'type': 'multipolygon', 'natural': 'water',
                                             'water': 'river'},
                                       [{'type': 'way', 'ref': 901, 'role': 'outer'}])
    dataset.relations[905] = OsmRelation(905, {'waterway': 'stream'},
                                       [{'type': 'way', 'ref': 900, 'role': ''}])


@pytest.mark.parametrize('case', CASES + ['unknown_member_missing_node', 'open_outer',
                                       'string_reference', 'nonfinite_unused_node'])
def test_scoped_request_matches_full_source(case, worker, monkeypatch):
    dataset, ids = data(case)
    add_unrelated_objects(dataset)
    if case == 'unknown_member_missing_node':
        dataset.ways[906] = OsmWay(906, [99999, 10000], {})
        dataset.relations[30] = OsmRelation(30, {'type': 'multipolygon', 'natural': 'water'},
            [{'type': 'way', 'ref': 20, 'role': 'outer'},
             {'type': 'way', 'ref': 906, 'role': 'unknown'}])
    if case in {'open_outer', 'string_reference'}:
        dataset.relations[30] = OsmRelation(30, {'type': 'multipolygon', 'natural': 'water'},
            [{'type': 'way', 'ref': '20', 'role': 'outer'}])
        if case == 'open_outer':
            dataset.ways[20].node_ids = [4, 5, 6]
            dataset.ways[21] = OsmWay(21, [6, 7, 4], {})
            dataset.relations[30].members.append({'type': 'way', 'ref': 21, 'role': 'outer'})
    if case == 'nonfinite_unused_node':
        dataset.nodes[10999].lon = float('nan')
    catalogue = build_catalogue(dataset, ids)
    before = json.dumps(dataset.to_overpass_json(), ensure_ascii=False)
    catalogue_before = deepcopy(catalogue)
    reference = water.prepare_waterbodies_python(dataset, catalogue, ids)
    requests = []
    execute = native._execute

    def capture(request, command, decoder):
        requests.append(deepcopy(request))
        return execute(request, command, decoder)

    monkeypatch.setattr(native, '_execute', capture)
    compact = native.prepare(dataset, catalogue, ids, backend='compare', rust_command=worker,
                             reference=lambda: reference)
    with monkeypatch.context() as patch:
        patch.setattr(native, '_preparation_dataset', lambda source, rivers: source)
        def original_request(request, command, decoder):
            for way in request['ways']:
                way['tags'] = dataset.ways[way['key']].tags
            return capture(request, command, decoder)
        patch.setattr(native, '_execute', original_request)
        full = native.prepare(dataset, catalogue, ids, backend='compare', rust_command=worker,
                              reference=lambda: reference)
    # Compare insertion order and number formatting as well as values.
    assert json.dumps(compact, ensure_ascii=False) == json.dumps(full, ensure_ascii=False)
    assert len(json.dumps(requests[0]).encode()) < len(json.dumps(requests[1]).encode()) / 5
    for field in ('nodes', 'ways', 'relations'):
        full_ids = [obj.get('key', obj['id']) for obj in requests[1][field]]
        compact_ids = [obj.get('key', obj['id']) for obj in requests[0][field]]
        assert compact_ids == [ident for ident in full_ids if ident in set(compact_ids)]
    assert json.dumps(dataset.to_overpass_json(), ensure_ascii=False) == before
    assert catalogue == catalogue_before


def test_main_way_tags_are_not_needed_for_waterbody_provenance(worker, monkeypatch):
    dataset, ids = data('base')
    dataset.ways[10].tags['description'] = 'Unneeded river metadata ' * 1000
    catalogue = build_catalogue(dataset, ids)
    expected = water.prepare_waterbodies_python(dataset, catalogue, ids)
    execute = native._execute

    def check(request, command, decoder):
        ways = {way['key']: way for way in request['ways']}
        assert ways[10]['tags'] == {}
        assert list(ways[20]['tags']) == list(dataset.ways[20].tags)
        assert ways[20]['tags'] == dataset.ways[20].tags
        return execute(request, command, decoder)

    monkeypatch.setattr(native, '_execute', check)
    native.prepare(dataset, catalogue, ids, backend='compare', rust_command=worker,
                   reference=lambda: expected)
    assert dataset.ways[10].tags['description'] == 'Unneeded river metadata ' * 1000


def test_no_selected_geometry_needs_no_dataset_scan():
    class UnreadableDataset:
        def __getattr__(self, name):
            raise AssertionError(f'unneeded source access: {name}')

    scoped = native._preparation_dataset(UnreadableDataset(), [])
    assert scoped.to_overpass_json() == {'elements': []}


@pytest.mark.parametrize('case', ['base', 'relation', 'shared_tangent'])
def test_complete_native_site_keeps_public_bytes(case, worker, monkeypatch, tmp_path):
    from riverfahrplan.regional import build_regional_site
    from riverfahrplan.resources import default_web_dir

    dataset, ids = data(case)
    add_unrelated_objects(dataset)
    outputs = []
    execute = native._execute
    for mode in ('compact', 'full'):
        root = tmp_path / mode
        with monkeypatch.context() as patch:
            if mode == 'full':
                patch.setattr(native, '_preparation_dataset', lambda source, rivers: source)
                def original_request(request, command, decoder):
                    if request.get('mode') == 'prepare':
                        for way in request['ways']:
                            way['tags'] = dataset.ways[way['key']].tags
                    return execute(request, command, decoder)
                patch.setattr(native, '_execute', original_request)
            report = build_regional_site(dataset, root, default_web_dir(), wikidata_ids=ids,
                                         model_backend='rust', rust_command=worker)
        assert report['summary']['failed_rivers'] == 0
        outputs.append({str(path.relative_to(root)): path.read_bytes()
                        for path in root.rglob('*') if path.is_file()
                        and not path.name.startswith(('.', 'build-'))})
    assert outputs[0] == outputs[1]
