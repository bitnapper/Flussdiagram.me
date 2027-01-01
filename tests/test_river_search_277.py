import subprocess
from pathlib import Path


def test_search_matches_compact_index_names_qids_and_lawa():
    module = Path(__file__).parents[1] / 'src/flussdiagramme/resources/web/river-ids.js'
    subprocess.run(['node', '-e', r'''
const assert=require('node:assert/strict');
const ids=require(process.argv[1]);
const entries=ids.entriesFromWebIndex({rivers:[
 ['Q701512','Oker',[1],[2],['482','4821']],
 ['Q89827788','Große Söse',[3814886],[14391188],[]],
 ['R15704005','Eckergraben',[15704005],[],['4842']],
 ['Q999','Oker',[3],[4],['999']],
 ['Q40','Frankenbach',[],[40],[],null,null,null,null,'Rhein'],
 ['R41','Frankenbach',[41],[42],[],null,null,null,null,'Ecker'],
 ['Q45','Eckertalsperre',[],[45],[],'waterbodies/Q45','waterbody',[],true,'Ecker',null,['Eckerstausee']],
 ['Q46','Alte Oder',[],[],[]],
 ['Q47','Oder',[],[],[]],
 ['Q48','Oder',[],[],[]],
 ['Q49','Anderer Fluss',[],[],[],null,null,null,null,null,null,['Oder']]
]});
const index=ids.buildSearchIndex(entries);
const find=q=>ids.searchIndex(index,q).map(e=>e.river_id || e.wikidata_id).sort();
assert.deepEqual(find('q701512'),['Q701512']);
assert.deepEqual(find('4821'),['Q701512']);
assert.deepEqual(find('482'),['Q701512']);
assert.deepEqual(find(' SOSE '),['Q89827788']);
assert.deepEqual(find('grosse söse'),['Q89827788']);
assert.deepEqual(find('Oker Q701512'),['Q701512']);
assert.deepEqual(find('Eckergraben'),['R15704005']);
assert.deepEqual(find('Oker'),['Q701512','Q999']);
assert.deepEqual(find('does-not-exist'),[]);
assert.deepEqual(find('Frankenbach'),['Q40','R41']);
assert.deepEqual(find('Frankenbach Rhein'),['Q40']);
assert.deepEqual(find('Frankenbach Ecker'),['R41']);
assert.deepEqual(find('Rhein'),[]); // a receiver narrows a river search
assert.equal(entries[4].artifacts.river_json,'rivers/Q40/river.json');
assert.deepEqual(find('Eckerstausee'),['Q45']);
assert.deepEqual(find('Eckerstausee Ecker'),['Q45']);
assert.deepEqual(ids.searchIndex(index,'  ODER  ').map(e=>e.wikidata_id),['Q47','Q48','Q49','Q46']);
assert.equal(find('').length,11);
assert.equal(entries[0].wikidata_id,'Q701512'); // indexing does not mutate entry order
''', str(module)], check=True)


