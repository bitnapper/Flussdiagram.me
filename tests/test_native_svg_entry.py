"""Native SVG entry keeps file validation and does not import Python layout."""
import hashlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
import pytest
from riverfahrplan.native_svg import render_retained_svg
from riverfahrplan.worker_session import RustWorkerSession


class Worker(RustWorkerSession):
    def __init__(self, broken=False):
        self._closed = True
        self.broken = broken
        self.requests = []
    def model_svg_file(self, key, river_id, request):
        self.requests.append(request)
        options = request['plan_request']
        width = options['layout']['width']
        content = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<svg xmlns="http://www.w3.org/2000/svg" id="riverfahrplan" class="riverfahrplan" '
            f'data-wikidata-id="{river_id}" data-embedded="{str(options["embedded"]).lower()}" '
            f'data-waterway-link-mode="{request["waterway_link_mode"]}" '
            f'data-vertical-scale="{options["vertical_scale"]}" viewBox="0 0 {width} 300">'
            '<title id="document-title">Test</title>' + ''.join(
                f'<g id="{layer}-layer" class="svg-layer {layer}-layer" />'
                for layer in ('branch', 'passage', 'main-stem', 'event')) + '</svg>')
        data = content.encode()
        Path(request['output_path']).write_bytes(data)
        return dict(schema_version=125, key=key, river_id=river_id,
                    output_path=request['output_path'], bytes=len(data),
                    sha256='0'*64 if self.broken else hashlib.sha256(data).hexdigest(),
                    dimensions={'width': width, 'height': 300})


@pytest.mark.parametrize('layout', ['compact', 'wide', 'metro'])
@pytest.mark.parametrize('mode', ['direct', 'host', 'none', 'standalone'])
def test_native_entry_options_and_legacy_compatibility(tmp_path, layout, mode):
    from riverfahrplan.svg_renderer import render_svg
    model = SimpleNamespace(wikidata_id='Q1', name='Test')
    options = dict(layout_preset=layout, waterway_link_mode=mode, vertical_scale='proportional',
        embedded=True, debug=True, legend=True, show_fish_passes=True,
        show_unnamed_tributaries=True, stylesheet_reference='custom.css', retained_model_key='held')
    worker = Worker()
    target = tmp_path/'native.svg'
    assert render_retained_svg(model, target, rust_command=worker, **options) == target
    render_svg(model, tmp_path/'legacy.svg', backend='rust', native_publication=True,
               rust_command=worker, **options)
    assert target.read_bytes() == (tmp_path/'legacy.svg').read_bytes()
    request = worker.requests[0]
    assert request['schema_version'] == 125
    assert request['stylesheet'] is None and request['stylesheet_reference'] == 'custom.css'
    for name in ('embedded', 'debug', 'legend', 'show_fish_passes', 'show_unnamed_tributaries'):
        assert request['plan_request'][name] is True


def test_css_and_failed_validation_preserve_existing_output(tmp_path):
    model = SimpleNamespace(wikidata_id='Q1', name='Test')
    css = tmp_path/'custom.css'
    css.write_text('text {fill: red}')
    target = tmp_path/'river.svg'
    target.write_text('previous')
    worker = Worker(broken=True)
    with pytest.raises(ValueError, match='hash'):
        render_retained_svg(model, target, rust_command=worker, retained_model_key='held', stylesheet_path=css)
    assert target.read_text() == 'previous'
    assert worker.requests[0]['stylesheet'] == css.read_text()
    assert {p.name for p in tmp_path.iterdir()} == {'custom.css', 'river.svg'}
    with pytest.raises(ValueError, match='gegenseitig'):
        render_retained_svg(model, target, rust_command=worker, retained_model_key='held',
                            stylesheet_path=css, stylesheet_reference='other.css')
    assert len(worker.requests) == 1
    assert target.read_text() == 'previous'


def test_native_svg_does_not_import_reference_renderer(tmp_path):
    # Run the actual adapter and its file/hash/XML validation under an import guard.
    code = '''
import importlib.abc, sys, runpy
sys.path[:0] = sys.argv[1:3]
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {'riverfahrplan.svg_renderer', 'riverfahrplan.pipeline', 'networkx'}:
            raise AssertionError('reference renderer imported: '+fullname)
sys.meta_path.insert(0, Guard())
from test_native_svg_entry import Worker
from riverfahrplan.native_svg import render_retained_svg
from types import SimpleNamespace
render_retained_svg(SimpleNamespace(wikidata_id='Q1', name='Test'), sys.argv[3],
                    rust_command=Worker(), retained_model_key='held')
'''
    # Inherit pytest's dependency path while isolating imported project modules.
    result = subprocess.run([sys.executable, '-c', code,
        str(Path(__file__).parents[1]/'src'), str(Path(__file__).parent), str(tmp_path/'test.svg')],
        capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
