"""Both regional SVG variants share the same live batch model."""
import pytest
from riverfahrplan import regional
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker
from test_native_regional_driver import data, build
from test_regional_model_batch import public_files, semantic


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
@pytest.mark.parametrize('workers', [1, 2])
def test_both_svg_variants_use_same_model_until_publication_completes(preset, scale, workers, worker, monkeypatch, tmp_path):
    options = dict(standalone_svg=True, layout_preset=preset, vertical_scale=scale,
                   native_model_batch_size=2, native_model_workers=workers)
    original = regional.render_svg
    def legacy(*args, retained_model_key=None, **kwargs): return original(*args, **kwargs)
    monkeypatch.setattr(regional, 'render_svg', legacy)
    from riverfahrplan.native_regional import RetainedRegionalIndex
    with monkeypatch.context() as patch:
        patch.setattr(RetainedRegionalIndex, '_compact_native_publication', False)
        expected = build(data(), tmp_path/'before', worker, retained=True, **options)
    monkeypatch.setattr(regional, 'render_svg', original)
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': True}); before = session.stats(); events = []
        export, call, drop = session.model_svg_file, session.call, session.drop
        def measured(key, identity, request):
            events.append(('svg', key, request['waterway_link_mode'], identity))
            assert 'model' not in request['plan_request']
            return export(key, identity, request)
        def guarded(mode, *args, **kwargs):
            if mode == '--river-svg-document': raise AssertionError('free SVG model retransmitted')
            return call(mode, *args, **kwargs)
        def dropped(key): events.append(('drop', key)); return drop(key)
        monkeypatch.setattr(session, 'model_svg_file', measured)
        monkeypatch.setattr(session, 'call', guarded)
        monkeypatch.setattr(session, 'drop', dropped)
        actual = build(data(), tmp_path/'after', session, retained=True, **options)
        assert session.stats() == before and session.get('caller') == {'keep': True}
    assert semantic(actual) == semantic(expected)
    assert public_files(tmp_path/'after') == public_files(tmp_path/'before')
    exports = [(i, row) for i, row in enumerate(events) if row[0] == 'svg']
    assert len(exports) == 4
    for identity in ['QOTHER', 'QTEST']:
        rows = [(i, row) for i, row in exports if row[3] == identity]
        assert [r[2] for _, r in rows] == ['host', 'standalone']
        key = rows[0][1][1]; assert rows[1][1][1] == key
        drops = [i for i, r in enumerate(events) if r == ('drop', key)]
        assert len(drops) == 1 and drops[0] > rows[1][0]


def test_standalone_failure_drops_batch_models_and_preserves_caller(worker, monkeypatch, tmp_path):
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': True}); before = session.stats(); export = session.model_svg_file; reached = []
        def failing(key, identity, request):
            reached.append((identity, request['waterway_link_mode']))
            if identity == 'QOTHER' and request['waterway_link_mode'] == 'standalone':
                raise ValueError('deliberate standalone failure')
            return export(key, identity, request)
        monkeypatch.setattr(session, 'model_svg_file', failing)
        result = build(data(), tmp_path/'site', session, retained=True, standalone_svg=True, native_model_batch_size=2)
        assert result['summary']['failed_rivers'] == 1
        assert ('QTEST', 'standalone') in reached and ('QOTHER', 'host') in reached
        assert session.stats() == before and session.get('caller') == {'keep': True}
    assert not list((tmp_path/'site').rglob('.riverfahrplan-*'))


def test_incremental_standalone_cache_hit_does_not_export_or_drop_caller(worker, monkeypatch, tmp_path):
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': True}); before = session.stats()
        options = dict(retained=True, standalone_svg=True, native_model_batch_size=2)
        first = build(data(), tmp_path/'site', session, **options)
        assert first['summary']['newly_rendered_rivers'] == 2
        expected = public_files(tmp_path/'site')
        def forbidden(*args, **kwargs): raise AssertionError('cached SVG exported again')
        monkeypatch.setattr(session, 'model_svg_file', forbidden)
        second = build(data(), tmp_path/'site', session, incremental=True, **options)
        assert second['summary']['reused_rivers'] == 2
        assert public_files(tmp_path/'site') == expected
        assert session.stats() == before and session.get('caller') == {'keep': True}
