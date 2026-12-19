"""Saved SVG previews use exact typed artifacts and leave the build unchanged."""
import hashlib
import json
import os
from pathlib import Path
import time
from xml.etree import ElementTree

import pytest

from flussdiagramme.admin_jobs import JobManager
from flussdiagramme.admin_svg import render_saved_waterbody
from test_admin_console import project, wait_for


def saved_waterbody():
    return dict(entity_kind='waterbody', river_id='Q1', name='Testsee', area_m2=1234,
        waterbody_kind='lake', diagram=dict(kind='radial', primary_outflow_id='Q10', ports=[
            dict(river_id='Q10', name='Testfluss', direction='inflow', lon=10.1, lat=50.9, shore_order=0),
            dict(river_id='Q10', name='Testfluss', direction='outflow', lon=10.9, lat=50.1, shore_order=1)]))


def saved_geometry():
    return {'type':'FeatureCollection', 'features':[{'type':'Feature',
        'geometry':{'type':'Polygon', 'coordinates':[[[10,50],[11,50],[11,51],[10,51],[10,50]]]},
        'properties':{'entity_kind':'waterbody'}}]}


@pytest.fixture
def lake(project):
    directory = project.site / 'waterbodies/Q1'; directory.mkdir(parents=True)
    (directory / 'waterbody.json').write_text(json.dumps(saved_waterbody()))
    (directory / 'Q1.geojson').write_text(json.dumps(saved_geometry()))
    path = project.site / 'manifest.json'
    manifest = json.loads(path.read_text())
    manifest['rivers'].append(dict(river_id='Q1', name='Testsee', entity_kind='waterbody',
        artifacts=dict(river_json='waterbodies/Q1/waterbody.json', geojson='waterbodies/Q1/Q1.geojson')))
    path.write_text(json.dumps(manifest))
    project.reload()
    return project


def test_saved_ports_render_without_modifying_inputs(tmp_path, worker):
    model = tmp_path / 'model.json'; model.write_text(json.dumps(saved_waterbody()))
    geometry = tmp_path / 'geometry.geojson'; geometry.write_text(json.dumps(saved_geometry()))
    before = model.read_bytes(), geometry.read_bytes()
    output = tmp_path / 'preview.svg'
    render_saved_waterbody(model, geometry, output, backend='rust')
    svg = ElementTree.fromstring(output.read_text())
    ns = '{http://www.w3.org/2000/svg}'
    assert svg.findtext(ns + 'title') == 'Testsee – Anschlussdiagramm'
    assert len(svg.findall(ns + 'a')) == 2
    assert (model.read_bytes(), geometry.read_bytes()) == before


def test_missing_ports_are_not_recomputed(tmp_path):
    model = tmp_path / 'model.json'
    data = saved_waterbody(); data.pop('diagram')
    model.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='Anschlüsse fehlen'):
        render_saved_waterbody(model, tmp_path / 'absent.geojson', tmp_path / 'preview.svg', backend='rust')
    assert not (tmp_path / 'preview.svg').exists()


@pytest.mark.parametrize('geometry', [
    {'type':'FeatureCollection','features':[]},
    {'type':'FeatureCollection','features':[saved_geometry()['features'][0]] * 2},
    {'type':'Feature','geometry':{'type':'Point','coordinates':[10,50]}}
])
def test_missing_or_ambiguous_polygon_rejected(tmp_path, geometry):
    model = tmp_path / 'model.json'; model.write_text(json.dumps(saved_waterbody()))
    geo = tmp_path / 'geometry.geojson'; geo.write_text(json.dumps(geometry))
    with pytest.raises(ValueError, match='Geometrie erforderlich'):
        render_saved_waterbody(model, geo, tmp_path / 'preview.svg', backend='rust')


