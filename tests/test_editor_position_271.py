import subprocess
from pathlib import Path


def test_edit_link_passes_object_position_and_preserves_preferred_editor():
    web = Path(__file__).parents[1] / 'src/flussdiagramme/resources/web'
    subprocess.run(['node','-e',r'''
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const editor=require(process.argv[1]);
for (const type of ['node','way','relation']) {
  const url=new URL(editor.webEditUrl({object_type:type,osm_id:123},{lat:50.12,lon:10.34,zoom:18}));
  assert.equal(url.searchParams.get(type),'123');
  assert.equal(url.searchParams.get('lat'),'50.120000');
  assert.equal(url.searchParams.get('lon'),'10.340000');
  assert.equal(url.searchParams.get('zoom'),'18');
  assert.equal(url.searchParams.has('editor'),false);
  assert.equal(url.hash,'#map=18/50.120000/10.340000');
}
assert.equal(editor.webEditUrl({object_type:'way',osm_id:123},{lat:NaN,lon:0}),'https://www.openstreetmap.org/edit?way=123');
assert.equal(editor.webEditUrl({object_type:'way',osm_id:'bad'},{lat:50,lon:10}),null);
const source=fs.readFileSync(process.argv[2],'utf8');
const start=source.indexOf('  function editPosition(record) {');
const end=source.indexOf('  function updateOsmMapLink()',start);
const bounds={isValid:()=>true,getCenter:()=>({lat:50.12,lng:10.34})};
const context={osmEditor:editor,state:{diagramFeatureIndex:new Map([['node/123',[{}]]]),manifestByQid:new Map()},
 L:{geoJSON:()=>({getBounds:()=>bounds})},map:{getBoundsZoom:()=>18,getCenter:()=>{throw Error('viewport must not determine object position')}}};
vm.createContext(context);vm.runInContext(source.slice(start,end),context);
assert.equal(context.editPosition({object_type:'node',osm_id:123}).lat,50.12);
assert.equal(context.editPosition({object_type:'node',osm_id:999}),null);
''',str(web/'osm-editor.js'),str(web/'app.js')],check=True)
