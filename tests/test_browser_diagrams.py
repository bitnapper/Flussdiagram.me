"""Compare the actual WebAssembly worker with native SVGs for both diagram types."""
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from flussdiagramme.resources import default_web_dir
from test_connected_waterbodies_rust import data
from test_graph_rust import osmium, pbf_fixtures, worker

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')


def normalise(svg):
    tree = ET.fromstring(svg)
    for style in tree.iter('{http://www.w3.org/2000/svg}style'):
        style.text = style.text.strip()
    return ET.tostring(tree)


@pytest.mark.skipif(not NODE, reason='requires Node.js')
def test_browser_publication(worker, osmium, tmp_path):
    wasm = os.environ.get('FLUSSDIAGRAMME_TEST_WASM')
    if not wasm:
        pytest.skip('set FLUSSDIAGRAMME_TEST_WASM to the compiled module')
    config = tmp_path / 'runtime.json'
    subprocess.run([sys.executable, ROOT / 'scripts/create-native-runtime-config.py', config], check=True)
    source = pbf_fixtures.make_pbf(data('grouped')[0].to_overpass_json(), tmp_path / 'test.pbf', osmium)
    env = os.environ.copy()
    env.pop('FLUSSDIAGRAMME_BROWSER_WASM', None)

    def build(path):
        result = subprocess.run([worker, '--native-build', '--runtime-config', config,
            '--osmium-command', osmium, '--pbf-input', source, '--river-id', 'Q1', '--areas',
            '--waterbodies', '--website', '--web-assets', default_web_dir(), '--incremental',
            '--output', path], capture_output=True, text=True, env=env, timeout=240)
        assert result.returncode == 0, result.stderr
        return path / 'site'

    reference = build(tmp_path / 'reference')
    env['FLUSSDIAGRAMME_BROWSER_WASM'] = str(Path(wasm).resolve())
    site = build(tmp_path / 'browser')
    manifest = json.loads((site / 'manifest.json').read_bytes())
    assert len(manifest['rivers']) == 2
    tiles = json.loads((site / 'web-index.json').read_bytes())['tiles']
    assert tiles
    for x, y, filename in tiles:
        assert filename.endswith('.geojson.gz')
        original_tile, = (reference / 'catalogue-tiles').glob(f'{x}_{y}-*.geojson')
        assert gzip.decompress((site / 'catalogue-tiles' / filename).read_bytes()) == original_tile.read_bytes()
    assert not list((site / 'catalogue-tiles').glob('*.geojson'))
    for entry in manifest['rivers']:
        artifacts = entry['artifacts']
        assert set(artifacts) == {'river_json', 'browser_diagram'}
        detail = site / artifacts['river_json']
        assert list(detail.parent.iterdir()) == [detail]
        assert detail.samefile(site.parent / artifacts['river_json'])
        ident = entry.get('river_id') or entry['wikidata_id']
        assert detail.suffix == '.gz'
        original = reference / artifacts['river_json'].removesuffix('.gz')
        model = json.loads(gzip.decompress(detail.read_bytes()))
        assert model.pop('geojson') == json.loads(original.with_name(ident + '.geojson').read_bytes())
        if entry.get('entity_kind') == 'waterbody':
            assert len(model['diagram'].pop('center')) == 2
        assert model == json.loads(original.read_bytes())
        result = subprocess.run([NODE, '-e', RENDER, site, detail], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        svg = original.with_name(ident + '.svg').read_text()
        css = original.parent / re.search(r'href="([^"]+css)"', svg)[1]
        assert normalise(result.stdout) == normalise(svg.replace('<!--diagram-style-->', '<style>' + css.read_text() + '</style>'))

    details = [site / entry['artifacts']['river_json'] for entry in manifest['rivers']]
    index = site / 'web-index.json'
    tile = site / 'catalogue-tiles' / tiles[0][2]
    artifacts = [index, tile, *details]
    old = 1_600_000_000_000_000_000
    for path in artifacts:
        os.utime(path, ns=(old, old))
    original = {path: path.read_bytes() for path in artifacts}
    inodes = {path: path.stat().st_ino for path in artifacts}
    build(site.parent)
    assert all(path.stat().st_mtime_ns == old for path in artifacts)

    # Force all three stages past their cache hits without changing the inputs.
    (site.parent / 'rivers/Q1/.native-build-state.json').unlink()
    (site.parent / 'waterbodies/.native-waterbodies-state.json').unlink()
    (site / '.native-publication-state.json').unlink()
    build(site.parent)
    for path in artifacts:
        assert path.read_bytes() == original[path]
        assert path.stat().st_mtime_ns == old, path
    for path in (tile, index):
        assert path.stat().st_ino == inodes[path]
    for path in details:
        assert path.samefile(site.parent / path.relative_to(site))

    # A matching size, name and timestamp must not hide damaged contents.
    for path in artifacts:
        path.write_bytes(b'!' * len(original[path]))
        os.utime(path, ns=(old, old))
    build(site.parent)
    for path in artifacts:
        assert path.read_bytes() == original[path]
        assert path.stat().st_mtime_ns != old, path


RENDER = """
const fs = require('node:fs'), vm = require('node:vm');
const [site, path] = process.argv.slice(1);
global.self = global.window = global;
const app = fs.readFileSync(site + '/app.js', 'utf8');
vm.runInThisContext(app.split('\\n')[0]);
const config = window.FLUSSDIAGRAMME_RENDERER;
const {geojson, ...model} = JSON.parse(require("node:zlib").gunzipSync(fs.readFileSync(path)));
global.fetch = async name => ({ok:true, arrayBuffer: () => fs.readFileSync(site + '/' + name)});
vm.runInThisContext(fs.readFileSync(site + '/' + config.worker.split('?')[0], 'utf8'));
global.postMessage = ({svg,error}) => {
  if (error) throw Error(error);
  process.stdout.write(svg);
};
self.onmessage({data:{...config, model}});
"""


@pytest.mark.skipif(not NODE, reason='requires Node.js')
def test_browser_detail_and_layer_switches():
    script = """
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const source = fs.readFileSync(process.argv[1] + '/app.js', 'utf8');
const ids = require(process.argv[1] + '/river-ids.js');
const [entry] = ids.entriesFromWebIndex({rivers: [['Q1','River',[],[],[]]]}, true);
assert.deepEqual(entry.artifacts, {browser_diagram:true, river_json:'rivers/Q1/river.json'});
let calls = 0;
const node = () => ({
  children: [], append(...args) { this.children.push(...args); },
  setAttribute() {}, addEventListener(name, fn) { this[name] = fn; },
  replaceChildren() { this.children = []; },
  get childElementCount() { return this.children.length; }
});
const legend = node();
const ctx = {
  state:{requestId:1}, FLUSSDIAGRAMME_RENDERER:{}, resolveFromManifest:p=>p,
  async fetchJson(path) { calls++; assert.equal(path, entry.artifacts.river_json);
    return {name:'River',geojson:{type:'FeatureCollection'}}; },
  async renderInBrowser(model) {assert.equal(model.geojson, undefined); return '<svg/>';},
  document:{createElement:node}, elements:{riverLegend:legend, legendButton:node()}
};
vm.createContext(ctx);
for (const [begin,end] of [['  async function loadDetail(', '  function loadRiverGeometry('],
                           ['  function setRiverLegendOpen(', '  function diagramJumpTargets(']]) {
  vm.runInContext(source.slice(source.indexOf(begin),source.indexOf(end,source.indexOf(begin))),ctx);
}
(async()=>{
  const [geometry,river,svg] = await ctx.loadDetail(entry,1);
  assert.equal(geometry.type,'FeatureCollection');
  assert.equal(river.name,'River');
  assert.equal(svg,'<svg/>');
  assert.equal(calls,1);
  let hidden;
  const layer = {childElementCount:1,classList:{toggle(name,value) {
    assert.equal(name,'diagram-filtered'); hidden=value;
  }}};
  const diagram = {querySelectorAll:s=>s==='.event-layer'?[layer]:[],querySelector:()=>null};
  ctx.renderRiverLegend(diagram);
  const control = () => legend.children[0].children[1].children[0].children[0].children[0];
  assert.equal(hidden,false);
  control().checked=false;control().change();
  assert.equal(hidden,true);
  ctx.renderRiverLegend(diagram);
  assert.equal(control().checked,false);
  control().checked=true;control().change();
  assert.equal(hidden,false);
})();
"""
    subprocess.run([NODE, '-e', script, default_web_dir()], check=True)


def test_refresh_preserves_browser_renderer(tmp_path):
    from flussdiagramme.web_assets import copy_web_assets
    site = tmp_path / 'installed'
    site.mkdir()
    config = dict(module='diagram-a.wasm', request={'schema_version': 125})
    (site / 'app.js').write_text('window.FLUSSDIAGRAMME_RENDERER = ' + json.dumps(config) + ';\n')
    (site / config['module']).touch()
    target = tmp_path / 'stage'
    versions = copy_web_assets(default_web_dir(), target, installed_site=site)
    line = (target / 'app.js').read_text().splitlines()[0]
    restored = json.loads(line.split(' = ')[1].rstrip(';'))
    assert restored.pop('worker').startswith('diagram-worker.js?v=')
    assert restored == config
    assert versions['app.js'] in (target / 'index.html').read_text()


@pytest.mark.skipif(not NODE, reason='requires Node.js')
def test_browser_fetch_gzip_and_decoded_responses():
    script = """
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const source = fs.readFileSync(process.argv[1] + '/app.js', 'utf8');
const ids = require(process.argv[1] + '/river-ids.js');
const [entry] = ids.entriesFromWebIndex({rivers: [['Q1','River',[],[],[]]]}, true, true);
assert.equal(entry.artifacts.river_json, 'rivers/Q1/river.json.gz');
vm.runInThisContext(source.slice(source.indexOf('  async function fetchText('),
                                source.indexOf('  // The XML stylesheet')));
(async () => {
  const raw = '{"name":"Mühle"}';
  for (const body of [require('node:zlib').gzipSync(raw), raw]) {
    global.fetch = async () => new Response(body);
    assert.equal(await fetchText(entry.artifacts.river_json + '?v=1'), raw);
  }
  assert.equal(await fetchText('river.json'), raw);
})().catch(err => {console.error(err); process.exitCode = 1;});
"""
    subprocess.run([NODE, '-e', script, default_web_dir()], check=True)


@pytest.mark.skipif(not NODE, reason='requires Node.js')
def test_static_diagram_style_retry_and_cache(tmp_path):
    folder = tmp_path / 'rivers/Q1'
    folder.mkdir(parents=True)
    css = 'diagram-0123456789abcdef.css'
    (tmp_path / css).write_text('text{fill:red}')
    (folder / 'Q1.svg').write_text(
        f'<?xml-stylesheet type="text/css" href="../../{css}"?>\n'
        '<svg><!--diagram-style--></svg>'
    )
    app = (default_web_dir() / 'app.js').read_text()
    function = app[app.index("  const diagramStyles"):app.index("  async function fetchJson")]
    subprocess.run([NODE, "-e", function + """
const fs = require("node:fs");
const assert = require("node:assert/strict");
let requests = 0;
async function fetchText(url) {
  const path = new URL(url).pathname.replace(/^\\/sub\\//, "");
  if (path.endsWith(".css")) {
    if (++requests === 1) throw Error("offline");
  }
  return fs.readFileSync(path, "utf8");
}
(async () => {
  const url = "https://example.org/sub/rivers/Q1/Q1.svg";
  await assert.rejects(fetchDiagram(url), /offline/);
  const [first, second] = await Promise.all([fetchDiagram(url), fetchDiagram(url)]);
  assert.equal(first, second);
  assert.ok(first.includes("<style>text{fill:red}</style>"));
  assert.equal(requests, 2);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=tmp_path, check=True)
