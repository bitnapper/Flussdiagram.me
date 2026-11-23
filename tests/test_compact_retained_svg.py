"""Compact SVG publication keeps the complete plan inside the native worker."""
from dataclasses import replace
import hashlib
import math
from pathlib import Path
import re
from types import SimpleNamespace
import pytest
from riverfahrplan import river_document_rust as document
import native_test_api as svg
from riverfahrplan import river_render_plan_rust as planning
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, reference
from test_native_regional_batch import prepare, job
from riverfahrplan.native_model import read_retained_native_publication
from test_retained_model_svg import native_model_fixture, request_for
from test_retained_model_geojson import retained
from test_svg_single_plan import options

@pytest.mark.parametrize('failure', ['schema', 'bool_schema', 'key', 'owner', 'path', 'length', 'bool_bytes', 'hash_format', 'hash', 'width', 'bool_width', 'height', 'nan_height', 'dimension_fields', 'plan', 'xml', 'title', 'viewbox', 'layer', 'coordinate', 'event_handler'])
def test_corrupt_compact_ack_or_file_keeps_target_and_owner(failure, worker, monkeypatch, tmp_path):
    model = native_model_fixture()
    target = tmp_path / 'river.svg'
    target.write_bytes(b'previous')
    with RustWorkerSession(worker) as session:
        session.put('held', retained(model))
        before = session.stats()
        original = session.model_svg_file

        def corrupted(key, identity, request):
            value = original(key, identity, request)
            if failure == 'schema':
                value['schema_version'] = 121
            elif failure == 'bool_schema':
                value['schema_version'] = True
            elif failure == 'key':
                value['key'] = 'other'
            elif failure == 'owner':
                value['river_id'] = 'OTHER'
            elif failure == 'path':
                value['output_path'] = str(target)
            elif failure == 'length':
                value['bytes'] += 1
            elif failure == 'bool_bytes':
                value['bytes'] = True
            elif failure == 'hash_format':
                value['sha256'] = 'X' * 64
            elif failure == 'hash':
                value['sha256'] = '0' * 64
            elif failure == 'width':
                value['dimensions']['width'] = 1
            elif failure == 'bool_width':
                value['dimensions']['width'] = True
            elif failure == 'height':
                value['dimensions']['height'] = 301.5
            elif failure == 'nan_height':
                value['dimensions']['height'] = math.nan
            elif failure == 'dimension_fields':
                value['dimensions']['extra'] = 1
            elif failure == 'plan':
                value['plan'] = {}
            else:
                path = Path(request['output_path'])
                content = path.read_text()
                if failure == 'xml':
                    content = '<svg>'
                elif failure == 'title':
                    content = content.replace('<title id="document-title">', '<title id="document-title">wrong', 1)
                elif failure == 'viewbox':
                    content = content.replace('viewBox="0 0 ', 'viewBox="0 0 1', 1)
                elif failure == 'layer':
                    content = content.replace('id="branch-layer"', 'id="wrong-layer"', 1)
                elif failure == 'coordinate':
                    content = re.sub(' x="[^"]*"', ' x="nan"', content, count=1)
                elif failure == 'event_handler':
                    content = content.replace('<text ', '<text onclick="bad" ', 1)
                data = content.encode()
                path.write_bytes(data)
                value.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
            return value
        monkeypatch.setattr(session, 'model_svg_file', corrupted)
        with pytest.raises(ValueError):
            svg.render_svg(model, target, backend='rust', rust_command=session, retained_model_key='held')
        assert session.stats() == before and session.get('held') == retained(model)
    assert target.read_bytes() == b'previous' and (not list(tmp_path.glob('.riverfahrplan-*')))

def test_compact_file_validator_needs_no_model_event_or_branch_fields(worker, tmp_path):
    model = native_model_fixture()
    layout = svg.SVG_LAYOUT_PRESETS['metro']
    view = SimpleNamespace(wikidata_id=model.wikidata_id, name=model.name, events=[object() for _ in model.events], passages=[object() for _ in model.passages])
    with RustWorkerSession(worker) as session:
        session.put('held', retained(model))
        content = document.render_planned(view, layout, options(), session, mode='none', stylesheet='', stylesheet_reference=None, output_path=tmp_path / 'river.svg', retained_model_key='held')
    assert content.endswith('</svg>')

@pytest.mark.parametrize('failure', ['queries', 'model', 'outer_schema', 'inner_schema', 'tokens', 'extra'])
def test_invalid_compact_request_does_not_write(failure, worker, tmp_path):
    model = native_model_fixture()
    target = tmp_path / 'invalid.svg'
    request = request_for(model, target)
    request['schema_version'] = 122
    request['plan_request'].pop('y_queries')
    operation = dict(op='model_svg_file', schema_version=122, key='held', river_id=model.wikidata_id, request=request)
    if failure == 'queries':
        request['plan_request']['y_queries'] = []
    elif failure == 'model':
        request['plan_request']['model'] = {}
    elif failure == 'outer_schema':
        operation['schema_version'] = 121
    elif failure == 'inner_schema':
        request['schema_version'] = 121
    elif failure == 'tokens':
        request['event_tokens'] = []
    elif failure == 'extra':
        request['extra'] = None
    with RustWorkerSession(worker) as session:
        session.put('held', retained(model))
        before = session.stats()
        with pytest.raises(ValueError):
            session.operation(operation)
        assert session.stats() == before and session.get('held') == retained(model)
    assert not target.exists()
