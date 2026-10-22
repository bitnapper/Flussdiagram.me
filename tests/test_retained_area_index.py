"""Reusable GEOS snapshots, typed ownership, accounting and deterministic cleanup."""
from copy import deepcopy
from pathlib import Path
import pytest
from riverfahrplan.areas import AreaIndex
from riverfahrplan.areas_rust import NativeAreaIndex
from riverfahrplan.worker_session import RustWorkerSession
from test_areas_rust import worker, data, CASES
from riverfahrplan.osm import OsmNode


def threads(session):
    import os
    if not hasattr(session, '_test_host_proc'):
        namespace=os.readlink('/proc/self/ns/pid')
        for root in Path('/proc').iterdir():
            if not root.name.isdigit(): continue
            try:
                if os.readlink(root/'ns/pid') != namespace: continue
                ids=next(line for line in (root/'status').read_text().splitlines() if line.startswith('NSpid:')).split()[1:]
                if int(ids[-1]) == session.process.pid:
                    session._test_host_proc=root;break
            except OSError: pass
        assert hasattr(session, '_test_host_proc')
    return [p for p in (session._test_host_proc/'task').iterdir()
            if (p/'comm').read_text().strip() == 'retained-areas']


@pytest.mark.parametrize('case', CASES)
@pytest.mark.parametrize('backend', ['rust', 'compare'])
def test_reused_snapshot_queries_match_python(case, backend, worker, monkeypatch):
    dataset = data(case); expected = AreaIndex(dataset)
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': True}); before = session.stats(); frames = []; method = session.operation
        def measured(packet, **kwargs): frames.append(deepcopy(packet)); return method(packet, **kwargs)
        monkeypatch.setattr(session, 'operation', measured)
        with AreaIndex(dataset, backend=backend, rust_command=session) as index:
            assert index.request is None and index.areas == expected.areas
            assert session.stats()['retained_area_indices'] == 1 and len(threads(session)) == 1
            for coordinates in [[(-1, .5), (3, .5)], [(-1, 0), (3, 0)], [], [(0, 0)], [(0, 0), (0, 0)]]:
                nodes = {i: OsmNode(i, *p) for i, p in enumerate(coordinates)}
                assert index.intersect(list(nodes), nodes) == expected.intersect(list(nodes), nodes)
            for point in [(0.5, 0.5), (0, 0.5), (1, 1), (3, 3), (None, 1)]:
                assert index.containing_point(*point) == expected.containing_point(*point)
            dataset.nodes.clear(); dataset.ways.clear(); dataset.relations.clear()
            assert index.containing_point(.5, .5) == expected.containing_point(.5, .5)
            held = session.stats(); assert held['retained_area_index_estimated_bytes'] == index.estimated_bytes > 0
        assert session.stats() == before and not threads(session)
        assert session.get('caller') == {'keep': True}
        index.close()
        with pytest.raises(ValueError, match='closed'): index.containing_point(0, 0)
        creates = [p for p in frames if p['op'] == 'area_index']; queries = [p for p in frames if p['op'] == 'area_query']
        assert len(creates) == 1 and len(queries) == 11
        assert set(queries[0]['request']) == {'schema_version', 'mode', 'coordinates'}


@pytest.mark.parametrize('failure', ['schema', 'inner_schema', 'duplicate', 'foreign', 'mode', 'coordinates', 'version', 'node'])
def test_failed_creation_has_no_side_effects(failure, worker):
    # Capture the established raw schema-44 snapshot without spawning another worker.
    import riverfahrplan.areas_rust as module
    from unittest.mock import patch
    with patch.object(module, '_run', side_effect=lambda *a, **kw: kw['decoder']({'schema_version':1,'areas':[]})):
        free = AreaIndex(data('hole'), backend='rust', rust_command='unused')
    value = {**free.request, 'mode': 'index', 'coordinates': []}
    op = {'op':'area_index', 'schema_version':101, 'key':'held', 'request':value}
    if failure == 'schema': op['schema_version'] = 100
    elif failure == 'inner_schema': value['schema_version'] = 43
    elif failure == 'foreign': op['key'] = 'caller'
    elif failure == 'mode': value['mode'] = 'point'
    elif failure == 'coordinates': value['coordinates'] = [[0.,0.]]
    elif failure == 'version': value['geos_version'] = 'bad'
    elif failure == 'node': value['nodes'].append(deepcopy(value['nodes'][0]))
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep':True})
        if failure == 'duplicate': session.area_index('held', value)
        before = session.stats(); live = len(threads(session))
        with pytest.raises(ValueError): session.operation(op)
        assert session.stats() == before and len(threads(session)) == live
        assert session.get('caller') == {'keep':True}


