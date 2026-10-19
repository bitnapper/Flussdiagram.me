"""Prepare from the owned PBF source and release it before global publication."""
from copy import deepcopy
import json
import weakref

import pytest

from riverfahrplan import connected_waterbodies_rust as native
from riverfahrplan import regional
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.resources import default_web_dir
from riverfahrplan.worker_session import RustWorkerSession
from test_connected_waterbodies_rust import data
from test_graph_rust import worker, osmium, pbf_fixtures
from test_native_regional_driver import boundary
from test_retained_area_index import threads


def build(path, root, session, osmium, **options):
    return regional.build_regional_site(None, root, default_web_dir(), wikidata_ids=['Q1'],
        model_backend='native', regional_backend='native', structural_qa_backend='rust',
        native_region_pbf_paths=[path], osmium_command=osmium, jobs=1,
        rust_command=session, **options)


def public_files(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*')
            if p.is_file() and not p.name.startswith(('.', 'build-'))}


@pytest.mark.parametrize('case', ['base', 'relation', 'island', 'split_relation', 'missing_member', 'shared_tangent'])
@pytest.mark.parametrize('batch', [0, 2])
def test_owned_pbf_build_matches_adapter_with_unchanged_source_lifetime(case, batch, worker, osmium, tmp_path, monkeypatch):
    dataset, _ = data(case)
    path = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'source.pbf', osmium)
    prepare = native.prepare
    outputs = []
    for retained in (False, True):
        root = tmp_path / str(retained)
        with RustWorkerSession(worker) as session, monkeypatch.context() as patch:
            session.put('caller', {'keep': True})
            before = session.stats()
            calls = []
            manifest_calls = []
            views = []
            publication_dataset = RetainedRegionalIndex.publication_dataset
            def publication_view(*a, **kw):
                if not retained:
                    kw.pop('provenance_only', None)
                view = publication_dataset(*a, **kw)
                views.append(weakref.ref(view))
                return view
            patch.setattr(RetainedRegionalIndex, 'publication_dataset', publication_view)
            write_manifest = regional.write_manifest
            def manifest(*a, **kw):
                manifest_calls.append(True)
                stats = session.stats()
                assert not stats['retained_datasets'] and not stats['retained_area_indices']
                assert len(views) == 1 and views[0]() is None
                return write_manifest(*a, **kw)
            patch.setattr(regional, 'write_manifest', manifest)
            operation = session.operation
            def record(packet, **kw):
                calls.append(deepcopy(packet))
                if packet['op'] == 'dataset_waterbody_prepare':
                    assert session.stats()['retained_datasets']
                if packet['op'] == 'call' and packet.get('mode') == '--manifest':
                    assert not session.stats()['retained_datasets']
                return operation(packet, **kw)
            patch.setattr(session, 'operation', record)
            if not retained:
                def adapter(*a, **kw):
                    kw.pop('native_dataset_key', None)
                    return prepare(*a, **kw)
                patch.setattr(native, 'prepare', adapter)
            report = build(path, root, session, osmium, native_model_batch_size=batch,
                           native_model_workers=2 if batch else 1)
            assert report['summary']['failed_rivers'] == 0
            assert manifest_calls == [True]
            assert sum(p['op'] == 'dataset_waterbody_prepare' for p in calls) == int(retained)
            assert sum(p['op'] == 'call' and p.get('mode') == '--connected-waterbodies'
                       and p['request'].get('mode') == 'prepare' for p in calls) == int(not retained)
            assert session.stats() == before and not threads(session)
        outputs.append(public_files(root))
    assert outputs[0] == outputs[1]


@pytest.mark.parametrize('backend', ['python', 'compare'])
def test_independent_backend_keeps_original_path(backend, worker, osmium, tmp_path, monkeypatch):
    dataset, _ = data('base')
    path = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'source.pbf', osmium)
    with RustWorkerSession(worker) as session:
        def forbidden(*a, **kw):
            raise AssertionError('retained operation bypassed explicit backend')
        monkeypatch.setattr(session, 'dataset_waterbody_prepare', forbidden)
        report = build(path, tmp_path/'site', session, osmium, connected_waterbodies_backend=backend)
        assert report['summary']['failed_rivers'] == 0
        assert report['connected_waterbodies']['published'] == 1
        assert not session.stats()['retained_datasets']


@pytest.mark.parametrize('backend', ['python', 'compare', 'rust'])
def test_independent_area_adapters_finish_before_view_release(backend, worker, osmium, tmp_path, monkeypatch):
    dataset, _ = data('base')
    path = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'source.pbf', osmium)
    root = tmp_path/'site'
    views = []
    publication_dataset = RetainedRegionalIndex.publication_dataset
    def publication_view(*a, **kw):
        view = publication_dataset(*a, **kw)
        views.append(weakref.ref(view))
        return view
    monkeypatch.setattr(RetainedRegionalIndex, 'publication_dataset', publication_view)
    with RustWorkerSession(worker) as session:
        report = build(path, root, session, osmium, boundary_dataset=boundary(), areas_backend=backend)
        assert report['summary']['failed_rivers'] == 0
        assert report['connected_waterbodies']['published'] == 1
        assert len(views) == 1 and views[0]() is None
        assert not session.stats()['retained_datasets']
    river = json.loads((root/'rivers/Q1/river.json').read_text())
    assert river['metadata']['traversed_areas'][0]['name'] == 'Testgebiet'


@pytest.mark.parametrize('failure', ['request', 'ack', 'publication'])
@pytest.mark.parametrize('areas', [False, True])
def test_preparation_and_publication_failure_release_all_owned_state(failure, areas, worker, osmium, tmp_path, monkeypatch):
    dataset, _ = data('base')
    path = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path/'source.pbf', osmium)
    options = {}
    if areas:
        area_path = pbf_fixtures.make_pbf(boundary().to_overpass_json(), tmp_path/'areas.pbf', osmium)
        options['native_area_pbf_paths'] = [area_path]
    root = tmp_path/'site'
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': True})
        before = session.stats()
        prepare = session.dataset_waterbody_prepare
        def broken(*a, **kw):
            if failure == 'request':
                raise ValueError('waterbody-request-failure')
            value = prepare(*a, **kw)
            value['key'] = 'foreign'
            return value
        if failure in {'request', 'ack'}:
            monkeypatch.setattr(session, 'dataset_waterbody_prepare', broken)
        else:
            def fail(*a, **kw):
                assert not session.stats()['retained_datasets']
                raise ValueError('waterbody-publication-failure')
            monkeypatch.setattr(regional, '_publish_prepared_waterbodies', fail)
        with pytest.raises(ValueError):
            build(path, root, session, osmium, native_model_batch_size=2, **options)
        assert session.stats() == before and not threads(session)
        assert session.get('caller') == {'keep': True}
    assert not (root/'waterbodies').exists()
    assert not list(root.rglob('.riverfahrplan-*'))
