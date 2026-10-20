"""Held batch SVG output uses native model data and the established validators."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import pytest
from riverfahrplan import svg_renderer as svg, river_document_rust as document, river_render_plan_rust as planning
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.native_model import read_retained_native_publication
from test_graph_rust import worker, reference
from test_river_document_rust import complete_model
from test_svg_single_plan import options
from test_retained_model_geojson import retained
from test_native_regional_batch import prepare, job


def native_model_fixture():
    model = complete_model()
    for index, branch in enumerate(model.source_branches): branch.way_id = 9000 + index
    return model


@pytest.mark.parametrize('case', ['full', 'oxbow', 'aliases', 'fallback', 'way_fallback'])
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_held_svg_matches_free_and_python_without_model_packet(case, preset, scale, worker, monkeypatch, tmp_path):
    model = native_model_fixture()
    if case == 'oxbow':
        model.passages.append(replace(model.passages[0], kind='oxbow'))
        model.mouth_receiver = replace(model.mouth_receiver, kind='oxbow')
        model.source_waterbody = replace(model.source_waterbody, kind='oxbow')
    elif case == 'aliases':
        model.events.extend([model.events[0], model.events[0]])
        model.passages.extend([model.passages[0], model.passages[0]])
    elif case == 'fallback': model.wikidata_id = 'R901'
    elif case == 'way_fallback': model.wikidata_id = 'W901'
    opts = dict(options(scale), layout_preset=preset, waterway_link_mode='host')
    expected = tmp_path/'free.svg'; target = tmp_path/'held.svg'
    with RustWorkerSession(worker) as session:
        session.put('held', retained(model)); before = session.stats()
        svg.render_svg(model, expected, backend='compare', rust_command=session, **opts)
        def forbidden(*args, **kwargs): raise AssertionError('held SVG packaged the complete model')
        monkeypatch.setattr(document, 'packet', forbidden); monkeypatch.setattr(planning, 'packet', forbidden)
        original = session.model_svg_file; requests = []
        def measured(key, identity, request):
            requests.append(deepcopy(request)); return original(key, identity, request)
        monkeypatch.setattr(session, 'model_svg_file', measured)
        svg.render_svg(model, target, backend='compare', rust_command=session, retained_model_key='held', **opts)
        assert target.read_bytes() == expected.read_bytes() and session.stats() == before
        assert session.get('held') == retained(model)
        assert len(requests) == 1 and 'model' not in requests[0]['plan_request']
        assert requests[0]['schema_version'] == 121
        assert 'y_queries' not in requests[0]['plan_request']
        assert not list(tmp_path.glob('.riverfahrplan-*'))


@pytest.mark.parametrize('case', reference.CASES)
@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_native_batch_svg_matches_free_output(case, preset, worker, tmp_path):
    name, filename, identity, old = case
    with RustWorkerSession(worker) as session:
        prepare(session, reference.load_case(filename, old))
        row = session.dataset_regional_model_batch('region', [job(identity)], include_graph=True, workers=2)['jobs'][0]
        assert row['status'] == 'ok'
        _, model = read_retained_native_publication(session, 'result', identity); before = session.stats()
        free = tmp_path/'free.svg'; held = tmp_path/'held.svg'
        svg.render_svg(model, free, backend='compare', rust_command=session, layout_preset=preset, debug=True)
        svg.render_svg(model, held, backend='compare', rust_command=session, layout_preset=preset, debug=True,
                       retained_model_key='result')
        assert held.read_bytes() == free.read_bytes() and session.stats() == before


def request_for(model, target):
    return dict(schema_version=96, plan_request=planning.packet_options(model, svg.SVG_LAYOUT_PRESETS['compact'], options()),
                event_tokens=planning.object_tokens(model.events), passage_tokens=planning.object_tokens(model.passages),
                waterway_link_mode='none', component='document', stylesheet='', stylesheet_reference=None, output_path=str(target))


@pytest.mark.parametrize('failure', ['schema', 'inner_schema', 'owner', 'missing', 'foreign', 'model',
                                    'token_type', 'token_bool', 'token_count', 'token_negative', 'token_range', 'token_alias',
                                    'token_float', 'passage_bool', 'path', 'component', 'extra', 'numeric_id'])
def test_protocol_errors_do_not_write_or_change_handles(failure, worker, tmp_path):
    model = native_model_fixture(); model.events.append(deepcopy(model.events[0])); target = tmp_path/'river.svg'
    request = request_for(model, target)
    operation = dict(op='model_svg_file', schema_version=96, key='held', river_id=model.wikidata_id, request=request)
    if failure == 'schema': operation['schema_version'] = 95
    elif failure == 'inner_schema': request['schema_version'] = 95
    elif failure == 'owner': operation['river_id'] = 'OTHER'
    elif failure == 'missing': operation['key'] = 'missing'
    elif failure == 'foreign': operation['key'] = 'caller'
    elif failure == 'model': request['plan_request']['model'] = {}
    elif failure == 'token_type': request['event_tokens'] = None
    elif failure == 'token_bool': request['event_tokens'][0] = True
    elif failure == 'token_count': request['event_tokens'] = []
    elif failure == 'token_negative': request['event_tokens'][0] = -1
    elif failure == 'token_range': request['event_tokens'][0] = 1
    elif failure == 'token_alias': request['event_tokens'] = [0, 0, 1]
    elif failure == 'token_float': request['event_tokens'][0] = 0.0
    elif failure == 'passage_bool': request['passage_tokens'][0] = True
    elif failure == 'path': request.pop('output_path')
    elif failure == 'component': request['component'] = 'branches'
    elif failure == 'extra': request['extra'] = None
    with RustWorkerSession(worker) as session:
        stored = retained(model)
        if failure == 'numeric_id': stored['model']['events'][0]['osm_id'] = 1.5
        session.put('held', stored); session.put('caller', {'keep': True}); before = session.stats()
        with pytest.raises(ValueError): session.operation(operation)
        assert session.stats() == before and session.get('caller') == {'keep': True}
    assert not target.exists()


@pytest.mark.parametrize('failure', ['schema', 'owner', 'path', 'length', 'plan', 'file', 'compare'])
def test_invalid_held_output_keeps_target_and_cleans_staging(failure, worker, monkeypatch, tmp_path):
    model = native_model_fixture(); target = tmp_path/'river.svg'; target.write_bytes(b'previous')
    with RustWorkerSession(worker) as session:
        session.put('held', retained(model)); before = session.stats(); original = session.model_svg_file
        def corrupted(key, identity, request):
            value = original(key, identity, request)
            if failure == 'schema': value['schema_version'] = 95
            elif failure == 'owner': value['river_id'] = 'OTHER'
            elif failure == 'path': value['output_path'] = str(target)
            elif failure == 'length': value['bytes'] += 1
            elif failure == 'plan': value['plan']['width'] = -1
            else:
                path = Path(request['output_path'])
                data = b'<svg>' if failure == 'file' else path.read_bytes().replace(b'id="background"', b'id="background" ', 1)
                path.write_bytes(data); value['bytes'] = len(data)
            return value
        monkeypatch.setattr(session, 'model_svg_file', corrupted)
        with pytest.raises(ValueError):
            svg.render_svg(model, target, backend='compare', rust_command=session, retained_model_key='held')
        assert session.stats() == before
    assert target.read_bytes() == b'previous' and not list(tmp_path.glob('.riverfahrplan-*'))


def test_held_svg_requires_caller_owned_session(worker, tmp_path):
    with pytest.raises(ValueError, match='caller-owned'):
        svg.render_svg(complete_model(), tmp_path/'river.svg', backend='rust', rust_command=worker, retained_model_key='held')


def test_held_svg_file_limit_keeps_session_and_target(worker, tmp_path):
    from riverfahrplan.model import RiverModel
    model = RiverModel('Q1', 'Test', 1, 2, 4., [])
    style = tmp_path/'large.css'; style.write_text('/*'+'x'*100000+'*/')
    target = tmp_path/'river.svg'; target.write_bytes(b'previous')
    with RustWorkerSession(worker, response_limit_bytes=65536) as session:
        session.put('held', retained(model)); before = session.stats()
        with pytest.raises(ValueError, match='SVG file byte limit'):
            svg.render_svg(model, target, backend='rust', rust_command=session, stylesheet_path=style,
                           retained_model_key='held')
        assert session.stats() == before and session.get('held') == retained(model)
    assert target.read_bytes() == b'previous' and not list(tmp_path.glob('.riverfahrplan-*'))


def test_large_synthetic_ids_survive_lossless_decimal_string_storage(worker, tmp_path):
    model = complete_model(); stored = retained(model)
    for branch in stored['model']['source_branches']: branch['way_id'] = str(branch['way_id'])
    with RustWorkerSession(worker) as session:
        session.put('held', stored); before = session.stats()
        free = tmp_path/'free.svg'; held = tmp_path/'held.svg'
        svg.render_svg(model, free, backend='compare', rust_command=session, layout_preset='metro')
        svg.render_svg(model, held, backend='compare', rust_command=session, layout_preset='metro', retained_model_key='held')
        assert held.read_bytes() == free.read_bytes() and session.stats() == before
