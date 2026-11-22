"""Watercourse/fish-pass surfaces remain distinct throughout model and catalogue (#742)."""
import json
import os

import pytest

from riverfahrplan.connected_waterbodies import prepare_waterbodies_python
from riverfahrplan.connected_waterbodies_rust import prepare
from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.worker_session import RustWorkerSession
from test_fish_pass_areas import dataset


def area_dataset(kind, relation=False, location='middle'):
    data = dataset(location, relation)
    data.ways[100].tags.update(water=kind, name='Testfläche')
    if relation:
        data.relations[200].tags.update(water=kind, name='Testfläche')
    return data


@pytest.mark.parametrize('location', ['middle', 'source', 'mouth', 'contained', 'side'])
@pytest.mark.parametrize('relation', [False, True])
def test_canal_surface_never_becomes_a_standing_water_model(location, relation):
    data = area_dataset('canal', relation, location)
    model = build_river_model(data, build_graph(data, 'Q1'), 'Q1')
    assert model.source_waterbody is None and model.mouth_receiver is None
    assert model.passages == []
    assert not any(event.kind in {'waterbody', 'fish_pass'} for event in model.events)
    assert not any(event.kind in {'waterbody', 'fish_pass'}
                   for branch in model.branches for event in branch.side_events)
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if worker:
        with RustWorkerSession(worker) as session:
            session.import_dataset('data', data)
            session.dataset_model_start('data', 'Q1', save_as='model')
            session.dataset_model_features('data', 'model', save_as='model')
            assert session.get('model', pointer='/source_waterbody') is None
            assert session.get('model', pointer='/mouth_waterbody') is None
            assert session.get('model', pointer='/passages') == []
            assert not any(event['kind'] in {'waterbody', 'fish_pass'}
                           for event in session.get('model', pointer='/projected_events'))
            if location == 'side':
                for stage in ['connections', 'transfers', 'side_networks', 'branches']:
                    getattr(session, 'dataset_model_' + stage)('data', 'model', save_as='model')
                assert not any(event['kind'] in {'waterbody', 'fish_pass'}
                               for branch in session.get('model', pointer='/branches')
                               for event in branch['side_events'])


@pytest.mark.parametrize('kind', ['canal', 'fish_pass', 'lake'])
@pytest.mark.parametrize('relation', [False, True])
def test_catalogue_excludes_special_surfaces_but_keeps_real_lakes(kind, relation):
    data = area_dataset(kind, relation)
    catalogue = dict(type='FeatureCollection', features=[dict(type='Feature', bbox=[0, 0, 0, .003],
        properties=dict(river_id='Q1', wikidata_id='Q1', name='Testfluss', osm_way_ids=[10]),
        geometry=dict(type='LineString', coordinates=[[0, 0], [0, .003]]))])
    expected = prepare_waterbodies_python(data, catalogue, {'Q1'})
    normalized = json.loads(json.dumps(expected))  # JSON transport normalizes coordinate tuples.
    assert len(expected['records']) == int(kind == 'lake')
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if worker:
        assert prepare(data, catalogue, {'Q1'}, backend='compare', rust_command=worker,
                       reference=lambda: expected) == normalized
        # Retained preparation receives the full dataset, including excluded tags;
        # the native classifier must enforce the rule without Python prefiltering.
        with RustWorkerSession(worker) as session:
            session.import_dataset('data', data)
            actual = prepare(data, catalogue, {'Q1'}, backend='rust', rust_command=session,
                             native_dataset_key='data', reference=lambda: expected)
            assert actual == normalized
