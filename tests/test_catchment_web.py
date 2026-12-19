import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).parents[1] / 'src/flussdiagramme/resources/web'


@pytest.mark.skipif(shutil.which('node') is None, reason='Node.js is not available')
def test_ring_selection_map_highlighting_and_cleanup():
    subprocess.run(['node','-e',r'''
const assert=require('assert/strict');const api=require(process.argv[1]);
class Node {
 constructor(tag){this.tag=tag;this.children=[];this.attrs={};this.style={};this.events={};this.textContent=''}
 append(...items){this.children.push(...items)}replaceChildren(){this.children=[]}
 setAttribute(k,v){this.attrs[k]=String(v)}addEventListener(k,f){this.events[k]=f}
}
global.document={createElement:t=>new Node(t),createElementNS:(n,t)=>new Node(t)};
const ring=[[[10,51],[11,51],[11,52],[10,52],[10,51]]];
const data={schema_version:1,type:'FeatureCollection',coverage:'partial',source:{name:'Official',url:'https://example.org',license:'Test'},features:[
 {geometry:{type:'Polygon',coordinates:ring},properties:{part_id:'1',name:'Bach <script>',area_km2:30,role:'tributary',osm_way_ids:[123],osm_relation_ids:[321]}},
 {geometry:{type:'Polygon',coordinates:ring},properties:{part_id:'2',name:'Other',area_km2:70,role:'other'}}]};
assert.equal(api.normalise(data).total,100);
for(const value of [0,-1,NaN,Infinity]){const bad=structuredClone(data);bad.features[0].properties.area_km2=value;assert.throws(()=>api.normalise(bad));}
const duplicate=structuredClone(data);duplicate.features[1].properties.part_id='1';assert.throws(()=>api.normalise(duplicate));
const malformed=structuredClone(data);malformed.features[0].geometry.coordinates=[[[NaN,52]]];assert.throws(()=>api.normalise(malformed));
const layers=[];const L={geoJSON(feature,options){const layer={events:{},style:options?.style,addTo(){layers.push(this);return this},bringToBack(){},bindTooltip(n){assert(n instanceof Node);this.tooltip=n},on(k,f){this.events[k]=f},setStyle(s){this.style=s},remove(){this.removed=true},getBounds(){return {feature,isValid:()=>true}}};return layer}};
let selected=null,fit=[];const container=new Node('div');
let preview=null;
const view=api.create({container,map:{fitBounds(bounds){fit.push(bounds.feature)}},L,data,onSelect:keys=>selected=keys,onHover:keys=>preview=keys});
const [grid,detail,coverage]=container.children;
const [svg,list]=grid.children;
const fitButton=list.children.at(-1);
assert.equal(fitButton.className,'catchment-part');
assert.equal(fitButton.attrs['aria-pressed'],'true');
assert.equal(detail.textContent,'');
assert.match(coverage.textContent,/Unvollständige/);
assert.equal(layers[0].style.fillOpacity,.34);
list.children[0].events.click();assert.deepEqual(selected,['way/123','relation/321']);
assert.match(detail.textContent,/30 km².*30 %/);
layers[1].events.mouseover();
assert.deepEqual(preview,['main_stem']);
assert.equal(layers[1].style.fillOpacity,.58);
assert.equal(list.children[0].attrs['aria-pressed'],'true');
layers[1].events.mouseout();
assert.equal(preview,null);
assert.equal(layers[0].style.fillOpacity,.58);
list.children[0].events.focus();
assert.deepEqual(preview,['way/123','relation/321']);
list.children[0].events.blur();
assert.equal(preview,null);
svg.children[0].events.pointerenter();
assert.deepEqual(preview,['way/123','relation/321']);
svg.children[0].events.pointerleave();
assert.equal(preview,null);assert.equal(list.children[0].attrs['aria-pressed'],'true');
assert.equal(layers[0].style.fillOpacity,.58);assert.equal(layers[1].style.fillOpacity,.16);
assert.equal(layers[0].tooltip.textContent,'Bach <script> · 30 km²');assert.equal(layers[0].tooltip.children.length,0);
layers[1].events.click();assert.equal(list.children[1].attrs['aria-pressed'],'true');
view.highlightFor(['relation/321']);assert.equal(layers[0].style.fillOpacity,.58);
view.highlightFor([]);assert.equal(layers[1].style.fillOpacity,.58);
fitButton.events.click();assert.deepEqual(fit,[data.features[0],data.features[1],data]);
assert.deepEqual(selected,[]);
assert.equal(fitButton.attrs['aria-pressed'],'true');
assert(list.children.slice(0,-1).every(button=>button.attrs['aria-pressed']==='false'));
assert.equal(svg.children[0].attrs.opacity,'1');
assert(layers.every(layer=>layer.style.fillOpacity===.34));
assert.equal(detail.hidden,true);
view.highlightFor([]);assert(layers.every(layer=>layer.style.fillOpacity===.34));
view.destroy();assert(layers.every(l=>l.removed));assert.equal(container.children.length,0);
''',str(WEB/'catchments.js')],check=True)


@pytest.mark.skipif(shutil.which('node') is None, reason='Node.js is not available')
def test_lazy_load_ignores_stale_responses_and_missing_index():
    subprocess.run(['node','-e',r'''
const assert=require('assert/strict'),fs=require('fs'),vm=require('vm');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('  function clearCatchments() {');
const end=source.indexOf('  function updateDiagramHighlight()',start);
const section={hidden:true};const jump={hidden:true,removeAttribute(){}};let created=0,destroyed=0,resolveData;
const state={mode:'river',requestId:1,catchmentIndexPromise:null,catchmentView:null};
const path='catchments/Q1-0123456789abcdef.geojson';
const context={state,config:{catchmentsIndexUrl:'catchments-index.json'},elements:{catchmentSection:section,catchmentJump:jump,catchmentView:{replaceChildren(){}},diagram:{querySelectorAll:()=>[]}},map:{},L:{},window:{FLUSSDIAGRAMME_CATCHMENTS:{create(){created++;return {destroy(){destroyed++}}}}},fetchJson:url=>url.endsWith('index.json')?Promise.resolve({schema_version:1,rivers:{Q1:path}}):new Promise(r=>resolveData=r)};
vm.createContext(context);vm.runInContext(source.slice(start,end),context);
(async()=>{
 const old=context.loadCatchments('Q1',1);await new Promise(setImmediate);
 state.requestId=2;state.mode='overview';context.clearCatchments();resolveData({});await old;assert.equal(created,0);assert(section.hidden);
 state.requestId=3;state.mode='river';context.fetchJson=()=>Promise.resolve({});await context.loadCatchments('Q1',3);assert.equal(created,1);assert(!section.hidden);assert(!jump.hidden);
 context.clearCatchments();assert.equal(destroyed,1);assert(section.hidden);assert(jump.hidden);
 state.catchmentIndexPromise=null;context.fetchJson=()=>Promise.reject(Error('404'));await context.loadCatchments('Q1',3);assert(section.hidden);assert.equal(created,1);
})().catch(error=>{console.error(error);process.exitCode=1});
''',str(WEB/'app.js')],check=True)
