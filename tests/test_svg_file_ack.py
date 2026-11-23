"""Bounded native SVG files are validated before atomic publication."""
from copy import deepcopy
from pathlib import Path
import pytest
from riverfahrplan import river_document_rust as native
import native_test_api as svg
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker
from test_river_document_rust import complete_model
from test_svg_single_plan import options
from riverfahrplan.river_render_plan_rust import packet

@pytest.mark.parametrize('preset', ['compact', 'metro'])
@pytest.mark.parametrize('failure', ['extra', 'schema', 'boolean', 'owner', 'path', 'bytes_bool', 'negative', 'zero', 'length', 'missing_file', 'utf8', 'truncated'])
def test_bad_file_ack_preserves_existing_svg_and_cleans_staging(preset, failure, worker, monkeypatch, tmp_path):
    target = tmp_path / 'river.svg'
    target.write_bytes(b'previous')
    original = native._run

    def corrupted(command, mode, request, timeout, *, decoder):

        def corrupt(value):
            value = deepcopy(value)
            staged = Path(request['output_path'])
            if failure == 'extra':
                value['svg'] = ''
            elif failure == 'schema':
                value['schema_version'] = 94
            elif failure == 'boolean':
                value['schema_version'] = True
            elif failure == 'owner':
                value['river_id'] = 'OTHER'
            elif failure == 'path':
                value['output_path'] = str(target)
            elif failure == 'bytes_bool':
                value['bytes'] = True
            elif failure == 'negative':
                value['bytes'] = -1
            elif failure == 'zero':
                value['bytes'] = 0
            elif failure == 'length':
                value['bytes'] += 1
            elif failure == 'missing_file':
                staged.unlink()
            elif failure == 'utf8':
                staged.write_bytes(b'\xff')
                value['bytes'] = 1
            elif failure == 'truncated':
                staged.write_bytes(b'<svg>')
                value['bytes'] = 5
            return decoder(value)
        return original(command, mode, request, timeout, decoder=corrupt)
    monkeypatch.setattr(native, '_run', corrupted)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with pytest.raises(ValueError):
            svg.render_svg(complete_model(), target, backend='rust', rust_command=session, layout_preset=preset)
        assert session.stats() == before
    assert target.read_bytes() == b'previous'
    assert not list(tmp_path.glob('.riverfahrplan-*'))

def test_svg_file_limit_does_not_abort_session(worker, tmp_path):
    from riverfahrplan.model import RiverModel
    style = tmp_path / 'large.css'
    style.write_text('/*' + 'x' * 100000 + '*/')
    target = tmp_path / 'river.svg'
    target.write_bytes(b'previous')
    with RustWorkerSession(worker, response_limit_bytes=65536) as session:
        session.put('caller', {'keep': True})
        before = session.stats()
        with pytest.raises(ValueError, match='SVG file byte limit'):
            svg.render_svg(RiverModel('Q1', 'Test', 1, 2, 4.0, []), target, backend='rust', rust_command=session, stylesheet_path=style)
        assert session.stats() == before and session.get('caller') == {'keep': True}
    assert target.read_bytes() == b'previous' and (not list(tmp_path.glob('.riverfahrplan-*')))

@pytest.mark.parametrize('schema,component,path', [(95, 'document', False), (95, 'branches', True), (95, 'terminals', True), (94, 'document', True), (1, 'document', True)])
def test_file_schema_requires_document_and_output_path(schema, component, path, worker, tmp_path):
    target = tmp_path / 'river.svg'
    request = dict(schema_version=schema, component=component, waterway_link_mode='none', plan_request=packet(complete_model(), svg.SVG_LAYOUT_PRESETS['compact'], options()), stylesheet='', stylesheet_reference=None)
    if path:
        request['output_path'] = str(target)
    with RustWorkerSession(worker) as session:
        before = session.stats()
        with pytest.raises(ValueError, match='document options'):
            session.call('--river-svg-document', request)
        assert session.stats() == before
    assert not target.exists()

def test_file_ack_smaller_than_document_response_and_same_content(worker, monkeypatch, tmp_path):
    import json
    model = complete_model()
    opts = options()
    layout = svg.SVG_LAYOUT_PRESETS['metro']
    records = []
    original = native._run

    def measured(command, mode, request, timeout, *, decoder):

        def decode(value):
            records.append((request['schema_version'], len(json.dumps(value, ensure_ascii=False).encode('utf-8'))))
            return decoder(value)
        return original(command, mode, request, timeout, decoder=decode)
    monkeypatch.setattr(native, '_run', measured)
    with RustWorkerSession(worker) as session:
        expected = native.render_planned(model, layout, opts, session, mode='host', stylesheet='', stylesheet_reference=None)
        path = tmp_path / 'staged.svg'
        actual = native.render_planned(model, layout, opts, session, mode='host', stylesheet='', stylesheet_reference=None, output_path=path)
    assert expected == actual and path.read_bytes() == expected.encode('utf-8')
    assert [r[0] for r in records] == [94, 95] and records[1][1] < records[0][1]
