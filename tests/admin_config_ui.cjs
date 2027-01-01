// DOM workflow test: settings load, draft preservation, saving, conflicts and read-only files.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this._text = ''; this.value = ''; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; this._text = ''; }
  setAttribute(name, value) { this[name] = value; }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent || '').join(''); }
}
const html = fs.readFileSync(process.argv[2], 'utf8');
const ids = new Map([...html.matchAll(/<([a-z]+)[^>]*\bid="([^"]+)"/g)].map(m => [m[2], new Element(m[1])]));
const document = { getElementById: id => ids.get(id), createElement: tag => new Element(tag), querySelector: () => ({content: 'csrf'}) };
const flatten = element => [element, ...element.children.flatMap(flatten)];
let data = { path: '/repo/build.local.conf', revision: 'r1', read_only: false, warnings: [], fields: [
  {key: 'BUILD_OUTPUT', label: 'Ausgabe', value: 'dist-dach'},
  {key: 'BUILD_ENGINE', label: 'Engine', value: 'rust', choices: ['rust', 'python']},
]};
let posts = [], gets = 0, reject = false;
let regionFailure = false, confirmDeletion = true, rejectDelete = false;
let deletions = [], remote = 42;
async function fetch(url, options = {}) {
  if (url.startsWith('/api/regions')) return {ok:true, json:async () => regionFailure
    ? {regions:[], warning:'Geofabrik offline. Manuelle Eingabe bleibt möglich.'}
    : {regions:[{value:'europe',label:'europe — Europe'}, {value:'europe/dach',label:'europe/dach — Germany, Austria, Switzerland'}]}};
  if (url.startsWith('/api/pbf/status?')) return {ok:true,json:async()=>({local:41,remote})};
  if (url === '/api/jobs') {
    assert.equal(options.headers['X-CSRF-Token'],'csrf');
    const job=JSON.parse(options.body);
    assert.deepEqual(job,{action:'pbf_update',identity:null,options:{name:'dach-latest.osm.pbf',revision:'file-1'}});
    return {ok:true,json:async()=>({...job,id:'update',status:'queued'})};
  }
  if (url === '/api/pbf/delete') {
    assert.equal(options.headers['X-CSRF-Token'],'csrf');
    const body=JSON.parse(options.body); deletions.push(body);
    if (rejectDelete) return {ok:false,status:400,json:async()=>({error:'PBF-Dateien erst nach Abschluss aller Aufträge löschen'})};
    data={...data,pbf_files:[]};
    return {ok:true,json:async()=>({pbf_files:[]})};
  }
  assert.equal(url, '/api/config');
  if (options.method === 'POST') {
    assert.equal(options.headers['X-CSRF-Token'], 'csrf');
    const body = JSON.parse(options.body); posts.push(body);
    if (reject) return {ok: false, status: 409, json: async () => ({error: 'Datei wurde geändert. Neu laden.'})};
    assert.equal(body.revision, data.revision);
    const creating = data.revision === null;
    data = {...data, revision: 'r2', saved: creating || Object.keys(body.updates).length > 0,
      backup: creating ? null : '/repo/config.backup', fields: data.fields.map(f =>
      Object.hasOwn(body.updates,f.key) ? {...f, value:body.updates[f.key], dynamic:false} : f)};
  } else gets++;
  return {ok: true, json: async () => structuredClone(data)};
}
const context = { document, fetch, console, confirm:()=>confirmDeletion };
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), context);
const input = key => flatten(ids.get('config-fields')).find(e => e.name === key);
const save = () => ids.get('config-form').onsubmit({preventDefault() {}});
(async () => {
  await context.FLUSSDIAGRAMME_ADMIN_CONFIG.open();
  assert.equal(gets, 1); assert.equal(input('BUILD_OUTPUT').value, 'dist-dach');
  input('BUILD_OUTPUT').value = 'dist-$(literal)';
  await context.FLUSSDIAGRAMME_ADMIN_CONFIG.open();
  assert.equal(gets, 1); assert.equal(input('BUILD_OUTPUT').value, 'dist-$(literal)');
  await save();
  assert.deepEqual(posts[0], {revision: 'r1', updates: {BUILD_OUTPUT: 'dist-$(literal)'}});
  assert.match(ids.get('config-notice').textContent, /Gespeichert.*Sicherung/);
  await save(); assert.equal(posts.length, 2); assert.deepEqual(posts.at(-1).updates,{});
  assert.match(ids.get('config-notice').textContent, /Keine Änderungen.*Datei: \/repo\/build.local.conf/);
  input('BUILD_OUTPUT').value = 'dist-draft'; reject = true;
  await save();
  assert.match(ids.get('config-notice').textContent, /Datei wurde geändert/);
  assert.equal(input('BUILD_OUTPUT').value, 'dist-draft'); assert.equal(ids.get('config-save').disabled, false);
  reject = false;
  data = {...data, read_only:false, warnings:['Shell-Konfiguration wird nicht ausgeführt.'], fields:[
    {key:'BUILD_OUTPUT',label:'Ausgabe',value:'dist-dach'},
    {key:'BUILD_ENGINE',label:'Engine',value:'',dynamic:true,choices:['rust','python']},
    {key:'BUILD_RUST_COMMAND',label:'Worker',value:'',dynamic:true},
  ]};
  await ids.get('config-reload').onclick();
  assert.equal(input('BUILD_OUTPUT').disabled,false);
  assert.equal(input('BUILD_ENGINE').value,'');
  assert.match(ids.get('config-fields').textContent,/nicht ausgewertet/);
  const unchanged = posts.length;
  await save(); assert.equal(posts.length,unchanged+1); assert.deepEqual(posts.at(-1).updates,{});
  input('BUILD_ENGINE').value='python'; input('BUILD_ENGINE').onchange();
  input('BUILD_ENGINE').value=''; input('BUILD_ENGINE').onchange();
  await save(); assert.equal(posts.length,unchanged+2); assert.deepEqual(posts.at(-1).updates,{});
  input('BUILD_OUTPUT').value='dist-edited';
  await save(); assert.deepEqual(posts.at(-1).updates,{BUILD_OUTPUT:'dist-edited'});
  input('BUILD_RUST_COMMAND').oninput();
  await save(); assert.deepEqual(posts.at(-1).updates,{BUILD_RUST_COMMAND:''});
  data = {...data, pbf_directory:'/repo/var/pbf',pbf_files:[{name:'dach-latest.osm.pbf',bytes:1048576,revision:'file-1'}],
    fields:[{key:'PBF_REGIONS',label:'Extrakte',value:'custom/region',dynamic:false}]};
  await ids.get('config-reload').onclick();
  await new Promise(setImmediate);
  const find = id => flatten(ids.get('config-fields')).find(e => e.id === id);
  const button = text => flatten(ids.get('config-fields')).find(e => e.tag === 'button' && e.textContent === text);
  assert.equal(input('PBF_REGIONS').value,'custom/region');
  assert.equal(find('region-select').children.length,2);
  assert.match(ids.get('config-fields').textContent,/dach-latest.osm.pbf \(1 MiB\)/);
  assert.match(ids.get('config-fields').textContent,/custom\/region: fehlt/);
  find('region-filter').value='switzerland'; find('region-filter').oninput();
  assert.equal(find('region-select').children.length,1);
  button('Hinzufügen').onclick(); button('Hinzufügen').onclick();
  assert.equal(input('PBF_REGIONS').value,'custom/region europe/dach');
  assert.match(ids.get('config-fields').textContent,/europe\/dach: lokal vorhanden/);
  await save(); assert.deepEqual(posts.at(-1).updates,{PBF_REGIONS:'custom/region europe/dach'});
  await new Promise(setImmediate);

  const deleteButton = () => flatten(ids.get('pbf-files-list')).find(e=>e.tag==='button' && e.title.endsWith('löschen'));
  assert.equal(deleteButton().disabled,true);
  await deleteButton().onclick(); assert.equal(deletions.length,0);
  context.FLUSSDIAGRAMME_ADMIN_CONFIG.setBusy(false);
  assert.equal(deleteButton().disabled,false);
  input('PBF_REGIONS').value='europe/france'; input('PBF_REGIONS').oninput();
  const refresh = () => flatten(ids.get('pbf-files-list')).find(e=>e.textContent==='↻');
  assert.match(refresh().className,/available/);
  await refresh().onclick();
  assert.ok(refresh().disabled && deleteButton().disabled);
  assert.match(ids.get('pbf-files-list').textContent,/Warteschlange/);
  remote=41;
  await context.FLUSSDIAGRAMME_ADMIN_CONFIG.setUpdates([{id:'update',status:'completed'}]);
  await new Promise(setImmediate);
  assert.equal(input('PBF_REGIONS').value,'europe/france');
  assert.ok(refresh().disabled && !deleteButton().disabled);
  assert.match(refresh().className,/current/);
  confirmDeletion=false;
  await deleteButton().onclick(); assert.equal(deletions.length,0);
  confirmDeletion=true; rejectDelete=true;
  await deleteButton().onclick();
  assert.match(ids.get('pbf-delete-status').textContent,/Abschluss/);
  assert.equal(input('PBF_REGIONS').value,'europe/france');
  rejectDelete=false;
  await deleteButton().onclick();
  assert.deepEqual(deletions.at(-1),{name:'dach-latest.osm.pbf',revision:'file-1'});
  assert.equal(input('PBF_REGIONS').value,'europe/france');
  assert.match(ids.get('pbf-files-list').textContent,/Keine lokalen PBF-Dateien/);
  assert.match(ids.get('pbf-delete-status').textContent,/Gelöscht/);
  assert.doesNotMatch(ids.get('config-fields').textContent,/lokal vorhanden/);

  regionFailure = true;
  await button('Bereiche aktualisieren').onclick();
  assert.match(ids.get('config-fields').textContent,/offline.*Manuelle Eingabe/);
  assert.equal(button('Hinzufügen').disabled,true);
  assert.equal(input('PBF_REGIONS').disabled,false);
  input('PBF_REGIONS').value='europe';
  await save(); assert.deepEqual(posts.at(-1).updates,{PBF_REGIONS:'europe'});
  data = {...data, path:'/repo/config/build.local.conf', revision:null,
    fields:[{key:'BUILD_OUTPUT',label:'Ausgabe',value:'dist-dach'}, {key:'PBF_REGIONS',label:'Extrakte',value:'europe/dach'}]};
  await ids.get('config-reload').onclick();
  await save();
  assert.deepEqual(posts.at(-1),{revision:null,updates:{BUILD_OUTPUT:'dist-dach',PBF_REGIONS:'europe/dach'}});
  assert.match(ids.get('config-notice').textContent,/Gespeichert: \/repo\/config\/build.local.conf/);
  data = {...data, build_output:'/repo/dist-dach',fields:[{key:'BUILD_OUTPUT',label:'Ausgabe',value:'dist-germany'}]};
  await ids.get('config-reload').onclick();
  button('Ausgabeordner aus --output übernehmen').onclick();
  assert.equal(input('BUILD_OUTPUT').value,'/repo/dist-dach');
  await save(); assert.deepEqual(posts.at(-1).updates,{BUILD_OUTPUT:'/repo/dist-dach'});
  data = {...data, read_only: true, warnings: ['Ungültige Shell-Syntax']};
  await ids.get('config-reload').onclick();
  assert.equal(ids.get('config-save').disabled, true);
  assert.equal(input('BUILD_OUTPUT').disabled, true);
  const count = posts.length; await save(); assert.equal(posts.length, count);
  assert.match(ids.get('config-notice').textContent, /Ungültige Shell-Syntax/);
  console.log('Configuration UI workflow passed.');
})().catch(error => {console.error(error); process.exitCode = 1;});