def test_typed_job_keeps_same_qid_watercourse_and_waterbody_separate(lake, monkeypatch, worker):
    manager = JobManager(lake)
    try:
        original = manager.command
        def reference(job):
            command = original(job)
            assert 'flussdiagramme.admin_svg' in command
            assert json.loads((manager.directory / job['id'] / 'model.json').read_text())['entity_kind'] == 'waterbody'
            return command
        monkeypatch.setattr(manager, 'command', reference)
        before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in lake.root.rglob('*') if p.is_file()}
        job = manager.submit('svg', 'waterbody:Q1')
        wait_for(lambda: manager.jobs[job['id']]['status'] in {'completed', 'failed'})
        assert manager.jobs[job['id']]['status'] == 'completed', manager.jobs[job['id']]['error']
        assert 'Testsee' in manager.file(job['id'], 'preview.svg').read_text()
        assert before == {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in lake.root.rglob('*') if p.is_file()}
        with pytest.raises(ValueError): manager.file(job['id'], 'geometry.geojson')
        with pytest.raises(ValueError): manager.file(job['id'], 'model.json')
    finally:
        manager.close()


def test_radial_job_rejects_river_layout_options(lake):
    manager = JobManager(lake)
    try:
        with pytest.raises(ValueError, match='keine Fluss-Layout'):
            manager.submit('svg', 'waterbody:Q1', {'layout':'wide'})
        with pytest.raises(ValueError):
            manager.submit('svg', 'waterbody:Q999')
    finally:
        manager.close()


def test_native_render_uses_saved_ports_and_geometric_center(tmp_path, monkeypatch):
    from flussdiagramme import admin_svg, radial_svg_rust
    model = tmp_path / 'model.json'; model.write_text(json.dumps(saved_waterbody()))
    geo = tmp_path / 'geometry.geojson'; geo.write_text(json.dumps(saved_geometry()))
    worker = tmp_path / 'rust-worker'
    monkeypatch.setattr(admin_svg, 'resolve_rust_command', lambda *args, **kwargs: worker)
    calls = []
    def write(data, primary, output, **kwargs):
        calls.append((data, primary, output, kwargs))
    monkeypatch.setattr(radial_svg_rust, 'write', write)
    output = tmp_path / 'preview.svg'
    render_saved_waterbody(model, geo, output)
    data, primary, path, options = calls[0]
    assert data['ports'] == saved_waterbody()['diagram']['ports']
    assert data['center'] == [10.5, 50.5]
    assert primary == 'Q10' and path == output
    assert options == {'allow_unresolved':True, 'backend':'rust', 'rust_command':worker, 'embedded':True}


@pytest.mark.skipif(not os.environ.get('FLUSSDIAGRAMME_TEST_RUST_COMMAND'),
                    reason='FLUSSDIAGRAMME_TEST_RUST_COMMAND must point to a real native worker')
@pytest.mark.parametrize('kind', ['river', 'waterbody'])
def test_svg_job_with_real_native_worker(lake, kind):
    """Exercise the actual subprocess and XML output, without a mock or PBF."""
    from flussdiagramme.model import RiverModel
    if kind == 'river':
        model = RiverModel(wikidata_id='Q1', name='Testfluss', mouth_node_id=1,
                           source_node_id=2, main_length_km=1, main_path=[1, 2])
        (lake.site / 'rivers/Q1/river.json').write_text(json.dumps(model.as_dict()))
    before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in lake.root.rglob('*') if p.is_file()}
    manager = JobManager(lake, rust_command=Path(os.environ['FLUSSDIAGRAMME_TEST_RUST_COMMAND']))
    try:
        identity = 'waterbody:Q1' if kind == 'waterbody' else 'Q1'
        job = manager.submit('svg', identity)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and manager.jobs[job['id']]['status'] in {'queued', 'running'}:
            time.sleep(.02)
        result = manager.jobs[job['id']]
        log = (manager.directory / job['id'] / 'output.log')
        assert result['status'] == 'completed', (result['error'], log.read_text() if log.exists() else '')
        svg = ElementTree.fromstring(manager.file(job['id'], 'preview.svg').read_text())
        ns = '{http://www.w3.org/2000/svg}'
        title = svg.findtext(ns + 'title')
        assert ('Testsee' if kind == 'waterbody' else 'Testfluss') in title
        if kind == 'waterbody':
            assert len(svg.findall(ns + 'a')) == 2
        assert before == {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in lake.root.rglob('*') if p.is_file()}
    finally:
        manager.close()

from test_graph_rust import worker
