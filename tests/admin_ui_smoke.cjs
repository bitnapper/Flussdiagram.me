// DOM unit test with fixtures only: no browser, network or frontend build step.
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  vm = require("node:vm");
class Element {
  constructor(tag) {
    this.tag = tag;
    this.dataset = {};
    this.children = [];
    this.className = "";
    this._text = "";
    this.hidden = false;
    this.disabled = false;
    this.classList = {
      toggle: (name, enabled) => {
        const s = new Set(this.className.split(" ").filter(Boolean));
        enabled ? s.add(name) : s.delete(name);
        this.className = [...s].join(" ");
      },
    };
  }
  append(...items) {
    this.children.push(...items);
  }
  prepend(...items) {
    this.children.unshift(...items);
  }
  replaceChildren(...items) {
    this.children = [...items];
    this._text = "";
  }
  set textContent(value) {
    this._text = String(value);
    this.children = [];
  }
  get textContent() {
    return this._text + this.children.map((c) => c.textContent || "").join("");
  }
  set value(value) {
    this._value = String(value);
  }
  get value() {
    if (this.tag === "select")
      return this.children.some((c) => c.value === this._value)
        ? this._value
        : this.children[0]?.value || "";
    return this._value || "";
  }
  get options() { return this.children; }
  setAttribute(name, value) { this[name] = value; }
  scrollIntoView() { this.scrolled = true; }
  addEventListener(name, fn) {
    this["on" + name] = fn;
  }
}
const html = fs.readFileSync(process.argv[2], "utf8"),
  source = fs.readFileSync(process.argv[3], "utf8");
const ids = new Map(
  [...html.matchAll(/<([a-z]+)[^>]*\bid="([^"]+)"/g)].map((m) => [
    m[2],
    new Element(m[1]),
  ]),
);
class Option extends Element {
  constructor(text, value) {
    super("option");
    this.textContent = text;
    this.value = value;
  }
}
ids
  .get("status")
  .append(new Option("Prüfbedarf", "problems"), new Option("Alle", "all"));
ids.get("source").append(new Option("Alle", ""));
ids.get("build-mode").append(new Option("Inkrementell", "incremental"), new Option("Vollständig", "full"));
const tabs = ["inspect", "jobs", "qa"].map((name) => {
  const e = new Element("button");
  e.dataset = { tab: name };
  return e;
});
function flatten(e) {
  return [e, ...e.children.flatMap(flatten)];
}
const document = {
  getElementById: (id) => ids.get(id),
  createElement: (tag) => new Element(tag),
  querySelector: () => ({ content: "csrf" }),
  querySelectorAll: (selector) =>
    selector === "[data-tab]"
      ? tabs
      : [...ids.values()]
          .flatMap(flatten)
          .filter((e) => e.className.split(" ").includes("record")),
};
const allRows = [
  {
    key: "object:Q2",
    identity: "Q2",
    name: "Radau",
    source: "Build",
    status: "published",
    reason: "",
    bbox: [10, 50, 11, 51],
  },
  {
    key: "object:Q3",
    identity: "Q3",
    name: "Fehlerfall",
    source: "Build",
    status: "error",
    reason: "Kein Hauptlauf",
    bbox: null,
  },
  {
    key: "report:0:0",
    identity: "Q1",
    name: "Hanggraben <script>",
    source: "review.csv",
    status: "review",
    reason: "Prüfen",
    bbox: [10, 50, 11, 51],
  },
];
allRows.push({key: "object:waterbody:Q1", identity: "Q1", entry_id: "waterbody:Q1", name: "Testsee", entity_kind: "waterbody", status: "published", source: "Build", reason: "", bbox: [10,50,11,51]});
let holdJobsOnce = false, releaseJobs = null, holdLogFor = null, releaseLog = null;
let persistenceError = null, historyWarning = null, recoveryWarning = null;
let pollJobs, failJobs = false, controlledPbf = false, releaseStart = null, releaseCancel = null,
  holdStart = false, holdCancel = false, loseStartResponse = false, pbfPosts = 0, cancelIds = [], pbfText = "Sequenz 1";
let jobs = [],
  posted = null,
  geometryCount = 0;