@pytest.mark.parametrize('failure', ['outer', 'inner', 'foreign', 'mode', 'coordinates', 'extra'])
def test_query_errors_keep_index_usable(failure, worker):
    with RustWorkerSession(worker) as session:
        with AreaIndex(data('way'), backend='compare', rust_command=session) as index:
            value={'schema_version':102,'mode':'point','coordinates':[[.5,.5]]}
            op={'op':'area_query','schema_version':102,'key':index._key,'request':value}
            if failure=='outer':op['schema_version']=101
            elif failure=='inner':value['schema_version']=101
            elif failure=='foreign':op['key']='caller'
            elif failure=='mode':value['mode']='unknown'
            elif failure=='coordinates':value['coordinates']=[[0.,0.],[1.,1.]]
            elif failure=='extra':value['nodes']=[]
            before=session.stats()
            with pytest.raises(ValueError):session.operation(op)
            assert session.stats()==before and index.containing_point(.5,.5)


def test_budget_and_typed_key_collisions(worker):
    with RustWorkerSession(worker,cache_limit_bytes=1024*1024) as session:
        session.put('caller',{'keep':True});before=session.stats()
        with pytest.raises(ValueError,match='byte estimate limit'):
            AreaIndex(data('way'),backend='rust',rust_command=session)
        assert session.stats()==before and not threads(session)
    with RustWorkerSession(worker,cache_limit_bytes=4*1024*1024) as session:
        before=session.stats()
        with AreaIndex(data('way'),backend='rust',rust_command=session) as index:
            held=session.stats();key=index._key
            for action in [lambda:session.put(key,{}), lambda:session.import_dataset(key,data('way')),
                           lambda:session.put('large','x'*(3*1024*1024))]:
                with pytest.raises(ValueError):action()
                assert session.stats()==held and index.containing_point(.5,.5)
        assert session.stats()==before


@pytest.mark.parametrize('failure',['schema','owner','bytes','extra','result'])
def test_invalid_creation_ack_cleans_only_owned_key(failure,worker,monkeypatch):
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats();method=session.area_index
        def corrupted(key,request):
            value=method(key,request)
            if failure=='schema':value['schema_version']=True
            elif failure=='owner':value['key']='caller'
            elif failure=='bytes':value['estimated_bytes']=True
            elif failure=='extra':value['extra']=None
            else:value['result']['schema_version']=True
            return value
        monkeypatch.setattr(session,'area_index',corrupted)
        with pytest.raises(ValueError):AreaIndex(data('way'),backend='rust',rust_command=session)
        assert session.stats()==before and not threads(session) and session.get('caller')=={'keep':True}


def test_creation_key_collision_never_drops_caller(worker,monkeypatch):
    import riverfahrplan.areas_rust as module
    class Id:hex='collision'
    monkeypatch.setattr(module,'uuid4',lambda:Id())
    with RustWorkerSession(worker) as session:
        session.put('areas-collision',{'keep':True});before=session.stats()
        with pytest.raises(ValueError):AreaIndex(data('way'),backend='rust',rust_command=session)
        assert session.stats()==before and session.get('areas-collision')=={'keep':True}


def test_regional_failure_releases_area_index(worker,tmp_path,monkeypatch):
    from riverfahrplan import regional,area_file_rust
    from test_native_regional_driver import data as river_data,boundary,build
    def fail(*a,**kw):raise ValueError('injected area failure')
    monkeypatch.setattr(area_file_rust,'enrich_area_file',fail)
    with RustWorkerSession(worker) as session:
        session.put('caller',{'keep':True});before=session.stats()
        with pytest.raises(ValueError,match='injected area failure'):
            build(river_data(),tmp_path/'site',session,retained=True,boundary_dataset=boundary())
        assert session.stats()==before and not threads(session)


