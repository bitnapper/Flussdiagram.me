"""Native retained SVG queries keep independent validation without model copies."""
from copy import deepcopy
from dataclasses import asdict
import math
import pytest
from riverfahrplan import river_render_plan_rust as planning
import native_test_api as svg
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker
from test_retained_model_svg import native_model_fixture, request_for
from test_retained_model_geojson import retained

def reference_queries(model):
    values = {0.0, float(model.main_length_km)}

    def visit(value, distance=False):
        if isinstance(value, dict):
            for key, item in value.items():
                visit(item, 'km' in key or 'sections' in key)
        elif isinstance(value, (list, tuple)):
            for item in value:
                visit(item, distance)
        elif type(value) in (int, float) and (distance or type(value) is float):
            assert math.isfinite(value)
            values.add(float(value))
    data = asdict(model)
    data['metadata'] = {'underground_main_sections': model.metadata.get('underground_main_sections', [])}
    visit(data)
    return sorted(values)

def test_reference_walk_ignores_metadata_and_does_not_copy_model(monkeypatch):
    model = native_model_fixture()
    model.metadata.update(ignored={'km': float('nan')}, underground_main_sections=[[1, 2.75]])
    model.branches[0].connections.append({'km': 7, 'node_id': 12345})
    expected = reference_queries(model)

    def forbidden(*args, **kwargs):
        raise AssertionError('copied complete model')
    monkeypatch.setattr(planning, 'asdict', forbidden)
    assert planning.queries(model) == expected

def test_retained_render_does_not_copy_model_or_send_queries(worker, monkeypatch, tmp_path):
    model = native_model_fixture()

    def forbidden(*args, **kwargs):
        raise AssertionError('copied model or prepared queries in Python')
    monkeypatch.setattr(planning, 'asdict', forbidden)
    monkeypatch.setattr(planning, 'packet_options', forbidden)
    with RustWorkerSession(worker) as session:
        session.put('held', retained(model))
        before = session.stats()
        svg.render_svg(model, tmp_path / 'native.svg', backend='rust', rust_command=session, retained_model_key='held', layout_preset='metro')
        assert session.stats() == before
    assert (tmp_path / 'native.svg').read_bytes().endswith(b'</svg>')

@pytest.mark.parametrize('preset', ['compact', 'wide', 'metro'])
def test_native_queries_equal_legacy_and_preserve_owner(preset, worker, tmp_path):
    model = native_model_fixture()
    model.metadata['ignored'] = {'km': 123456.5}
    model.metadata['underground_main_sections'] = [[1, 2.75]]
    model.branches[0].connections.append({'km': 7, 'node_id': 12345, 'role': 'tributary'})
    legacy = request_for(model, tmp_path / 'legacy.svg')
    legacy['plan_request']['layout'] = asdict(svg.SVG_LAYOUT_PRESETS[preset])
    native = deepcopy(legacy)
    native.update(schema_version=121, output_path=str(tmp_path / 'native.svg'))
    native['plan_request'].pop('y_queries')
    with RustWorkerSession(worker) as session:
        session.put('held', retained(model))
        before = session.stats()
        old = session.model_svg_file('held', model.wikidata_id, legacy)
        new = session.model_svg_file('held', model.wikidata_id, native)
        assert new['schema_version'] == 121 and old['schema_version'] == 96
        assert new['plan'] == old['plan']
        assert (tmp_path / 'native.svg').read_bytes() == (tmp_path / 'legacy.svg').read_bytes()
        assert session.stats() == before and session.get('held') == retained(model)

@pytest.mark.parametrize('failure', ['queries', 'outer_schema', 'inner_schema', 'model', 'length'])
def test_invalid_native_query_contract_does_not_write(failure, worker, tmp_path):
    model = native_model_fixture()
    stored = retained(model)
    target = tmp_path / 'invalid.svg'
    request = request_for(model, target)
    request['schema_version'] = 121
    request['plan_request'].pop('y_queries')
    operation = dict(op='model_svg_file', schema_version=121, key='held', river_id=model.wikidata_id, request=request)
    if failure == 'queries':
        request['plan_request']['y_queries'] = []
    elif failure == 'outer_schema':
        operation['schema_version'] = 96
    elif failure == 'inner_schema':
        request['schema_version'] = 96
    elif failure == 'model':
        request['plan_request']['model'] = {}
    elif failure == 'length':
        stored['model']['main_length_km'] = 'bad'
    with RustWorkerSession(worker) as session:
        session.put('held', stored)
        before = session.stats()
        with pytest.raises(ValueError):
            session.operation(operation)
        assert session.stats() == before and session.get('held') == stored
    assert not target.exists()