ids.get("qa-view").append(new Option("Offen", "open"), new Option("Ausgeblendet", "hidden"));
let qaErrors = {};
let qaDone = false, qaHidden = false, qaNote = "";
let deferral;
let rejectPbfStart = false, confirmStop = true, rejectStop = false, shutdownPosts = 0;
const result = (data) => ({
  ok: true,
  json: async () => data,
  text: async () => (typeof data === "string" ? data : JSON.stringify(data)),
});
const josmRequests = [];
let josmResult = "ok";
async function fetch(url, options) {
  if (url.startsWith("http://127.0.0.1:8111/load_object?")) {
    josmRequests.push({url, options});
    if (josmResult === "offline") throw new Error("offline");
    return {ok: josmResult === "ok"};
  }
  const path = new URL(url, "http://test.local");
  if (path.pathname === "/api/deferrals") {
    if (options?.method === "POST") {
      deferral = JSON.parse(options.body);
      return result({ok:true});
    }
    return result({revision:"r1", rows:[{id:"Q3",name:"Fehlerfall",category:"other",
      reason:"",note:"",active:!!deferral,status:"pending",...deferral}]});
  }
  if (path.pathname === "/api/quickstatements") {
    if (options?.method === "POST") {
      assert.equal(options.headers["X-CSRF-Token"], "csrf");
      const {id,selected} = JSON.parse(options.body);
      jobs.find(j => j.id === id).qs_added = selected ? new Date().toISOString() : null;
      return result({ok:true});
    }
    return result({count:1,text:"Q1|P403|Q2\n"});
  }
  if (path.pathname === "/api/settings") {
    const settings = {retention_days:6,directory:"/test/dist-admin",cleanup_error:null,recovery_warning:recoveryWarning};
    if (options?.method === "POST") {
      assert.equal(options.headers["X-CSRF-Token"],"csrf");
      assert.deepEqual(JSON.parse(options.body),{retention_days:12});
      settings.retention_days = 12;
    }
    return result(settings);
  }
  if (path.pathname === "/api/shutdown") {
    ++shutdownPosts;
    assert.equal(options.headers["X-CSRF-Token"],"csrf");
    assert.deepEqual(JSON.parse(options.body),{});
    return rejectStop ? {ok:false,status:400,json:async()=>({error:"Konsole nicht beendet: Zuerst Aufträge abschließen"})} : result({ok:true});
  }
  if (path.pathname === "/api/summary")
    return result({
      build: "/test/dist",
      problems: 2,
      counts: { published: 2, error: 1, review: 1 },
      sources: ["Build", "review.csv"],
      warnings: recoveryWarning ? [recoveryWarning] : [],
      recovery_warning: recoveryWarning,
      total: 4,
      unmapped: 1,
      rebuild_enabled: true,
      build_enabled: true,
      upload_enabled: true,
      upload_source: "/test/dist/site",
      pbf_update_enabled: true,
      pbf_directory: "/test/var/pbf",
      pbf_files: [{name:"dach-latest.osm.pbf",bytes:1048576}],
    });
  if (path.pathname === "/api/qa/done") {
    assert.equal(options.headers["X-CSRF-Token"], "csrf");
    assert.deepEqual(JSON.parse(options.body), {revision:"build-1", id:42});
    qaDone = true;
    return result({ok:true});
  }
  if (["/api/qa/hide", "/api/qa/unhide", "/api/qa/note"].includes(path.pathname)) {
    assert.equal(options.headers["X-CSRF-Token"], "csrf");
    const body = JSON.parse(options.body);
    assert.equal(body.revision, "build-1");
    assert.equal(body.id, qaHidden ? "key" : 42);
    if (path.pathname === "/api/qa/note") qaNote = body.note;
    else qaHidden = path.pathname === "/api/qa/hide";
    return result({ok:true});
  }
  if (path.pathname === "/api/qa") {
    if (path.searchParams.get("entry_id") === "waterbody:Q1") return result({
      revision:"build-1", codes:{lake:1}, total:1,
      rows:[{id:80, code:"lake", severity:"warning", message:"See prüfen", identity:"Q1",
        entry_id:"waterbody:Q1", mapped:true, build_status:"published"}],
    });
    if (path.searchParams.get("view") === "hidden") return result({
      revision:"build-1", codes:{missing_water_type:1}, total:qaHidden ? 1 : 0,
      rows:qaHidden ? [{id:"key", present:true, note:qaNote, code:"missing_water_type",
        severity:"warning", message:"Gewässertyp fehlt"}] : [],
    });
    if (qaHidden) return result({revision:"build-1", codes:{missing_water_type:0}, total:0, rows:[]});
    const filtered = path.searchParams.get("code") === "missing_water_type";
    return result({
      revision: "build-1", state_errors: qaErrors,
      codes: {missing_water_type: qaDone ? 0 : 1, broken: 50},
      total: filtered ? (qaDone ? 0 : 1) : 51,
      rows: qaDone ? [] : [{id:42, code: "missing_water_type", source: "structure", severity: "warning",
        object_type: "way", osm_id: 42, message: "Gewässertyp fehlt", identity: "W42",
        details: {natural: "water"}}],
    });
  }
  if (path.pathname === "/api/records") {
    let rows = allRows.filter(
      (r) =>
        (path.searchParams.get("status") === "all" ||
          r.status !== "published") &&
        r.name
          .toLowerCase()
          .includes((path.searchParams.get("q") || "").toLowerCase()),
    );
    return result({
      total: rows.length,
      unmapped: rows.filter((r) => !r.bbox).length,
      rows,
      bbox: [10, 50, 11, 51],
    });
  }
  if (path.pathname === "/api/map")
    return result({
      features: [
        {
          geometry: { coordinates: [10.5, 50.5] },
          properties: {
            count: 1,
            key: "report:0:0",
            name: "Hanggraben",
            status: "review",
          },
        },
      ],
    });
  if (path.pathname === "/api/object" && path.searchParams.get("key") === "object:Q3")
    return result({
      ...allRows[1], entry_id:"Q3",
      reason: "Kein nutzbarer Hauptlauf gefunden",
      explanation: "In den geladenen Daten wurde kein nutzbarer Linienabschnitt gefunden.",
      technical_reason: "No main-river edges were found",
      entry: { osm_relation_ids: [99], osm_way_ids: [101], osm_node_ids: [42] },
      artifacts: {},
    });
  if (path.pathname === "/api/object" && path.searchParams.get("key") === "object:waterbody:Q1")
    return result({...allRows[3], qa_counts:{warning:1}, entry: {entity_kind: "waterbody"}, artifacts: {
      river_json: "/artifact/waterbody:Q1/river_json", geojson: "/artifact/waterbody:Q1/geojson"
    }});
  if (path.pathname === "/api/object")
    return result({
      ...allRows[2],
      entry: { osm_relation_ids: [9] },
      artifacts: {
        river_json: "/artifact/Q1/river_json",
        svg: "/artifact/Q1/svg",
        geojson: "/artifact/Q1/geojson",
      },
    });
  if (path.pathname === "/api/cancel" && options?.method === "POST") {
    assert.equal(options.headers["X-CSRF-Token"], "csrf");
    const id = JSON.parse(options.body).id;
    cancelIds.push(id);
    if (holdCancel) await new Promise(resolve => { releaseCancel = resolve; });
    jobs.find(job => job.id === id).cancel_requested = true;
    return result({ok:true});
  }
  if (path.pathname === "/api/jobs" && options?.method === "POST") {
    assert.equal(options.headers["X-CSRF-Token"], "csrf");
    posted = JSON.parse(options.body);
    if (posted.action === "pbf_update" && rejectPbfStart)
      return {ok:false,status:400,json:async () => ({error:"Zuerst PBF_REGIONS unter Build-Einstellungen speichern"})};
    if (posted.action === "pbf_update" && controlledPbf) {
      ++pbfPosts;
      if (holdStart) await new Promise(resolve => { releaseStart = resolve; });
      const job = {...posted, id: String(1000 + pbfPosts).padStart(32, "0"),
        status: "queued", created: new Date().toISOString(), files: []};
      jobs.unshift(job);
      if (loseStartResponse) { loseStartResponse = false; throw new Error("lost POST response"); }
      return result(job);
    }
    const id = String.fromCharCode(97 + jobs.length).repeat(32);
    if (["publish", "publish_svg"].includes(posted.action)) {
      const source = jobs.find(j => j.id === posted.options.source_job);
      source.published = new Date().toISOString();
      source.can_publish = false;
      source.can_publish_svg = false;
    }
    jobs.unshift({
      ...posted, id, status: "completed", created: new Date().toISOString(),
      can_publish: posted.action === "rebuild",
      can_publish_svg: posted.action === "svg",
      regions: posted.action === "pbf_update" ? ["europe/dach"] : undefined,
      files: posted.action === "publish" ? ["published.json"] : ["preview.svg"],
    });
    return result(jobs[0]);
  }
  if (path.pathname === "/api/jobs") {
    if (failJobs) throw new Error("fixture status unavailable");
    if (holdJobsOnce) {
      holdJobsOnce = false;
      const snapshot = JSON.parse(JSON.stringify(jobs));
      await new Promise(resolve => { releaseJobs = resolve; });
      return result({jobs:snapshot, persistence_error:null});
    }
    return result({jobs, persistence_error:persistenceError, history_warning:historyWarning, recovery_warning:recoveryWarning, cleanup_error:null});
  }
  if (path.pathname.endsWith("output.log") && controlledPbf) {
    const body = pbfText;
    if (holdLogFor && path.pathname.includes(holdLogFor)) {
      holdLogFor = null;
      await new Promise(resolve => { releaseLog = resolve; });
    }
    return result(body);
  }
  if (path.pathname.endsWith("output.log")) return result("SVG: geschrieben");
  if (path.pathname.endsWith("geojson"))
    return result({ type: "FeatureCollection", features: [] });
  throw new Error("Unexpected fixture request " + url);
}
const map = {
  setView() {
    return this;
  },
  on() {
    return this;
  },
  getBounds: () => ({
    getWest: () => 10,
    getEast: () => 11,
    getSouth: () => 50,
    getNorth: () => 51,
  }),
  getZoom: () => 9,
  fitBounds() {
    return this;
  },
  invalidateSize() {},
};
const layer = () => ({
  addTo() {
    return this;
  },
  clearLayers() {
    return this;
  },
  bindTooltip() {
    return this;
  },
  on() {
    return this;
  },
});
const L = {
  map: () => map,
  tileLayer: layer,
  layerGroup: layer,
  circleMarker: layer,
  geoJSON: () => {
    geometryCount++;
    return layer();
  },
};
const context = {
  document,
  confirm: () => confirmStop,
  L,
  fetch,
  Option,
  URLSearchParams,
  setInterval: fn => { pollJobs = fn; return 0; },
  setTimeout: (fn) => setImmediate(fn),
  clearTimeout: clearImmediate,
};
vm.createContext(context);
const editorPath = require("node:path").resolve(process.argv[3], "../../web/osm-editor.js");
vm.runInContext(fs.readFileSync(editorPath, "utf8"), context);
vm.runInContext(source, context);
const pause = () => new Promise((r) => setImmediate(r));
async function until(predicate) {
  for (let i = 0; i < 100; i++) {
    if (predicate()) return;
    await pause();
  }
  throw new Error(
    "Fixture UI did not reach expected state: " +
      ids.get("notice").textContent +
      "; status=" +
      ids.get("status").value +
      "; rows=" +
      ids.get("record-list").children.length,
  );
}
(async () => {
  await until(() => ids.get("record-list").children.length === 2);
  tabs.find(e => e.dataset.tab === "qa").onclick();
  await until(() => ids.get("qa-list").children.length === 1);
  assert.match(ids.get("qa-list").textContent, /Gewässertyp fehlt/);
  assert.equal(flatten(ids.get("qa-list")).find(e => e.tag === "a").href, "https://www.openstreetmap.org/way/42");
  assert.equal(josmRequests.length, 0);
  const josm = async record => {
    const start = josmRequests.length;
    for (const group of flatten(record).filter(e => e.className === "qa-object")) {
      assert.equal(group.children.filter(e => e.tag === "a").length, 1);
      for (const button of group.children.filter(e => e.tag === "button")) {
        const pending = button.onclick();
        assert.ok(button.disabled);
        await pending;
        assert.ok(!button.disabled);
        assert.match(group.textContent, /An JOSM gesendet/);
      }
    }
    return josmRequests.slice(start).map(({url, options}) => {
      assert.equal(options.credentials, "omit");
      assert.equal(options.redirect, "error");
      assert.equal(options.cache, "no-store");
      return new URL(url).search;
    });
  };
  assert.deepEqual(await josm(ids.get("qa-list")), ["?objects=w42"]);
  const grouped = context.qaRecord({object_type:"way", osm_id:42, rivers:[
    {entry_id:"Q1", identity:"Q1", name:"Bach", mapped:true},
    {entry_id:"Q3", identity:"Q3", name:"Graben", mapped:false}
  ]});
  assert.match(grouped.textContent, /2 betroffene Gewässer/);
  assert.match(grouped.textContent, /Bach · Q1.*Auf Karte zeigen/);
  assert.match(grouped.textContent, /Graben · Q3.*In Prüfliste zeigen/);
  assert.match(grouped.textContent, /Für alle erledigt/);
  assert.match(grouped.textContent, /Für alle dauerhaft ausblenden/);
  assert.deepEqual(await josm(grouped), ["?objects=w42"]);
  const ambiguous = context.qaRecord({code:"ambiguous_waterway_identity", identity:"W53045699",
    object_type:"way", osm_id:53045699, details:{natural:"water", waterway:"ditch"}});
  assert.equal(flatten(ambiguous).find(e => e.tag === "a").href, "https://www.openstreetmap.org/way/53045699");
  assert.deepEqual(await josm(ambiguous), ["?objects=w53045699"]);
  assert.deepEqual(await josm(context.qaRecord({code:"disconnected_main_relation", identity:"Q1",
    details:{relation_ids:[9,17]}})), [
    "?objects=r9&relation_members=false", "?objects=r9&relation_members=true",
    "?objects=r17&relation_members=false", "?objects=r17&relation_members=true"
  ]);
  const relation = context.qaRecord({object_type:"relation", osm_id:123, details:{
    relation_ids:[123,456], way_id:123, members:[{object_type:"node", osm_id:7}]
  }});
  assert.deepEqual(await josm(relation), [
    "?objects=r123&relation_members=false", "?objects=r123&relation_members=true",
    "?objects=r456&relation_members=false", "?objects=r456&relation_members=true",
    "?objects=w123", "?objects=n7"
  ]);
  assert.deepEqual(await josm(context.qaRecord({details:{parent_relation_id:88}})),
    ["?objects=r88&relation_members=false", "?objects=r88&relation_members=true"]);
  assert.deepEqual(await josm(context.qaRecord({object_type:"way", osm_id:-1,
    details:{relation_ids:[0, "4&bad", null, 2 ** 54]}})), []);
  assert.deepEqual(await josm(context.qaRecord({identity:"R123"})),
    ["?objects=r123&relation_members=false", "?objects=r123&relation_members=true"]);
  assert.deepEqual(await josm(context.qaRecord({identity:"Q123"})), []);
  const many = context.qaRecord({details:{way_ids:[1,2,3,4,5]}});
  assert.equal((await josm(many)).length, 4);
  const more = many.children.find(e => e.ontoggle);
  more.open = true;
  more.ontoggle();
  assert.equal((await josm(many))[4], "?objects=w5");
  const send = flatten(relation).find(e => e.textContent === "Mit Mitgliedern laden");
  josmResult = "offline";
  await send.onclick();
  assert.match(relation.textContent, /JOSM nicht erreichbar/);
  josmResult = "rejected";
  await send.onclick();
  assert.match(relation.textContent, /JOSM hat den Aufruf abgelehnt/);
  assert.ok(!send.disabled);
  josmResult = "ok";
  await ids.get("qa-next").onclick();
  assert.match(ids.get("qa-count").textContent, /51–51/);
  ids.get("qa-code").value = "missing_water_type";
  await ids.get("qa-code").onchange();
  assert.match(ids.get("qa-count").textContent, /1–1 von 1/);
  assert.ok(ids.get("qa-next").disabled && ids.get("qa-back").disabled);
  const qaButton = text => flatten(ids.get("qa-list")).find(e => e.tag === "button" && e.textContent === text);
  qaErrors = {hidden:"qa-hidden.json beschädigt"};
  await ids.get("qa-code").onchange();
  assert.equal(ids.get("qa-state-warning").hidden, false);
  assert.match(ids.get("qa-state-warning").textContent, /qa-hidden.json/);
  assert.equal(qaButton("Erledigt").disabled, false);
  assert.equal(qaButton("Dauerhaft ausblenden").disabled, true);
  qaErrors = {done:"qa-done.json beschädigt"};
  await ids.get("qa-code").onchange();
  assert.equal(qaButton("Erledigt").disabled, true);
  assert.equal(qaButton("Dauerhaft ausblenden").disabled, false);
  qaErrors = {};
  await qaButton("Dauerhaft ausblenden").onclick();
  assert.equal(ids.get("qa-state-warning").hidden, true);
  assert.equal(ids.get("qa-list").children.length, 0);
  ids.get("qa-view").value = "hidden";
  await ids.get("qa-view").onchange();
  assert.equal(ids.get("qa-list").children[0].tag, "h3");
  assert.equal(ids.get("qa-list").children[0].textContent, "missing_water_type");
  flatten(ids.get("qa-list")).find(e => e.tag === "input").value = "Geprüft";
  await qaButton("Notiz speichern").onclick();
  assert.equal(qaNote, "Geprüft");
  await qaButton("Wieder einblenden").onclick();
  assert.equal(ids.get("qa-list").children.length, 0);
  ids.get("qa-view").value = "open";
  await ids.get("qa-view").onchange();
  ids.get("qa-code").value = "missing_water_type";
  await ids.get("qa-code").onchange();
  await flatten(ids.get("qa-list")).find(e => e.tag === "button" && e.textContent === "Erledigt").onclick();
  assert.equal(ids.get("qa-list").children.length, 0);
  assert.match(ids.get("qa-count").textContent, /Keine passenden offenen Befunde/);
  assert.equal(ids.get("qa-code").value, "missing_water_type");
  tabs.find(e => e.dataset.tab === "jobs").onclick();
  await until(() => ids.get("job-retention-days").value === "6");
  assert.equal(ids.get("job-retention-days").value,"6");
  assert.match(ids.get("job-directory").textContent,/dist-admin/);
  ids.get("job-retention-days").value = "12";
  await ids.get("job-retention-form").onsubmit({preventDefault(){}});
  assert.equal(ids.get("job-retention-days").value,"12");
  assert.match(ids.get("job-retention-notice").textContent,/gespeichert.*bereinigt/);
  recoveryWarning = "Bereinigung pausiert. Neueste Notfallsicherung: jobs-recovery-test.json";
  await ids.get("job-retention-form").onsubmit({preventDefault(){}});
  assert.match(ids.get("job-retention-notice").textContent,/gespeichert.*pausiert.*jobs-recovery/);
  assert.doesNotMatch(ids.get("job-retention-notice").textContent,/wurden bereinigt/);
  await context.summary();
  assert.equal(ids.get("notice").textContent, recoveryWarning);
  ids.get("job-retention-days").value = "17";
  context.notice("Anderer Hinweis");
  recoveryWarning = null;
  await pollJobs();
  assert.doesNotMatch(ids.get("job-retention-notice").textContent,/pausiert|wurden bereinigt/);
  assert.equal(ids.get("notice").textContent, "Anderer Hinweis");
  recoveryWarning = "Bereinigung pausiert. Neueste Notfallsicherung: neu.json";
  await pollJobs();
  assert.match(ids.get("job-retention-notice").textContent,/neu.json/);
  assert.match(ids.get("notice").textContent,/Anderer Hinweis.*neu.json/);
  recoveryWarning = null;
  await pollJobs();
  assert.equal(ids.get("notice").textContent, "Anderer Hinweis");
  assert.equal(ids.get("job-retention-days").value, "17");
  assert.match(ids.get("result-count").textContent, /2 Treffer/);
  const failed = ids.get("record-list").children.find(e => e.textContent.includes("Fehlerfall"));
  await failed.onclick();
  assert.match(ids.get("detail").textContent, /Kein nutzbarer Hauptlauf gefunden/);
  assert.match(ids.get("detail").textContent, /No main-river edges were found/);
  for (const path of ["relation/99", "way/101", "node/42"])
    assert.ok(flatten(ids.get("detail")).some(e => e.href === "https://www.openstreetmap.org/" + path));
  assert.ok(!flatten(ids.get("detail")).some(e => e.textContent === "SVG neu erzeugen (Vorschau)"));
  ids.get("deferral-category").append(new Option("Sonstiges","other"));
  flatten(ids.get("detail")).find(e => e.textContent === "Gewässer zurückstellen").onclick();
  await until(() => ids.get("deferral-title").textContent.includes("Fehlerfall"));
  ids.get("deferral-note").value = "Privat";
  ids.get("deferral-reason").value = "Sonderfall";
  await ids.get("deferral-form").onsubmit({preventDefault(){}});
  assert.equal(deferral.id, "Q3");
  assert.match(ids.get("deferral-list").textContent, /Notiz · Privat/);
  context.tab("inspect");
  const recalculate = flatten(ids.get("detail")).find(e => e.tag === "button" && e.textContent === "Aus PBF neu berechnen");
  await recalculate.onclick();
  assert.equal(posted.action, "rebuild");
  assert.equal(posted.identity, "Q3");
  const adopt = flatten(ids.get("job-list")).find(e => e.tag === "button" && e.textContent === "Geprüftes Ergebnis übernehmen");
  assert.ok(adopt);
  await adopt.onclick();
  assert.equal(posted.action, "publish");
  assert.equal(posted.options.source_job, "a".repeat(32));
  assert.match(ids.get("job-list").textContent, /In den Build übernommen/);
  const row = ids
    .get("record-list")
    .children.find((e) => e.textContent.includes("Hanggraben"));
  await row.onclick();
  assert.match(ids.get("detail").textContent, /Hanggraben <script>/);
  assert.equal(geometryCount, 1);
  const button = flatten(ids.get("detail")).find(
    (e) => e.tag === "button" && e.textContent === "SVG neu erzeugen (Vorschau)",
  );
  await button.onclick();
  assert.equal(posted.action, "svg");
  assert.equal(posted.identity, "Q1");
  assert.equal(posted.options.layout, "metro");
  assert.equal(ids.get("jobs").hidden, false);
  assert.match(
    ids.get("job-list").textContent,
    /Fertig/,
    ids.get("notice").textContent,
  );
  await flatten(ids.get("job-list"))
    .find((e) => e.tag === "button" && e.textContent === "Protokoll")
    .onclick();
  await until(() => ids.get("job-log").textContent.includes("SVG"));
  assert.match(ids.get("job-log").textContent, /SVG/);
  ids.get("search").value = "Radau";
  ids.get("search").oninput();
  await until(() =>
    ids.get("result-count").textContent.startsWith("0 Treffer"),
  );
  ids.get("status").value = "all";
  ids.get("status").onchange();
  await until(() =>
    ids.get("result-count").textContent.startsWith("1 Treffer"),
  );
  assert.match(ids.get("record-list").textContent, /Radau/);
  // The update action uses the same queue and log UI without client-supplied regions.
  assert.equal(ids.get("pbf-update").disabled, false);
  assert.match(ids.get("pbf-target").textContent, /\/test\/var\/pbf/);
  assert.match(ids.get("pbf-target").textContent, /dach-latest.osm.pbf/);
  await ids.get("pbf-update").onclick();
  assert.equal(posted.action, "pbf_update");
  assert.equal(posted.identity, null);
  assert.deepEqual(posted.options, {});
  assert.match(ids.get("job-list").textContent, /PBF aktualisieren · europe\/dach/);
  assert.equal(ids.get("build-start").disabled, false);
  await ids.get("build-start").onclick();
  assert.equal(posted.action, "build");
  assert.equal(posted.options.mode, "incremental");
  ids.get("build-mode").value = "full";
  ids.get("build-mode").onchange();
  assert.equal(ids.get("build-start").disabled, true);
  const beforeFull = posted;
  await ids.get("build-start").onclick();
  assert.equal(posted, beforeFull);
  ids.get("build-replace").checked = true;
  ids.get("build-replace").onchange();
  await ids.get("build-start").onclick();
  assert.equal(posted.options.mode, "full");
  assert.equal(posted.options.replace, true);
  assert.equal(ids.get("build-replace").checked, false);
  assert.equal(ids.get("build-start").disabled, true);
  assert.match(ids.get("job-list").textContent, /Vollständiger Build/);
  ids.get("search").value = "";
  ids.get("search").oninput();
  await until(() => ids.get("record-list").children.length === 4);
  await ids.get("record-list").children.find(e => e.textContent.includes("Testsee")).onclick();
  const qaOpen = flatten(ids.get("detail")).find(e => e.tag === "button" && e.textContent.startsWith("QA-Befunde anzeigen"));
  assert.match(qaOpen.textContent, /1 Warnung/);
  qaOpen.onclick();
  await until(() => ids.get("qa-list").textContent.includes("See prüfen"));
  assert.match(ids.get("qa-list").textContent, /Build: Veröffentlicht/);
  assert.match(ids.get("qa-scope").textContent, /Testsee/);
  await qaButton("Auf Karte zeigen").onclick();
  assert.ok(ids.get("qa").hidden && !ids.get("inspect").hidden);
  assert.match(ids.get("detail").textContent, /Testsee/);
  assert.equal(ids.get("status").value, "all");
  const lakeSvg = flatten(ids.get("detail")).find(e => e.tag === "button" && e.textContent === "SVG neu erzeugen (Vorschau)");
  assert.ok(lakeSvg);
  assert.ok(!flatten(ids.get("detail")).some(e => e.tag === "label" && e.textContent === "Layout"));
  const lakeRebuild = flatten(ids.get("detail")).find(e => e.tag === "button" && e.textContent === "Aus PBF neu berechnen");
  assert.ok(lakeRebuild);
  await lakeRebuild.onclick();
  assert.equal(posted.action, "rebuild");
  assert.equal(posted.identity, "waterbody:Q1");
  assert.deepEqual(posted.options, {});
  await lakeSvg.onclick();
  assert.equal(posted.action, "svg");
  assert.equal(posted.identity, "waterbody:Q1");
  assert.deepEqual(posted.options, {});
  const svgAdopt = flatten(ids.get("job-list")).find(e => e.tag === "button" && e.textContent === "SVG in Build übernehmen");
  assert.ok(svgAdopt);
  await svgAdopt.onclick();
  assert.equal(posted.action, "publish_svg");
  assert.equal(posted.identity, "waterbody:Q1");

  await ids.get("upload-check").onclick();
  assert.equal(posted.action, "upload");
  assert.equal(posted.identity, null);
  assert.deepEqual(posted.options, {dry_run:true});
  await ids.get("upload-start").onclick();
  assert.deepEqual(posted.options, {dry_run:false});
  const activeUpload = {id:"e".repeat(32),action:"upload",identity:null,options:{dry_run:false},
    status:"running",created:new Date().toISOString(),files:[]};
  jobs.unshift(activeUpload);
  await pollJobs();
  assert.equal(ids.get("upload-start").disabled,true);
  assert.equal(ids.get("upload-check").disabled,true);
  assert.match(ids.get("upload-status").textContent,/Läuft/);
  const beforeUpload = posted;
  await ids.get("upload-start").onclick();
  assert.equal(posted,beforeUpload);
  activeUpload.status = "completed";
  await pollJobs();
  assert.equal(ids.get("upload-start").disabled,false);

  // A failed status request blocks uploads, shows its actual cause and recovers
  // on the next successful poll even when the completed job list is unchanged.
  failJobs = true;
  await pollJobs();
  assert.equal(ids.get("upload-start").disabled, true);
  assert.equal(ids.get("upload-check").disabled, true);
  assert.match(ids.get("upload-status").textContent, /\/api\/jobs: fixture status unavailable/);
  assert.match(ids.get("pbf-status").textContent, /\/api\/jobs: fixture status unavailable/);
  const beforeUnknownUpload = posted;
  await ids.get("upload-start").onclick();
  assert.equal(posted, beforeUnknownUpload);
  failJobs = false;
  await pollJobs();
  assert.equal(ids.get("upload-start").disabled, false);
  assert.equal(ids.get("upload-check").disabled, false);
  assert.doesNotMatch(ids.get("upload-status").textContent, /fixture status unavailable/);

  // Restore an already queued update and retain the cancel control across summary refreshes.
  controlledPbf = true;
  const queued = {id:"f".repeat(32), action:"pbf_update", identity:null, options:{}, status:"queued",
    created:new Date().toISOString(), files:[]};
  jobs.unshift(queued);
  await pollJobs();
  assert.equal(ids.get("pbf-update").textContent, "Abbrechen");
  assert.equal(ids.get("pbf-update").disabled, false);
  assert.match(ids.get("pbf-status").textContent, /wartet/);
  assert.equal(ids.get("pbf-progress").hidden, false);
  queued.status = "running";
  pbfText = "20% geladen\r21% geladen\nSequenz 42";
  await pollJobs();
  assert.match(ids.get("pbf-status").textContent, /läuft/);
  assert.match(ids.get("pbf-log").textContent, /21% geladen/);
  queued.returncode = 0;
  await pollJobs();
  assert.match(ids.get("job-list").textContent, /Nachverarbeitung läuft/);
  assert.match(ids.get("active-tasks").textContent, /Nachverarbeitung/);
  assert.ok(ids.get("pbf-update").disabled);
  assert.doesNotMatch(ids.get("job-list").textContent, /Abbrechen/);
  delete queued.returncode;
  await pollJobs();
  pbfText = "Sequenz 43";
  await pollJobs(); // unchanged job JSON still refreshes the live log
  assert.match(ids.get("pbf-log").textContent, /Sequenz 43/);
  const liveLog = ids.get("pbf-log");
  liveLog.scrollHeight = 500; liveLog.clientHeight = 100; liveLog.scrollTop = 400;
  pbfText = "Sequenz 44"; await pollJobs();
  assert.equal(liveLog.scrollTop, 500); // follow the latest output while at the end
  liveLog.scrollTop = 20; pbfText = "Sequenz 45"; await pollJobs();
  assert.equal(liveLog.scrollTop, 20); // preserve the user's earlier reading position
  assert.equal(ids.get("pbf-update").textContent, "Abbrechen");

  holdCancel = true;
  const cancelling = ids.get("pbf-update").onclick();
  await until(() => releaseCancel !== null);
  assert.equal(ids.get("pbf-update").disabled, true);
  assert.match(ids.get("pbf-update").textContent, /Abbruch/);
  await ids.get("pbf-update").onclick();
  assert.deepEqual(cancelIds, [queued.id]);
  releaseCancel(); await cancelling;
  assert.equal(ids.get("pbf-update").disabled, true);
  assert.match(ids.get("pbf-status").textContent, /Abbruch angefordert/);
  queued.status = "cancelled";
  await pollJobs();
  assert.equal(ids.get("pbf-update").disabled, false);
  assert.equal(ids.get("pbf-update").textContent, "PBF aktualisieren");
  assert.match(ids.get("pbf-status").textContent, /Abgebrochen/);
  assert.equal(ids.get("pbf-progress").hidden, true);

  // Double clicks cannot create duplicate jobs while the first POST is pending.
  holdStart = true;
  const starting = ids.get("pbf-update").onclick();
  await until(() => releaseStart !== null);
  await ids.get("pbf-update").onclick();
  assert.equal(pbfPosts, 1);
  assert.equal(ids.get("pbf-update").disabled, true);
  releaseStart(); await starting; holdStart = false;
  const active = jobs[0];
  assert.equal(ids.get("pbf-update").textContent, "Abbrechen");
  assert.equal(ids.get("pbf-update").disabled, false);
  failJobs = true; await pollJobs();
  assert.equal(ids.get("pbf-update").textContent, "Abbrechen");
  assert.match(ids.get("pbf-status").textContent, /nicht abrufbar/);
  failJobs = false;
  for (const status of ["completed", "failed", "interrupted"]) {
    active.status = status; await pollJobs();
    assert.equal(ids.get("pbf-update").disabled, false);
    assert.equal(ids.get("pbf-progress").hidden, true);
    assert.match(ids.get("pbf-status").textContent, new RegExp(
      status === "completed" ? "Fertig" : status === "failed" ? "Fehlgeschlagen" : "Unterbrochen"));
  }
  // Unknown idle status must not allow another start until reconciliation succeeds.
  failJobs = true; await pollJobs();
  assert.equal(ids.get("pbf-update").disabled, true);
  failJobs = false; await pollJobs();
  loseStartResponse = true;
  await ids.get("pbf-update").onclick();
  assert.equal(pbfPosts, 2);
  assert.equal(ids.get("pbf-update").textContent, "Abbrechen");
  assert.equal(ids.get("pbf-update").disabled, false);


  // A late earlier status response cannot undo a newer completed state.
  jobs[0].status = "running"; await pollJobs();
  holdJobsOnce = true;
  const oldPoll = pollJobs();
  await until(() => releaseJobs !== null);
  jobs[0].status = "completed"; await pollJobs();
  assert.equal(ids.get("pbf-update").textContent, "PBF aktualisieren");
  releaseJobs(); await oldPoll;
  assert.equal(ids.get("pbf-update").textContent, "PBF aktualisieren");

  // A late log response for a previous job cannot replace the current job's log.
  jobs[0].status = "running";
  holdLogFor = jobs[0].id; pbfText = "old job progress";
  const oldLogPoll = pollJobs();
  await until(() => releaseLog !== null);
  jobs[0].status = "completed";
  const newest = {...queued, id:"e".repeat(32), status:"running", cancel_requested:false};
  jobs.unshift(newest); pbfText = "new job progress";
  await pollJobs();
  assert.match(ids.get("pbf-log").textContent, /new job progress/);
  releaseLog(); await oldLogPoll;
  assert.match(ids.get("pbf-log").textContent, /new job progress/);
  assert.equal(ids.get("pbf-update").textContent, "Abbrechen");

  // A rejected start must retain its actionable error across successful idle polls.
  for (const job of jobs) if (job.action === "pbf_update") job.status = "completed";
  await pollJobs();
  rejectPbfStart = true;
  const startsBefore = pbfPosts;
  await ids.get("pbf-update").onclick();
  assert.equal(pbfPosts,startsBefore);
  assert.match(ids.get("pbf-status").textContent,/fehlgeschlagen.*PBF_REGIONS/);
  await pollJobs();
  assert.match(ids.get("pbf-status").textContent,/fehlgeschlagen.*PBF_REGIONS/);
  assert.doesNotMatch(ids.get("pbf-status").textContent,/Kein PBF-Update aktiv/);
  rejectPbfStart = false;
  await ids.get("pbf-update").onclick();
  assert.match(ids.get("pbf-status").textContent,/wartet|läuft/);
  assert.doesNotMatch(ids.get("pbf-status").textContent,/PBF_REGIONS/);
  assert.equal(ids.get("pbf-update").textContent,"Abbrechen");


  // The chosen export stays in place when it moves between job groups.
  await context.submit(new Element("button"), "tributaries", "Q1");
  const focus = ids.get("export-focus");
  assert.ok(focus.scrolled && !focus.hidden);
  assert.match(focus.textContent, /Wikidata-Export · Q1/);
  const exported = jobs[0];
  Object.assign(exported, {status:"running",files:[],water_name:"Testfluss"});
  await pollJobs();
  assert.ok(focus.textContent.includes("Wikidata-Export · Testfluss (Q1)"));
  assert.ok(ids.get("active-tasks").textContent.includes("Testfluss (Q1)"));
  assert.ok(ids.get("log-title").textContent.includes("Testfluss (Q1)"));
  assert.equal(context.jobWaterLabel({identity:"waterbody:Q1",water_name:"Testsee"}), "Testsee (Q1)");
  focus.scrolled = false;
  await ids.get("active-tasks").children.find(e => e.textContent.includes("Wikidata-Export")).onclick();
  assert.ok(focus.scrolled);
  Object.assign(exported, {status:"completed",files:["statements.qs"],qs_count:0});
  await pollJobs();
  assert.match(focus.textContent, /Keine QuickStatements/);
  assert.doesNotMatch(focus.textContent, /QuickStatements anzeigen|Zur Sammlung/);
  exported.qs_count = 1;
  await pollJobs();
  assert.match(focus.textContent, /1 Befehl/);
  await flatten(focus).find(e => e.textContent === "+ Zur Sammlung").onclick();
  assert.match(ids.get("qs-heading").textContent, /1 Export/);
  assert.ok(ids.get("qs-items").textContent.includes("Testfluss (Q1)"));
  await ids.get("qs-combine").onclick();
  assert.equal(ids.get("qs-text").value, "Q1|P403|Q2\n");
  await flatten(ids.get("qs-items")).find(e => e.textContent === "Entfernen").onclick();
  assert.ok(ids.get("qs-output").hidden && ids.get("qs-combine").disabled);

  exported.review_source = "review.csv";
  await pollJobs();
  ids.get("record-list").scrollTop = 450;
  await flatten(focus).find(e => e.textContent === "Prüfliste dieses Auftrags öffnen").onclick();
  assert.ok(ids.get("inspect").scrolled);
  assert.equal(ids.get("source").value, "review.csv");
  assert.equal(ids.get("record-list").scrollTop, 0);

  // Header exposes all active tasks on every tab; failures are a separate group.
  for (const job of jobs) job.status = "completed";
  const buildTask = {id:"1".repeat(32),action:"build",options:{mode:"incremental"},
    status:"running",created:new Date().toISOString(),files:[]};
  const uploadTask = {id:"2".repeat(32),action:"upload",options:{dry_run:true},
    status:"queued",created:new Date().toISOString(),files:[]};
  const failedTask = {id:"3".repeat(32),action:"build",options:{mode:"full"},
    status:"failed",error:"fixture build failed",created:new Date().toISOString(),files:[]};
  jobs.unshift(buildTask,uploadTask,failedTask);
  await pollJobs();
  persistenceError = "Auftragsbestand nicht gespeichert";
  await pollJobs();
  assert.match(ids.get("task-status").textContent,/2 Aufträge aktiv.*nicht gespeichert/);
  historyWarning = "jobs.json extern geändert";
  await pollJobs();
  assert.match(ids.get("task-status").textContent,/2 Aufträge aktiv.*jobs.json.*noch nicht gespeichert/);
  assert.doesNotMatch(ids.get("task-status").textContent,/versucht erneut/);
  persistenceError = null;
  await pollJobs();
  assert.match(ids.get("task-status").textContent,/jobs.json extern geändert/);
  historyWarning = null;
  await pollJobs();
  assert.equal(ids.get("task-status").textContent,"2 Aufträge aktiv");
  assert.equal(ids.get("console-stop").disabled,true);
  await ids.get("console-stop").onclick(); assert.equal(shutdownPosts,0);
  assert.match(ids.get("active-tasks").textContent,/Inkrementeller Build.*Läuft/);
  assert.match(ids.get("active-tasks").textContent,/Upload prüfen.*Wartend/);
  assert.match(ids.get("job-list").textContent,/Laufend & wartend/);
  assert.match(ids.get("job-list").textContent,/Fehlgeschlagen & unterbrochen/);
  const failedCard = flatten(ids.get("job-list")).find(e => e.tag === "article" && e.className.includes("failed"));
  assert.match(failedCard.textContent,/fixture build failed/);
  assert.ok(flatten(failedCard).some(e => e.className === "badge failed"));

  // A late response for another selected task cannot overwrite the current log.
  holdLogFor = buildTask.id;
  releaseLog = null;
  pbfText = "old build output";
  ids.get("active-tasks").children[0].onclick();
  await until(() => releaseLog !== null);
  pbfText = "new upload output";
  ids.get("active-tasks").children[1].onclick();
  await until(() => ids.get("job-log").textContent.includes("new upload output"));
  assert.equal(ids.get("jobs").hidden,false);
  assert.match(ids.get("log-title").textContent,/Upload prüfen/);
  releaseLog(); await pause();
  assert.match(ids.get("job-log").textContent,/new upload output/);

  // Polls keep the reader's scroll position and expose unknown state without claiming idle.
  const selectedLog = ids.get("job-log");
  selectedLog.scrollHeight=500; selectedLog.clientHeight=100; selectedLog.scrollTop=20;
  pbfText="continued upload output"; await pollJobs();
  assert.equal(selectedLog.scrollTop,20);
  assert.match(selectedLog.textContent,/continued upload output/);
  failJobs=true; await pollJobs();
  assert.match(ids.get("task-status").textContent,/unbekannt/);
  assert.match(ids.get("active-tasks").textContent,/Inkrementeller Build/);
  failJobs=false; buildTask.status="completed"; uploadTask.status="completed";
  await pollJobs();
  assert.match(ids.get("task-status").textContent,/Keine laufenden Aufträge/);
  assert.equal(ids.get("active-tasks").children.length,0);


  assert.equal(ids.get("console-stop").disabled,false);
  confirmStop=false; await ids.get("console-stop").onclick();
  assert.equal(shutdownPosts,0);
  confirmStop=true; rejectStop=true;
  await ids.get("console-stop").onclick();
  assert.match(ids.get("notice").textContent,/Zuerst Aufträge/);
  assert.equal(ids.get("console-stop").disabled,false);
  rejectStop=false;
  await ids.get("console-stop").onclick();
  assert.equal(shutdownPosts,2);
  assert.match(ids.get("task-status").textContent,/Konsole beendet/);
  assert.equal(ids.get("console-stop").disabled,true);
  assert.equal(ids.get("jobs").hidden,true);
  assert.equal(ids.get("inspect").hidden,true);
  await pollJobs();
  assert.match(ids.get("task-status").textContent,/Konsole beendet/);

  console.log(
    "Admin UI fixture flow passed: selection, geometry, preview job, log, filters.",
  );
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