@pytest.mark.parametrize('failure',['schema','owner','extra','result'])
def test_invalid_query_ack_preserves_snapshot(failure,worker,monkeypatch):
    with RustWorkerSession(worker) as session:
        before=session.stats()
        with AreaIndex(data('way'),backend='rust',rust_command=session) as index:
            held=session.stats();method=session.area_query
            def corrupted(*args):
                value=method(*args)
                if failure=='schema':value['schema_version']=True
                elif failure=='owner':value['key']='caller'
                elif failure=='extra':value['extra']=None
                else:value['result']['schema_version']=True
                return value
            monkeypatch.setattr(session,'area_query',corrupted)
            with pytest.raises(ValueError):index.containing_point(.5,.5)
            assert session.stats()==held
            monkeypatch.setattr(session,'area_query',method)
            assert index.containing_point(.5,.5)
        assert session.stats()==before and not threads(session)


def test_parallel_model_lanes_respect_held_area_reservation(worker):
    from test_native_regional_batch import prepare,job
    from test_native_regional_driver import data as river_data
    with RustWorkerSession(worker,cache_limit_bytes=16*1024*1024) as session:
        prepare(session,river_data());before=session.stats()
        with AreaIndex(data('way'),backend='rust',rust_command=session):
            held=session.stats()
            batch=session.dataset_regional_model_batch('region',[job('QTEST','a'),job('QOTHER','b')],workers=2)
            rows=batch['jobs'];assert all(r['status']=='ok' for r in rows)
            available=held['retained_json_limit']-sum(held[k] for k in ('retained_json_bytes','retained_dataset_estimated_bytes','retained_regional_index_estimated_bytes','retained_area_index_estimated_bytes'))
            assert sum(r['parallel']['lane_limit_bytes'] for r in rows)==available
            for key in ('a','b'):session.drop(key)
            assert session.stats()==held
        assert session.stats()==before


@pytest.mark.parametrize('selection',[None,'python','rust','compare'])
def test_native_area_backend_selection_and_cleanup(selection,worker,tmp_path):
    from test_native_regional_driver import data as river_data,boundary,build
    options={} if selection is None else {'areas_backend':selection}
    with RustWorkerSession(worker) as session:
        before=session.stats()
        result=build(river_data(),tmp_path/'site',session,retained=True,boundary_dataset=boundary(),**options)
        assert result['backends']['components']['areas']==(selection or 'rust')
        assert session.stats()==before and not threads(session)


def test_area_backend_cli_validation(monkeypatch):
    import sys
    from riverfahrplan import regional
    options=regional.make_parser().parse_args(['--pbf-input','input.pbf','--output','site','--areas-backend','compare'])
    assert options.areas_backend=='compare'
    monkeypatch.setattr(sys,'argv',['regional','--build-engine','python','--pbf-input','missing.pbf','--output','site','--areas-backend','rust'])
    with pytest.raises(SystemExit) as error:regional.main()
    assert error.value.code==2


def test_area_record_field_order_matches_python(worker):
    import json
    dataset=data('sort');expected=AreaIndex(dataset)
    with RustWorkerSession(worker) as session:
        with AreaIndex(dataset,backend='rust',rust_command=session) as index:
            assert json.dumps(index.areas,ensure_ascii=False)==json.dumps(expected.areas,ensure_ascii=False)
            assert json.dumps(index.containing_point(0.5,0.5),ensure_ascii=False)==json.dumps(expected.containing_point(0.5,0.5),ensure_ascii=False)


def test_large_unused_boundary_input_fits_retained_polygon_budget(worker):
    # A large import payload must not reserve 16x its serialized size after
    # construction. Polygon/query results and held ownership stay unchanged.
    dataset = data('hole')
    expected = AreaIndex(dataset)
    with RustWorkerSession(worker, cache_limit_bytes=4 * 1024 * 1024) as session:
        before = session.stats()
        with AreaIndex(dataset, backend='rust', rust_command=session) as clean:
            clean_estimate = clean.estimated_bytes
        dataset.relations[20].tags['source'] = 'unused provenance ' * 40_000
        for ident in range(100, 10_100):
            dataset.nodes[ident] = OsmNode(ident, 40., 40.)
        with AreaIndex(dataset, backend='rust', rust_command=session) as index:
            assert index.estimated_bytes == clean_estimate < 4 * 1024 * 1024
            assert index.areas == expected.areas
            for point in [(.5, .5), (1., 1.), (0., .5), (40., 40.)]:
                assert index.containing_point(*point) == expected.containing_point(*point)
        assert session.stats() == before and not threads(session)
