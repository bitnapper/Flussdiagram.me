"""Exercise the actual shared URL builder used by both sharing controls."""
import subprocess
from pathlib import Path


def test_shared_link_keeps_selected_object_river_or_map():
    app = Path(__file__).parents[1] / 'src/flussdiagramme/resources/web/app.js'
    subprocess.run(['node', '-e', r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('  function sharedViewUrl() {');
const end = source.indexOf('  mastodonShare.addEventListener', start);
let identity = null;
const context = { URL, window:{location:{href:'https://flussdiagram.me/?expert=true#map=2/1/1'}},
  state:{mode:'river',selectedRiver:{wikidata_id:'Q445057'},selectedRiverId:'Q445057'},
  selectedIdentity:()=>identity, map:{getCenter:()=>({lat:50.25,lng:10.75}),getZoom:()=>18.25},
  riverIds:{mapHash:(z,lat,lon)=>`map=${z}/${lat.toFixed(6)}/${lon.toFixed(6)}`}
};
vm.createContext(context);
vm.runInContext(source.slice(start,end),context);
assert.equal(new URL(context.sharedViewUrl()).hash,'#wikidata=Q445057');
identity={type:'node',id:123};
assert.equal(new URL(context.sharedViewUrl()).hash,'#osm=node/123');
identity={type:'way',id:456};
assert.equal(new URL(context.sharedViewUrl()).hash,'#osm=way/456');
identity=null;
context.state.selectedRiver={};context.state.selectedRiverId='R900';
assert.equal(new URL(context.sharedViewUrl()).hash,'#osm=relation/900');
context.state.mode='overview';
assert.equal(new URL(context.sharedViewUrl()).hash,'#map=18.25/50.250000/10.750000');
''',str(app)],check=True)