def test_overview_search_is_global_bounded_and_clears_to_map_list():
    web = Path(__file__).parents[1] / 'src/flussdiagramme/resources/web'
    subprocess.run(['node', '-e', r'''
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const ids=require(process.argv[1]);
const source=fs.readFileSync(process.argv[2],'utf8');
const start=source.indexOf('  function renderOverview() {');
const end=source.indexOf('  function renderExampleRivers()',start);
const make=()=>({dataset:{},children:[],append(...items){this.children.push(...items)},
 replaceChildren(){this.children=[]},addEventListener(name,fn){this[name]=fn}});
const query=make();query.value='q701512';
const list=make(),hint=make();
const entries=ids.entriesFromWebIndex({rivers:[
 ['Q701512','Oker',[],[],['482'],null,null,null,null,'Aller'],
 ['W10','Testbach',[],[10,20],[],null,null,null,null,null,20],
 ['W30','Altbach',[],[30],[]],
 ['R40','Graben',[40],[50],[],null,null,null,null,null,50],
 ['Q45','Eckertalsperre',[],[45],[],'waterbodies/Q45','waterbody',[],true,'Ecker',null,['Eckerstausee']]
]});
const context={riverIds:ids,config:{catalogueMinZoom:13},
 state:{mode:'overview',catalogue:{},searchIndex:ids.buildSearchIndex(entries),searchQuery:'',searchMatches:[],tileActiveKeys:[],tileCache:new Map()},
 elements:{riverSearch:query,riverList:list,overviewHint:hint},
 document:{createElement:make},map:{getZoom:()=>1},ensureVisibleTiles:()=>{},
 visibleFeatures:()=>[{id:'Q2',properties:{name:'Local',wikidata_id:'Q2',diagram_available:true}}],
 featureName:f=>f.properties.name,overviewStyle:()=>{},
 L:{geoJSON:()=>({addTo(){return {remove(){}}}})},selectRiver:(...args)=>context.selected=args};
vm.createContext(context);vm.runInContext(source.slice(start,end),context);
context.renderOverview();
assert.equal(list.children.length,1);assert.match(hint.textContent,/1 Treffer/);
assert.equal(list.children[0].children[0].children[0].children[0].textContent,'Oker (Aller)');
list.children[0].children[0].click();assert.deepEqual(context.selected,['Q701512',true,null,true]);
query.value='Eckerstausee';context.renderOverview();assert.equal(list.children.length,1);
assert.equal(list.children[0].children[0].children[0].children[0].textContent,'Eckertalsperre');
list.children[0].children[0].click();assert.deepEqual(context.selected,['Q45',true,null,true]);
query.value='Testbach';context.renderOverview();assert.equal(list.children.length,1);
const shownId=()=>list.children[0].children[0].children[0].children[1].textContent;
assert.equal(shownId(),'Fließgewässer · OSM-Way 20');
list.children[0].children[0].click();assert.equal(context.selected[0],'W10');
assert.equal(ids.resolveHash('#osm=way/20',entries).qid,'W10');
query.value='Altbach';context.renderOverview();assert.equal(shownId(),'Fließgewässer · OSM-Way 30');
query.value='Graben';context.renderOverview();assert.equal(shownId(),'Fließgewässer · OSM-Relation 40');
query.value='Eckerstausee';context.renderOverview();assert.equal(shownId(),'Stehendes Gewässer · Q45');
query.value='';context.renderOverview();assert.equal(list.children.length,1);
assert.match(hint.textContent,/Zoome/);list.children[0].children[0].click();assert.equal(context.selected[0],'Q2');
context.state.searchIndex=ids.buildSearchIndex(Array.from({length:150},(_,i)=>({name:'Oker',wikidata_id:'Q'+i,lawa_ids:[]})));
query.value='Oker';context.renderOverview();assert.equal(list.children.length,100);
assert.match(hint.textContent,/150 Treffer/);
query.value='absent';context.renderOverview();assert.equal(list.children.length,0);
assert.match(hint.textContent,/0 Treffer/);
''', str(web / 'river-ids.js'), str(web / 'app.js')], check=True)


def test_return_to_overview_focuses_original_result_or_search():
    app = Path(__file__).parents[1] / 'src/flussdiagramme/resources/web/app.js'
    subprocess.run(['node', '-e', r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('  function showOverview(');
const end = source.indexOf('  function showError(', start);
const noop = () => {};
const calls = [];
const button = id => ({dataset: {overviewRiver: id}, focus: () => calls.push(id)});
const elements = {riverList: {querySelectorAll: () => [button('Q2'), button('Q1')]},
  riverSearch: {focus: () => calls.push('search')}};
for (const key of ['riverView', 'riverLoading', 'overviewLoading', 'errorView', 'overviewView']) {
  elements[key] = {};
}
let pending;
let cancelled = false;
const state = {requestId: 0, overviewOrigin: 'Q1'};
const context = {
  state, elements, cancelDiagram: () => { cancelled = true; }, resetDiagramInteraction: noop, clearCatchments: noop,
  clearQaLayer: noop, clearSelectedImages: noop, updateOsmMapLink: noop, setStatus: noop,
  clearRiverHash: noop, refreshMapLayout: cb => { pending = cb; },
  renderOverview: () => calls.push('render')
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
context.showOverview(true);
assert.equal(cancelled, true);
context.cancelDiagram = undefined;
pending();
assert.deepEqual(calls.splice(0), ['render', 'Q1']);
assert.equal(state.overviewOrigin, null);
state.overviewOrigin = 'Q3';
context.showOverview(false);
pending();
assert.deepEqual(calls.splice(0), ['render', 'search']);
context.showOverview(true);
pending();
assert.deepEqual(calls.splice(0), ['render']);
state.overviewOrigin = 'Q1';
context.showOverview(true);
state.requestId++;
pending();
assert.deepEqual(calls, []);
''', str(app)], check=True)
