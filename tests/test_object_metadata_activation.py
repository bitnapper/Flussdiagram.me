"""Execute diagram activation and the real object panel renderer with a small DOM."""
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which('node') is None, reason='Node.js is not available')
def test_diagram_object_activation_renders_names_links_and_legacy_records():
    web = Path(__file__).parents[1] / 'src/riverfahrplan/resources/web'
    subprocess.run(['node', '-e', r'''
const assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
require(process.argv[2]);
const metadataApi = globalThis.RIVERFAHRPLAN_METADATA;
class DomNode {
  constructor(tag='fragment') { this.tag=tag; this.children=[]; this.dataset={}; this.listeners={}; this.hidden=true; this.scrolled=0; this.value=''; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children=[...items]; }
  get textContent() { return this.value + this.children.map(n=>typeof n==='string'?n:n.textContent).join(''); }
  set textContent(value) { this.value=String(value); this.children=[]; }
  closest(selector) { return selector.includes("[role='link']") ? null : this.objectElement || null; }
  querySelector() { return null; }
  contains(node) { return this.children.includes(node); }
  addEventListener(name, fn) { this.listeners[name]=fn; }
  scrollIntoView() { this.scrolled++; }
}
const elements = {objectMetadata:new DomNode('div'), objectSection:new DomNode('section'),
  diagram:new DomNode('svg'),riverImage:new DomNode('div')};
const state = {selectedObject:null,selectedRiver:null,debugMode:false,requestId:1,
  objectImage:null,waterwayImage:null,displayedImage:null};
const context = {Node:DomNode,Element:DomNode,URL,
  DOMParser:class {parseFromString(text) {return {body:{childNodes:[{nodeType:3,textContent:text}]}};}},
  document:{createElement:tag=>new DomNode(tag),createDocumentFragment:()=>new DomNode(),createTextNode:text=>text},
  elements,state,metadataApi,diagramObjectSelector:'[data-osm-node-id], [data-osm-way-id], [data-osm-relation-id]',
  updateOsmMapLink:()=>context.mapLinkUpdates++,mapLinkUpdates:0,
  osmEditor:{webEditUrl:()=>null},editPosition:()=>null,
  selectRiver:()=>assert.fail('An OSM object must open its metadata panel')};
vm.createContext(context);
const section=(start,end)=>{
  const a=source.indexOf(start),b=source.indexOf(end,a);
  assert.ok(a>=0 && b>a, `Missing app section: ${start}`);
  return source.slice(a,b);
};
vm.runInContext([
  section('  function addMetadataRow(', '  function osmRelationLinks('),
  section('  function osmObjectLink(', '  function osmObjectLabel('),
  section('  function osmMetadataObjects(', '  function osmRiverNameObjects('),
  section('  function osmRecordsForObject(', '  function renderRiverMetadata('),
  section('  function externalLink(', '\n  }') + '\n  }',
  section('  function safeHttpsUrl(', '  function wikidataWayFinding('),
  section('  function objectCandidates(', '  function renderDebugFindings('),
  section('  function diagramObjectFromTarget(', '  function osmIdentityKeys('),
  section('  function showObjectMetadata(', '  function setRiverHash('),
  section('  elements.diagram.addEventListener("click",', '  elements.diagram.addEventListener("pointerover",'),
  section('  elements.diagram.addEventListener("keydown",', '  let navigatedHash =')
].join('\n'), context);
const raw = (type,id,tags) => ({object_type:type,osm_id:id,tags});
const cases = [
  {key:'events',record:{node_id:1,kind:'weir',label:'Testwehr'},type:'node',id:1,
   raw:[raw('node',1,{name:'Testwehr',alt_name:'Altwehr; Testwehr',old_name:'Altes Wehr','name:en':'Test weir'}),raw('node',99,{name:'Unrelated'})],
   names:'Testwehr; Altwehr; Altes Wehr; Test weir',objects:['node 1']},
  {key:'branches',record:{way_id:10,way_ids:[10,11],relation_id:12,label:'Testbach'},type:'way',id:11,
   raw:[raw('way',10,{name:'Testbach'}),raw('way',11,{name:'Testbach',official_name:'Amtlicher Testbach'}),raw('relation',12,{name:'Testbach'})],
   names:'Testbach; Amtlicher Testbach',objects:['way 10','way 11','relation 12']},
  {key:'passages',record:{object_type:'relation',osm_id:20,label:'Stausee'},type:'relation',id:20,
   raw:[raw('relation',20,{name:'Stausee'})],names:'Stausee',objects:['relation 20']},
  {key:'events',record:{node_id:30,kind:'bridge'},type:'node',id:30,
   raw:[raw('node',30,{bridge:'yes'})],names:null,objects:['node 30']},
  {key:'events',record:{node_id:40,kind:'weir',label:'Legacy'},type:'node',id:40,
   names:null,objects:[]}
];
for (const [index,c] of cases.entries()) {
  const river={events:[],branches:[],passages:[],source_branches:[]};
  river[c.key]=[c.record];
  if (c.raw) river.metadata={osm_objects:c.raw};
  state.selectedRiver=river;
  const target=new DomNode('path'), object=new DomNode('g');
  object.dataset[`osm${c.type[0].toUpperCase()+c.type.slice(1)}Id`]=String(c.id);
  target.objectElement=object;
  elements.diagram.replaceChildren(object);
  if (index%2) {
    let prevented=false;
    elements.diagram.listeners.keydown({target,key:'Enter',preventDefault(){prevented=true;}});
    assert.ok(prevented);
  } else {
    elements.diagram.listeners.click({target});
  }
  assert.equal(state.selectedObject,c.record);
  assert.equal(elements.objectSection.hidden,false);
  assert.equal(elements.objectMetadata.children.length,3);
  const [summary,details,rawDetails]=elements.objectMetadata.children;
  assert.equal(summary.textContent,c.record.label || c.record.kind);
  const rows=new Map();
  for(let i=0;i<details.children.length;i+=2) rows.set(details.children[i].textContent,details.children[i+1]);
  assert.equal(rows.get('Namen in OSM')?.textContent || null,c.names);
  assert.equal(rows.get('OSM-Objekte')?.textContent || '',c.objects.join(', '));
  if (c.objects.length) {
    const references=rows.get('OSM-Objekte').children[0].children.filter(n=>n instanceof DomNode);
    assert.deepEqual(references.map(n=>n.children[0].href), c.objects.map(s=>'https://www.openstreetmap.org/'+s.replace(' ','/')));
  }
  assert.equal(rawDetails.children[1].textContent,JSON.stringify(c.record,null,2));
  // Reopening during a debug refresh must update the panel without scrolling.
  const scrolls=elements.objectSection.scrolled;
  state.debugMode=true;
  context.showObjectMetadata(c.record,river,false);
  assert.equal(elements.objectSection.scrolled,scrolls);
  state.debugMode=false;
}
assert.equal(context.mapLinkUpdates,cases.length*2);

async function verifyImages() {
  assert.deepEqual(metadataApi.osmImageCandidates([
    {wikimedia_commons:'File:Wehr_Übung.jpg'},
    {image:'https://commons.wikimedia.org/wiki/File%3AWehr_%C3%9Cbung.jpg'},
    {image:'https://commons.wikimedia.org/wiki/Special:FilePath/Stauwehr.jpg'},
    {image:'https://upload.wikimedia.org/wikipedia/commons/thumb/a/a1/Tor.jpg/300px-Tor.jpg'},
    {image:'https://commons.wikimedia.org/w/index.php?title=File%3AWeg.jpg'},
    {wikimedia_commons:'Category:Wehre',image:'https://example.org/Wehr.jpg'},
    {image:'https://commons.wikimedia.org.example.org/wiki/File:Fake.jpg'},
    {image:'https://commons.wikimedia.org/wiki/File:%E9.jpg'},
    {image:'File:Title.jpg|Category:Fake'},
  ]), ['Wehr Übung.jpg','Stauwehr.jpg','Tor.jpg','Weg.jpg']);
  const picture = {filename:'Wehr Übung.jpg',width:800,height:600,
    thumbUrl:'https://upload.wikimedia.org/thumb.jpg',
    descriptionUrl:'https://commons.wikimedia.org/wiki/File:Wehr_Übung.jpg',
    artistHtml:'Testfotografin',licenseName:'CC BY-SA 4.0',
    licenseUrl:'https://creativecommons.org/licenses/by-sa/4.0/'};
  const pending = [];
  context.commonsClient = {loadMany(files) {
    return new Promise((resolve, reject)=>pending.push({files:[...files],resolve,reject}));
  }};
  const weir={node_id:1,label:'Testwehr',tags:{image:'File:Objekt.jpg'}};
  const bridge={node_id:2,label:'Testbrücke'};
  const river={name:'Testfluss',metadata:{osm_objects:[
    raw('node',1,{wikimedia_commons:'File:Wehr_Übung.jpg'}),
    raw('node',2,{image:'https://commons.wikimedia.org/wiki/File:Brücke.jpg'}),
    raw('node',3,{image:'File:Fremdes Objekt.jpg'})
  ]}};
  state.selectedRiver=river;
  const waterwayPicture={...picture,filename:'Fluss.jpg',thumbUrl:'https://upload.wikimedia.org/fluss.jpg'};
  const pendingWaterway = context.loadWikidataImage(river,{images:['Fluss.jpg']},state.requestId);
  context.showObjectMetadata(bridge,river,false);
  context.showObjectMetadata(weir,river);
  assert.equal(elements.riverImage.scrolled,1);
  assert.deepEqual(pending.map(({files})=>files), [['Fluss.jpg'],['Brücke.jpg'],['Objekt.jpg','Wehr Übung.jpg']]);
  pending[2].resolve([picture]);
  pending[1].resolve([{...picture,filename:'Brücke.jpg'}]);
  await new Promise(setImmediate);
  const panel=elements.objectMetadata.children;
  assert.deepEqual(panel.map(node=>node.tag), ['p','dl','details']);
  assert.equal(elements.riverImage.children.length,1);
  const figure=elements.riverImage.children[0], [link,caption]=figure.children;
  const photo=link.children[0];
  assert.equal(figure.className,'wikidata-image');
  assert.equal(photo.src,picture.thumbUrl);
  assert.equal(photo.alt,'Testwehr: Bild aus Wikimedia Commons');
  assert.equal(photo.referrerPolicy,'no-referrer');
  assert.equal(link.href,picture.descriptionUrl);
  assert.match(caption.textContent,/Testfotografin.*CC BY-SA 4\.0.*Wikimedia Commons/);
  assert.equal(panel[2].children[1].textContent,JSON.stringify(weir,null,2));
  pending[0].resolve([waterwayPicture]);
  await pendingWaterway;
  assert.equal(elements.riverImage.children[0],figure);
  const shownPhoto=()=>elements.riverImage.children[0]?.children[0].children[0];
  photo.listeners.error();
  assert.equal(shownPhoto().src,waterwayPicture.thumbUrl);
  assert.equal(shownPhoto().alt,'Testfluss: Bild aus Wikimedia Commons');
  context.showObjectMetadata(bridge,river,false);
  pending[3].reject(new Error('Commons unavailable'));
  await new Promise(setImmediate);
  assert.deepEqual(elements.objectMetadata.children.map(node=>node.tag), ['p','dl','details']);
  assert.equal(shownPhoto().src,waterwayPicture.thumbUrl);
  context.showObjectMetadata(weir,river,false);
  ++state.requestId;
  state.selectedRiver=null;
  state.selectedObject=null;
  context.clearSelectedImages();
  pending[4].resolve([picture]);
  await new Promise(setImmediate);
  assert.equal(elements.riverImage.children.length,0);
}
verifyImages().catch(error=>{console.error(error);process.exitCode=1;});
''', str(web / 'app.js'), str(web / 'metadata.js')], check=True)
