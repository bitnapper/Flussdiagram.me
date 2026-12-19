"""Execute the actual basemap setup with Leaflet doubles; no tile downloads."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

WEB = Path(__file__).parents[1] / 'src/flussdiagramme/resources/web'


@pytest.mark.skipif(shutil.which('node') is None, reason='Node unavailable')
def test_basemaps_are_lazy_and_keep_the_existing_map_and_legacy_configuration():
    app = (WEB / 'app.js').read_text()
    config = app[app.index('  const config = Object.assign'):app.index('  const elements =')]
    setup = app[app.index('  const map = L.map'):app.index('  const editButton =')]
    source = r'''
const assert = require('node:assert/strict');
const vm = require('node:vm');
const setup = JSON.parse(process.argv[1]);
function run(overrides) {
  const created = [], loaded = [], controls = [];
  const map = {selection:'unchanged', highlight:'unchanged', setView(){return this;}};
  const L = {
    map(){return map;},
    tileLayer(url, options){
      const layer = {url, options, addTo(target){assert.equal(target,map);loaded.push(url);return this;}};
      created.push(layer); return layer;
    },
    control:{
      layers(layers, overlays, options){
        controls.push({layers, overlays, options});
        return {addTo(target){assert.equal(target,map);}};
      },
      scale(){return {addTo(){}};}
    }
  };
  vm.runInNewContext(setup, {L,window:{FLUSSDIAGRAMME_CONFIG:overrides}});
  return {created,loaded,controls,map};
}
let result = run({});
assert.equal(result.created.length,2);
assert.equal(result.loaded.length,1);
assert.match(result.loaded[0],/tile\.opentopomap\.org/);
assert.deepEqual(Object.keys(result.controls[0].layers),['OpenTopoMap','OpenStreetMap']);
assert.equal(result.controls[0].options.position,'topright');
assert.equal(result.created[0].options.maxNativeZoom,17);
assert.equal(result.created[0].options.maxZoom,19);
assert.equal(result.created[1].options.maxZoom,19);
assert.match(result.created[0].options.attribution,/OpenTopoMap/);
assert.match(result.created[0].options.attribution,/SRTM/);
assert.match(result.created[0].options.attribution,/CC-BY-SA/);
assert.match(result.created[1].options.attribution,/OpenStreetMap/);
result.controls[0].layers.OpenStreetMap.addTo(result.map);
assert.equal(result.map.selection,'unchanged');
assert.equal(result.map.highlight,'unchanged');
// Old standard deployment config also receives the new default basemaps.
result = run({tileUrl:'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
              tileOptions:{maxZoom:19,attribution:'Old OSM attribution'}});
assert.equal(result.created.length,2);
assert.equal(result.created[1].options.attribution,'Old OSM attribution');
assert.match(result.loaded[0],/opentopomap/);
// A custom legacy tile server is not silently replaced.
result = run({tileUrl:'https://example.org/{z}/{x}/{y}.png',tileOptions:{maxZoom:18}});
assert.equal(result.created.length,1);
assert.equal(result.controls.length,0);
assert.equal(result.loaded[0],'https://example.org/{z}/{x}/{y}.png');
// Configured layer lists override the defaults; the first is selected.
result = run({baseLayers:[{name:'Custom',url:'https://example.org/a',options:{maxZoom:19}},
                        {name:'Alternative',url:'https://example.org/b',options:{maxZoom:19}}]});
assert.equal(result.loaded.length,1);
assert.equal(result.loaded[0],'https://example.org/a');
assert.deepEqual(Object.keys(result.controls[0].layers),['Custom','Alternative']);
assert.throws(() => run({baseLayers:[]}), /Hintergrundkarte/);
assert.throws(() => run({baseLayers:[{name:'Same',url:'a'},{name:'Same',url:'b'}]}), /eindeutige Namen/);
'''
    subprocess.run(['node', '-e', source, json.dumps(config + setup)], check=True)


def test_privacy_describes_both_active_providers():
    privacy = (WEB / 'datenschutz.html').read_text()
    for host in ('a.tile.opentopomap.org', 'b.tile.opentopomap.org',
                 'c.tile.opentopomap.org', 'tile.openstreetmap.org'):
        assert host in privacy
    assert 'nur der aktive Hintergrund' in privacy
    assert 'nicht dauerhaft gespeichert' in privacy
