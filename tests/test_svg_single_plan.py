"""A complete native SVG uses one plan, with both validation boundaries intact."""
from copy import deepcopy
import pytest
from riverfahrplan import svg_renderer as svg, river_document_rust as native
from riverfahrplan import river_render_plan_rust as planning
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker
from test_river_document_rust import complete_model


def options(scale='uniform'):
    return dict(debug=True, embedded=False, legend=True, show_unnamed_tributaries=True,
                show_fish_passes=True, vertical_scale=scale)


@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_one_worker_call_matches_legacy_plan_and_document(preset, scale, worker, monkeypatch, tmp_path):
    model = complete_model(); layout = svg.SVG_LAYOUT_PRESETS[preset]; opts = options(scale)
    css = svg.DEFAULT_STYLESHEET.read_text(encoding='utf-8')
    with RustWorkerSession(worker) as session:
        plan = planning.build(model, layout, opts, session)
        expected = native.render(model, layout, opts, plan, session, mode='host',
                                 stylesheet=css, stylesheet_reference=None)
        before = session.stats(); records = []; exchange = session._exchange
        def measured(operation, timeout):
            records.append(deepcopy(operation))
            return exchange(operation, timeout)
        monkeypatch.setattr(session, '_exchange', measured)
        def forbidden(*args, **kwargs): raise AssertionError('second plan requested')
        monkeypatch.setattr(planning, '_run', forbidden)
        monkeypatch.setattr(svg, '_build_render_plan', forbidden)
        target = tmp_path/'river.svg'
        svg.render_svg(model, target, backend='rust', rust_command=session,
                       layout_preset=preset, waterway_link_mode='host', **opts)
        assert target.read_bytes() == expected.encode('utf-8')
        assert len(records) == 1 and records[0]['mode'] == '--river-svg-document'
        assert records[0]['request']['schema_version'] == 95
        monkeypatch.setattr(session, '_exchange', exchange)
        assert session.stats() == before


@pytest.mark.parametrize('preset', ['compact', 'metro'])
@pytest.mark.parametrize('failure', ['missing', 'type', 'schema', 'width', 'height',
                                    'visibility', 'coordinate', 'fragment', 'extra'])
def test_invalid_returned_plan_preserves_existing_document(preset, failure, worker, monkeypatch, tmp_path):
    model = complete_model(); target = tmp_path/'river.svg'; target.write_bytes(b'previous')
    original = native._run
    def corrupted(command, mode, request, timeout, *, decoder):
        def decode(value):
            value = deepcopy(value)
            if failure == 'missing': value.pop('plan')
            elif failure == 'type': value['plan'] = []
            elif failure == 'schema': value['plan']['schema_version'] = True
            elif failure == 'width': value['plan']['width'] = -1
            elif failure == 'height': value['plan']['height'] += 1
            elif failure == 'visibility': value['plan']['visible_events'] = [999999]
            elif failure == 'coordinate': value['plan']['max_km'] = float('nan')
            elif failure == 'fragment': value['plan']['main_stem_layer'] = ['<script/>']
            elif failure == 'extra': value['plan']['extra'] = None
            return decoder(value)
        return original(command, mode, request, timeout, decoder=decode)
    monkeypatch.setattr(native, '_run', corrupted)
    with pytest.raises(ValueError):
        svg.render_svg(model, target, backend='rust', rust_command=worker, layout_preset=preset)
    assert target.read_bytes() == b'previous'


@pytest.mark.parametrize('schema,component', [(94, 'branches'), (94, 'terminals'), (93, 'document'), (96, 'document')])
def test_combined_schema_rejects_non_document_operations_without_state_changes(schema, component, worker):
    model = complete_model(); layout = svg.SVG_LAYOUT_PRESETS['compact']
    request = dict(schema_version=schema, component=component, waterway_link_mode='none',
                   plan_request=planning.packet(model, layout, options()), stylesheet='', stylesheet_reference=None)
    with RustWorkerSession(worker) as session:
        session.put('caller', {'keep': True}); before = session.stats()
        with pytest.raises(ValueError, match='document options'):
            session.call('--river-svg-document', request)
        assert session.stats() == before and session.get('caller') == {'keep': True}
