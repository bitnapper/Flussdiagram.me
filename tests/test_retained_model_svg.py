"""Held batch SVG output uses native model data and the established validators."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import pytest
from riverfahrplan import river_document_rust as document, river_render_plan_rust as planning
import native_test_api as svg
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.native_model import read_retained_native_publication
from test_graph_rust import worker, reference
from test_river_document_rust import complete_model
from test_svg_single_plan import options
from test_retained_model_geojson import retained
from test_native_regional_batch import prepare, job

def native_model_fixture():
    model = complete_model()
    for index, branch in enumerate(model.source_branches):
        branch.way_id = 9000 + index
    return model

def request_for(model, target):
    return dict(schema_version=96, plan_request=planning.packet_options(model, svg.SVG_LAYOUT_PRESETS['compact'], options()), event_tokens=planning.object_tokens(model.events), passage_tokens=planning.object_tokens(model.passages), waterway_link_mode='none', component='document', stylesheet='', stylesheet_reference=None, output_path=str(target))

@pytest.mark.parametrize('failure', ['schema', 'inner_schema', 'owner', 'missing', 'foreign', 'model', 'token_type', 'token_bool', 'token_count', 'token_negative', 'token_range', 'token_alias', 'token_float', 'passage_bool', 'path', 'component', 'extra', 'numeric_id'])
def test_protocol_errors_do_not_write_or_change_handles(failure, worker, tmp_path):
    model = native_model_fixture()
    model.events.append(deepcopy(model.events[0]))
    target = tmp_path / 'river.svg'
    request = request_for(model, target)
    operation = dict(op='model_svg_file', schema_version=96, key='held', river_id=model.wikidata_id, request=request)
    if failure == 'schema':
        operation['schema_version'] = 95
    elif failure == 'inner_schema':
        request['schema_version'] = 95
    elif failure == 'owner':
        operation['river_id'] = 'OTHER'
    elif failure == 'missing':
        operation['key'] = 'missing'
    elif failure == 'foreign':
        operation['key'] = 'caller'
    elif failure == 'model':
        request['plan_request']['model'] = {}
    elif failure == 'token_type':
        request['event_tokens'] = None
    elif failure == 'token_bool':
        request['event_tokens'][0] = True
    elif failure == 'token_count':
        request['event_tokens'] = []
    elif failure == 'token_negative':
        request['event_tokens'][0] = -1
    elif failure == 'token_range':
        request['event_tokens'][0] = 1
    elif failure == 'token_alias':
        request['event_tokens'] = [0, 0, 1]
    elif failure == 'token_float':
        request['event_tokens'][0] = 0.0
    elif failure == 'passage_bool':
        request['passage_tokens'][0] = True
    elif failure == 'path':
        request.pop('output_path')
    elif failure == 'component':
        request['component'] = 'branches'
    elif failure == 'extra':
        request['extra'] = None
    with RustWorkerSession(worker) as session:
        stored = retained(model)
        if failure == 'numeric_id':
            stored['model']['events'][0]['osm_id'] = 1.5
        session.put('held', stored)
        session.put('caller', {'keep': True})
        before = session.stats()
        with pytest.raises(ValueError):
            session.operation(operation)
        assert session.stats() == before and session.get('caller') == {'keep': True}
    assert not target.exists()

def test_held_svg_requires_caller_owned_session(worker, tmp_path):
    with pytest.raises(ValueError, match='caller-owned'):
        svg.render_svg(complete_model(), tmp_path / 'river.svg', backend='rust', rust_command=worker, retained_model_key='held')

def test_held_svg_file_limit_keeps_session_and_target(worker, tmp_path):
    from riverfahrplan.model import RiverModel
    model = RiverModel('Q1', 'Test', 1, 2, 4.0, [])
    style = tmp_path / 'large.css'
    style.write_text('/*' + 'x' * 100000 + '*/')
    target = tmp_path / 'river.svg'
    target.write_bytes(b'previous')
    with RustWorkerSession(worker, response_limit_bytes=65536) as session:
        session.put('held', retained(model))
        before = session.stats()
        with pytest.raises(ValueError, match='SVG file byte limit'):
            svg.render_svg(model, target, backend='rust', rust_command=session, stylesheet_path=style, retained_model_key='held')
        assert session.stats() == before and session.get('held') == retained(model)
    assert target.read_bytes() == b'previous' and (not list(tmp_path.glob('.riverfahrplan-*')))
