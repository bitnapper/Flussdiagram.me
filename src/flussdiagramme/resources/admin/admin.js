"use strict";
const $ = (id) => document.getElementById(id);
const state = {
  offset: 0,
  total: 0,
  selected: null,
  bbox: null,
  generation: 0,
  mapGeneration: 0,
  jobsSignature: null,
  log: null,
  logManual: false,
  logGeneration: 0,
  logJob: null,
  jobs: [],
  jobsGeneration: 0,
  pbf: { enabled: false, loaded: false, job: null, pending: null, pollError: false, logGeneration: 0, logKey: null, logJob: null },
};
const labels = {
  ok: "Erfolgreich",
  error: "Fehler",
  info: "Hinweis",
  deferred: "Zurückgestellt",
  pending: "Noch nicht im Build berücksichtigt",
  review_required: "Erneut prüfen",
  review: "Prüfen",
  conflict: "Konflikt",
  warning: "Warnung",
  unavailable: "Nicht verfügbar",
  published: "Veröffentlicht",
  ready: "Exportbereit",
  existing: "Bereits vorhanden",
  queued: "Wartend",
  running: "Läuft",
  completed: "Fertig",
  failed: "Fehlgeschlagen",
  cancelled: "Abgebrochen",
  interrupted: "Unterbrochen",
};
const actionLabels = {
  svg: "SVG neu erzeugen (Vorschau)",
  rebuild: "Aus PBF neu berechnen",
  publish: "Geprüftes Ergebnis übernehmen",
  publish_svg: "SVG in Build übernehmen",
  tributaries: "Wikidata-Export",
  gkz: "GKZ-Export",
  pbf_update: "PBF aktualisieren",
  build: "Gesamtbuild",
  upload: "Website hochladen",
};
const number = (value) => new Intl.NumberFormat("de-DE").format(value);
const make = (tag, text, cls) => {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
};
const badge = (status) =>
  make(
    "span",
    labels[status] || status,
    `badge ${/^[a-z_]+$/.test(status) ? status : ""}`,
  );
function notice(message) {
  state.notice = message;
  $("notice").textContent = [message, state.recoveryWarning].filter(Boolean).join(" · ");
}
async function request(url, body) {
  const options =
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]')
              .content,
          },
          body: JSON.stringify(body),
        };
  const response = await fetch(url, options),
    data = await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}
function query() {
  return new URLSearchParams({
    q: $("search").value,
    key: state.mapKey || "",
    status: $("status").value,
    source: $("source").value,
  });
}
function link(text, url) {
  const a = make("a", text);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}
const map = L.map("map").setView([51.4, 10.5], 6);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution:
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
}).addTo(map);
const markers = L.layerGroup().addTo(map),
  geometry = L.layerGroup().addTo(map);
const qaColours = {error: "#bc3029", warning: "#d67a00", info: "#236ab1"};
function qaLevel(counts) {
  return ["error", "warning", "info"].find(level => counts?.[level]);
}
function qaSummary(counts) {
  return [
    counts?.error && number(counts.error) + " Fehler",
    counts?.warning && number(counts.warning) + (counts.warning === 1 ? " Warnung" : " Warnungen"),
    counts?.info && number(counts.info) + (counts.info === 1 ? " Hinweis" : " Hinweise"),
  ].filter(Boolean).join(" · ");
}
const colours = {
  error: "#bc5947",
  conflict: "#bc5947",
  deferred: "#6475b4",
  review_required: "#b38422",
  review: "#b38422",
  unavailable: "#b38422",
  ready: "#208465",
  published: "#547784",
};
async function mapRecords() {
  const generation = ++state.mapGeneration,
    b = map.getBounds(),
    q = query();
  q.set(
    "bounds",
    [
      b.getWest(),
      Math.max(-90, b.getSouth()),
      b.getEast(),
      Math.min(90, b.getNorth()),
    ]
      .map((n, i) => (i % 2 === 0 ? Math.max(-180, Math.min(180, n)) : n))
      .join(","),
  );
  q.set("zoom", String(map.getZoom()));
  try {
    const data = await request(`/api/map?${q}`);
    if (generation !== state.mapGeneration) return;
    markers.clearLayers();
    for (const feature of data.features) {
      const p = feature.properties,
        [lon, lat] = feature.geometry.coordinates;
      const marker = L.circleMarker([lat, lon], {
        radius: Math.min(20, 6 + Math.log2(p.count) * 2),
        color: qaColours[qaLevel(p.qa_counts)] || "#fff",
        weight: qaLevel(p.qa_counts) ? 3 : 2,
        fillColor: colours[p.status] || "#547784",
        fillOpacity: 0.9,
      }).addTo(markers);
      marker.bindTooltip(
        make(
          "span",
          (p.count > 1
            ? `${number(p.count)} Einträge · zum Vergrößern anklicken`
            : p.name) + (qaLevel(p.qa_counts) ? " · QA: " + qaSummary(p.qa_counts) : ""),
        ),
      );
      marker.on("click", () =>
        p.count > 1 && map.getZoom() < 18
          ? map.setView([lat, lon], map.getZoom() + 2)
          : select(p.key),
      );
    }
  } catch (error) {
    notice(error.message);
  }
}
map.on("moveend", mapRecords);
async function summary() {
  const data = await request("/api/summary");
  $("build-path").textContent = data.build;
  state.rebuildEnabled = data.rebuild_enabled === true;
  state.buildEnabled = data.build_enabled === true;
  state.uploadEnabled = data.upload_enabled === true;
  uploadControls();
  $("upload-target").textContent = state.uploadEnabled
    ? `Öffentlicher Ordner: ${data.upload_source} · Ziel aus scripts/upload.sh`
    : "Nicht verfügbar: Konsole im Projekt-Checkout starten oder --project-root mit scripts/upload.sh angeben.";
  buildControls();
  $("build-target").textContent = data.build_enabled
    ? `Buildordner: ${data.build}`
    : "Nicht verfügbar: Konsole im Projekt-Checkout starten oder --project-root angeben.";
  state.pbf.enabled = data.pbf_update_enabled === true;
  pbfControls();
  $("pbf-target").textContent = data.pbf_update_enabled
    ? `PBF-Verzeichnis: ${data.pbf_directory}. Vorhanden: ${(data.pbf_files || []).map(file => file.name).join(", ") || "keine PBF-Dateien"}.`
    : "Nicht verfügbar: Konsole im Projekt-Checkout starten oder --project-root angeben.";
  const counts = data.counts;
  $("stats").replaceChildren(
    ...[
      [data.total, "Bestands- und Prüfeinträge"],
      [data.problems, "Mit Prüfbedarf"],
      [counts.deferred || 0, "Zurückgestellt"],
      [data.unmapped, "Ohne bekannte Lage"],
    ].map(([n, t]) => {
      const card = make("div", undefined, "stat");
      card.append(make("strong", number(n)), make("span", t));
      return card;
    }),
  );
  const old = $("status").value;
  $("status").replaceChildren(
    new Option("Prüfbedarf", "problems"),
    new Option("Alle Einträge", "all"),
    new Option("Mit offenen QA-Befunden", "qa"),
    new Option("Mit QA-Fehlern", "qa_error"),
    new Option("Mit QA-Warnungen", "qa_warning"),
    new Option("Mit QA-Hinweisen", "qa_info"),
    ...Object.keys(counts)
      .sort()
      .map((s) => new Option(labels[s] || s, s)),
  );
  $("status").value =
    ["problems", "all", "qa", "qa_error", "qa_warning", "qa_info"].includes(old) || Object.hasOwn(counts, old)
      ? old
      : "problems";
  const source = $("source").value;
  $("source").replaceChildren(
    new Option("Alle Berichte", ""),
    ...data.sources.map((s) => new Option(s, s)),
  );
  $("source").value = data.sources.includes(source) ? source : "";
  if (state.recoveryWarning === undefined) state.recoveryWarning = data.recovery_warning || null;
  notice(data.warnings.filter(warning => warning !== data.recovery_warning).join(" · "));
}
async function records() {
  const generation = ++state.generation,
    q = query();
  q.set("offset", String(state.offset));
  const data = await request(`/api/records?${q}`);
  if (generation !== state.generation) return;
  if (state.offset && !data.rows.length) {
    state.offset = Math.floor(Math.max(0, data.total - 1) / 100) * 100;
    return records();
  }
  state.total = data.total;
  state.bbox = data.bbox || null;
  $("result-count").textContent =
    `${number(data.total)} Treffer · ${number(data.unmapped)} ohne bekannte Lage`;
  $("record-list").replaceChildren(
    ...data.rows.map((row) => {
      const button = make(
        "button",
        undefined,
        `record ${row.key === state.selected ? "selected" : ""}`,
      );
      button.type = "button";
      button.dataset.key = row.key;
      button.append(
        make("strong", row.name),
        make(
          "small",
          [
            row.identity || row.osm_identifier || "Keine eindeutige Kennung",
            row.identity ? row.osm_identifier : null,
            row.entity_kind === "waterbody"
              ? "Stehendes Gewässer"
              : row.entity_kind === "river"
                ? "Fließgewässer"
                : null,
            row.source,
          ].filter(Boolean).join(" · "),
        ),
        badge(row.status),
      );
      if (qaLevel(row.qa_counts)) button.append(make("span", "QA: " + qaSummary(row.qa_counts),
        "qa-summary " + qaLevel(row.qa_counts)));
      if (!row.bbox) button.append(make("span", "Ohne Lage", "badge"));
      if (row.reason) button.append(make("span", row.reason, "reason"));
      button.addEventListener("click", () => select(row.key));
      return button;
    }),
  );
  if (!data.rows.length)
    $("record-list").append(make("p", "Keine passenden Einträge.", "muted"));
  $("previous").disabled = state.offset === 0;
  $("next").disabled = state.offset + 100 >= data.total;
  $("page-count").textContent = data.total
    ? `${number(state.offset + 1)}–${number(Math.min(state.offset + 100, data.total))}`
    : "0";
  mapRecords();
}
async function select(key) {
  state.selected = key;
  geometry.clearLayers();
  try {
    const row = await request(`/api/object?${new URLSearchParams({ key })}`);
    if (state.selected !== key) return;
    const detail = $("detail");
    detail.replaceChildren(
      make("p", "OBJEKTANSICHT", "eyebrow"),
      make("h2", row.name),
      make("p", row.identity || "Keine eindeutige Kennung", "identifier"),
      badge(row.status),
    );
    if (/^[QRW][1-9]\d*$/.test(row.entry_id) && row.entity_kind !== "waterbody") {
      const edit = make("button", ["deferred", "review_required"].includes(row.status)
        ? "Zurückstellung bearbeiten" : "Gewässer zurückstellen", "secondary");
      edit.onclick = () => tab("deferrals", row.entry_id);
      detail.append(edit);
    }
    if (qaLevel(row.qa_counts)) {
      const open = make("button", "QA-Befunde anzeigen · " + qaSummary(row.qa_counts), "secondary");
      open.onclick = () => {
        qaEntry = row.entry_id;
        $("qa-scope").hidden = false;
        $("qa-scope").textContent = `${row.name} · ${row.identity} ×`;
        $("qa-view").value = "open";
        clearQaFilters();
        tab("qa");
      };
      detail.append(open);
    }
    if (row.entity_kind)
      detail.append(
        make("p", row.entity_kind === "waterbody" ? "Stehendes Gewässer" : "Fließgewässer", "muted"),
      );
    if (row.reason) detail.append(make("p", row.reason));
    if (row.explanation) {
      detail.append(make("p", row.explanation));
      const technical = make("details");
      technical.append(
        make("summary", "Technische Fehlermeldung"),
        make("pre", row.technical_reason),
      );
      detail.append(technical);
    }
    const links = make("div", undefined, "links");
    if (row.identity?.startsWith("Q"))
      links.append(
        link("Wikidata", `https://www.wikidata.org/wiki/${row.identity}`),
      );
    const canonical = row.details?.canonical_wikidata_id;
    if (/^Q[1-9]\d*$/.test(canonical || "") &&
        canonical !== row.details?.wikidata_id && row.details?.wikidata_redirects)
      links.append(link(`Weiterleitungsziel ${canonical}`, `https://www.wikidata.org/wiki/${canonical}`));
    for (const [kind, ids] of [
      ["relation", row.entry.osm_relation_ids],
      ["node", row.entry.osm_node_ids],
      ["way", row.entry.osm_way_ids],
    ])
      for (const id of (ids || []).slice(0, 8))
        if (Number.isInteger(id) && id > 0)
          links.append(
            link(
              `OSM ${kind}/${id}`,
              `https://www.openstreetmap.org/${kind}/${id}`,
            ),
          );
    if (
      ![row.entry.osm_relation_ids, row.entry.osm_way_ids, row.entry.osm_node_ids]
        .some(ids => ids?.length)
    )
      detail.append(
        make("p", "Im vorhandenen Build sind diesem Eintrag keine OSM-Objekte zugeordnet.", "muted"),
      );
    if (row.artifacts.river_json)
      links.append(link("Gewässermodell", row.artifacts.river_json));
    detail.append(links);
    if (row.bbox)
      map.fitBounds(
        [
          [row.bbox[1], row.bbox[0]],
          [row.bbox[3], row.bbox[2]],
        ],
        { maxZoom: 15, padding: [30, 30] },
      );
    else
      detail.append(
        make(
          "p",
          "Für diesen Eintrag liegt keine verlässliche Lage vor. Er bleibt in der Prüfliste sichtbar.",
          "muted",
        ),
      );
    const waterbody = (row.entity_kind || row.entry.entity_kind) === "waterbody";
    const canRebuild = state.rebuildEnabled && row.identity && (!waterbody || row.artifacts.river_json);
    const canSvg = row.artifacts.river_json && (!waterbody || row.artifacts.geojson);
    if (canSvg || canRebuild) {
      const actions = make("div", undefined, "actions"),
        layout = make("select"),
        scale = make("select");
      layout.id = "preview-layout";
      scale.id = "preview-scale";
      layout.append(
        new Option("Metro · 30°", "metro"),
        new Option("Kompakt", "compact"),
        new Option("Breit", "wide"),
      );
      scale.append(
        new Option("Gleichmäßige Abstände", "uniform"),
        new Option("Proportionale Abstände", "proportional"),
      );
      for (const [name, control] of [
        ["Layout", layout],
        ["Abstände", scale],
      ]) {
        const field = make("div"),
          label = make("label", name);
        label.htmlFor = control.id;
        field.append(label, control);
        if (!waterbody) actions.append(field);
      }
      if (canSvg) {
        const button = make("button", "SVG neu erzeugen (Vorschau)");
        button.onclick = () => submit(button, "svg", row.entry_id || row.identity, waterbody ? {} : {
          layout: layout.value, scale: scale.value,
        });
        actions.append(button);
      }
      if (canRebuild) {
        const button = make("button", "Aus PBF neu berechnen", "secondary");
        button.onclick = () => submit(button, "rebuild", row.entry_id || row.identity, waterbody ? {} : {
          layout: layout.value, scale: scale.value,
        });
        actions.append(button);
      }
      detail.append(
        actions,
        make(
          "p",
          "Erzeugt zunächst eine SVG-Vorschau aus dem gespeicherten Modell. "
            + "„SVG in Build übernehmen“ ersetzt danach das Diagramm im lokalen Build. "
            + "Online erscheint es nach dem Upload."
            + (canRebuild ? " Für aktualisierte OSM-Verbindungen „Aus PBF neu berechnen“ verwenden." : ""),
          "muted",
        ),
      );
    }
    if (
      row.identity?.startsWith("Q") &&
      row.artifacts.river_json &&
      row.entry.entity_kind !== "waterbody"
    ) {
      const actions = make("div", undefined, "actions"),
        button = make("button", "Wikidata-Export erstellen", "secondary"),
        recursive = make("input"),
        recursiveLabel = make("label", " Nebenflüsse rekursiv prüfen"),
        confirmMissing = make("input"),
        confirmLabel = make("label", " Direkte Zuflüsse ohne Wikidata-ID zur Neuanlage vorschlagen"),
        osmDate = make("input"),
        osmLabel = make("label", "OSM-Abrufdatum "),
        diagramDate = make("input"),
        diagramLabel = make("label", "Diagramm-Abrufdatum ");
      recursive.type = confirmMissing.type = "checkbox";
      osmDate.type = diagramDate.type = "date";
      recursiveLabel.prepend(recursive);
      confirmLabel.prepend(confirmMissing);
      osmLabel.append(osmDate);
      diagramLabel.append(diagramDate);
      button.onclick = () =>
        submit(button, "tributaries", row.identity, {
          recursive: recursive.checked,
          confirm_missing: confirmMissing.checked,
          ...(osmDate.value ? { osm_retrieved: osmDate.value } : {}),
          ...(diagramDate.value ? { diagram_retrieved: diagramDate.value } : {}),
        });
      actions.append(recursiveLabel, confirmLabel, osmLabel, diagramLabel, button);
      detail.append(actions);
    }
    if (!state.rebuildEnabled && row.identity)
      detail.append(make("p", "Für Neuberechnungen die Konsole mit --pbf-input und --runtime-config starten. Bereits erzeugte SVG-Vorschauen benötigen diese Angaben nicht.", "muted"));
    if (row.details) {
      const block = make("details");
      block.append(
        make("summary", "Originale Prüfdetails"),
        make("pre", JSON.stringify(row.details, null, 2)),
      );
      detail.append(block);
    }
    if (row.artifacts.svg) {
      detail.append(link("Vorhandenes SVG öffnen", row.artifacts.svg));
      const frame = make("div", undefined, "preview"),
        img = make("img");
      img.src = row.artifacts.svg;
      img.alt = `Diagramm: ${row.name}`;
      frame.append(img);
      detail.append(frame);
    }
    if (row.artifacts.geojson) {
      try {
        const response = await fetch(row.artifacts.geojson),
          data = await response.json();
        if (state.selected === key && response.ok)
          L.geoJSON(data, {
            style: { color: "#007b80", weight: 4 },
            pointToLayer: (_, latlng) => L.circleMarker(latlng, { radius: 5 }),
          }).addTo(geometry);
      } catch (error) {
        notice(`Geometrie konnte nicht geladen werden: ${error.message}`);
      }
    }
    document
      .querySelectorAll(".record")
      .forEach((e) => e.classList.toggle("selected", e.dataset.key === key));
  } catch (error) {
    notice(error.message);
  }
}
const qaLimit = 50;
let qaGeneration = 0, qaOffset = 0, qaEntry = "", qaChanged = false;

function qaObjects(row) {
  const objects = new Map();
  function add(kind, id) {
    if (!["node", "way", "relation"].includes(kind) || !Number.isSafeInteger(id) || id <= 0) return;
    objects.set(`${kind}/${id}`, { object_type: kind, osm_id: id });
  }
  add(row.object_type, row.osm_id);
  const details = row.details || {};
  add(details.receiver_object_type, details.receiver_osm_id);
  for (const [key, value] of Object.entries(details)) {
    const match = key.match(/(?:^|_)(relation|way|node)_ids?$/);
    if (match) {
      for (const id of Array.isArray(value) ? value : [value]) add(match[1], id);
    }
  }
  if (Array.isArray(details.members)) {
    for (const member of details.members) add(member?.object_type, member?.osm_id);
  }
  // Only R/W catalogue identities encode an OSM object. Q IDs are Wikidata.
  if (!objects.size && typeof row.identity === "string") {
    const match = row.identity.match(/^([RW])([1-9][0-9]*)$/);
    if (match) add(match[1] === "R" ? "relation" : "way", Number(match[2]));
  }
  return [...objects.values()].sort((a, b) =>
    Number(b.object_type === "relation") - Number(a.object_type === "relation"));
}

function qaObjectLinks(object) {
  const editor = globalThis.FLUSSDIAGRAMME_OSM_EDITOR;
  const ref = `${object.object_type}/${object.osm_id}`;
  const group = make("span", undefined, "qa-object");
  const status = make("span");
  status.role = "status";
  const buttons = [];
  function josmButton(label, relationMembers = false) {
    const button = make("button", label, "text-button");
    button.type = "button";
    button.title = `${ref} ${relationMembers ? "mit Mitgliedern " : ""}in JOSM laden`;
    button.onclick = async () => {
      for (const control of buttons) control.disabled = true;
      status.textContent = "Verbindung zu JOSM …";
      try {
        const response = await fetch(editor.josmRemoteUrl(object, {relationMembers}), {
          cache: "no-store", credentials: "omit", redirect: "error",
        });
        status.textContent = response.ok ? "An JOSM gesendet." : "JOSM hat den Aufruf abgelehnt.";
      } catch {
        status.textContent = "JOSM nicht erreichbar. Fernsteuerung und Browserfreigabe prüfen.";
      } finally {
        for (const control of buttons) control.disabled = false;
      }
    };
    buttons.push(button);
  }
  josmButton("In JOSM laden");
  if (object.object_type === "relation") josmButton("Mit Mitgliedern laden", true);
  group.append(link(`OSM ${ref}`, `https://www.openstreetmap.org/${ref}`), ...buttons, status);
  return group;
}

async function showInInspection(id, name) {
  clearTimeout(searchTimer);
  $("status").value = "all";
  $("source").value = "";
  $("search").value = "";
  state.mapKey = "object:" + id;
  $("map-scope").hidden = false;
  $("map-scope").textContent = (name || id) + " · " + id + " ×";
  state.offset = 0;
  state.selected = state.mapKey;
  qaChanged = false;
  tab("inspect");
  await refreshInspection();
}

function qaRecord(row, revision, errors = {}) {
  const item = make("article");
  item.append(badge(row.severity), make("strong", [row.name, row.identity].filter(Boolean).join(" · ")));
  item.append(make("small", row.build_status ? "Build: " + (labels[row.build_status] || row.build_status)
    : "Kein zugeordneter Build-Eintrag", "muted build-status"));
  const actions = make("span", undefined, "qa-actions");
  function inspectionButton(river) {
    const show = make("button", river.mapped ? "Auf Karte zeigen" : "In Prüfliste zeigen", "secondary");
    show.onclick = () => showInInspection(river.entry_id, river.name);
    return show;
  }
  const grouped = row.rivers?.length > 1;
  if (row.entry_id) actions.append(inspectionButton(row));
  function action(label, name, note) {
    const button = make("button", label, "secondary");
    const warning = name === "done" ? errors.done : errors.hidden;
    if (warning) {
      button.disabled = true;
      button.title = warning;
      return button;
    }
    button.onclick = async () => {
      const controls = [...actions.children].filter(control => !control.disabled);
      for (const control of controls) control.disabled = true;
      button.disabled = true;
      try {
        const body = {revision, id: row.id};
        if (note) body.note = note.value;
        await request("/api/qa/" + name, body);
        if (note) button.textContent = "Gespeichert";
        else {
          qaChanged = true;
          await qaPage(qaOffset, {keepList: true});
          if ($("inspect").hidden) await summary();
          else await refreshInspection();
        }
      } catch (error) {
        $("qa-count").textContent = error.message;
      } finally {
        for (const control of controls) control.disabled = false;
        button.disabled = false;
      }
    };
    return button;
  }
  if (row.present === undefined) {
    const done = action(grouped ? "Für alle erledigt" : "Erledigt", "done");
    if (!done.disabled) done.title = "Diesen Befund bis zum nächsten Build ausblenden";
    actions.append(done, action(grouped ? "Für alle dauerhaft ausblenden" : "Dauerhaft ausblenden", "hide"));
  } else {
    const restore = grouped ? "Für alle wieder einblenden" : "Wieder einblenden";
    actions.append(action(row.present ? restore : "Ausblendung entfernen", "unhide"));
    if (!row.present) item.append(make("small", "Im aktuellen Build nicht enthalten", "muted"));
  }
  item.append(actions);
  if (grouped) {
    const group = make("details");
    group.append(make("summary", `${row.rivers.length} betroffene Gewässer`));
    const list = make("ul");
    for (const river of row.rivers) {
      const entry = make("li", [river.name, river.identity].filter(Boolean).join(" · ") + " ");
      if (river.entry_id) entry.append(inspectionButton(river));
      list.append(entry);
    }
    group.append(list);
    item.append(group);
  }
  const objects = qaObjects(row);
  for (const object of objects.slice(0, 4)) item.append(qaObjectLinks(object));
  if (objects.length > 4) {
    const more = make("details");
    more.append(make("summary", `${objects.length - 4} weitere OSM-Objekte`));
    more.ontoggle = () => {
      if (!more.open) return;
      more.ontoggle = null;
      for (const object of objects.slice(4)) more.append(qaObjectLinks(object));
    };
    item.append(more);
  }
  item.append(make("p", row.message), make("small",
    (row.source === "structure" ? "OSM-Struktur" : "Gewässermodell") + " · " + row.code, "muted"));
  if (row.details && Object.keys(row.details).length) {
    const details = make("details");
    details.append(make("summary", "Details"), make("pre", JSON.stringify(row.details, null, 2)));
    item.append(details);
  }
  if (row.present !== undefined) {
    const field = make("div", undefined, "qa-note");
    const label = make("label", "Notiz");
    const note = make("input");
    note.value = row.note;
    note.disabled = !!errors.hidden;
    note.maxLength = 500;
    note.placeholder = "Grund für die Ausblendung";
    label.append(note);
    const save = action("Notiz speichern", "note", note);
    note.oninput = () => { save.textContent = "Notiz speichern"; };
    field.append(label, save);
    item.append(field);
  }
  return item;
}

async function qaPage(offset = 0, {keepList = false} = {}) {
  const generation = ++qaGeneration, code = $("qa-code"), list = $("qa-list");
  const hidden = $("qa-view").value === "hidden";
  const params = new URLSearchParams({
    entry_id: qaEntry, view: $("qa-view").value, q: $("qa-search").value, code: code.value, severity: $("qa-severity").value,
    source: $("qa-source").value, offset, limit: qaLimit,
  });
  $("qa-back").disabled = $("qa-next").disabled = true;
  $("qa-count").textContent = "Befunde werden geladen …";
  if (!keepList) list.replaceChildren();
  try {
    const data = await request("/api/qa?" + params);
    if (generation !== qaGeneration) return;
    const warning = $("qa-state-warning");
    warning.textContent = Object.values(data.state_errors || {}).join(" · ");
    warning.hidden = !warning.textContent;
    const selected = code.value;
    code.replaceChildren(new Option("Alle Kategorien", ""),
      ...Object.entries(data.codes).map(([key, n]) => new Option(key + " (" + n + ")", key)));
    if (selected && !Object.hasOwn(data.codes, selected)) {
      code.value = "";
      return qaPage();
    }
    code.value = selected;
    if (offset && !data.rows.length) return qaPage(Math.floor(Math.max(0, data.total - 1) / qaLimit) * qaLimit);
    qaOffset = offset;
    $("qa-count").textContent = data.total
      ? `${offset + 1}–${offset + data.rows.length} von ${data.total} Befunden`
      : hidden ? "Keine passenden dauerhaft ausgeblendeten Befunde" : "Keine passenden offenen Befunde";
    const items = [];
    let category;
    for (const row of data.rows) {
      if (hidden && row.code !== category) items.push(make("h3", row.code));
      category = row.code;
      items.push(qaRecord(row, data.revision, data.state_errors));
    }
    list.replaceChildren(...items);
    $("qa-back").disabled = !offset;
    $("qa-next").disabled = offset + data.rows.length >= data.total;
  } catch (error) {
    if (generation === qaGeneration) $("qa-count").textContent = error.message;
  }
}
$("qa-filters").onsubmit = (event) => {
  event.preventDefault();
  return qaPage();
};
function clearQaFilters() {
  for (const id of ["qa-code", "qa-source", "qa-severity", "qa-search"]) $(id).value = "";
}
$("qa-scope").onclick = () => {
  qaEntry = "";
  $("qa-scope").hidden = true;
  return qaPage();
};
$("qa-view").onchange = () => {
  clearQaFilters();
  return qaPage();
};
for (const id of ["qa-code", "qa-source", "qa-severity"]) $(id).onchange = () => qaPage();
$("qa-back").onclick = () => qaPage(Math.max(0, qaOffset - qaLimit));
$("qa-next").onclick = () => qaPage(qaOffset + qaLimit);

async function refreshInspection() {
  qaChanged = false;
  try {
    await summary();
    await records();
    if (state.selected) await select(state.selected);
  } catch (error) {
    qaChanged = true;
    notice(error.message);
  }
}
let deferralGeneration = 0;
async function loadDeferrals(selected, message = "") {
  const generation = ++deferralGeneration;
  const list = $("deferral-list"), form = $("deferral-form"), info = $("deferral-message");
  form.hidden = true;
  list.replaceChildren();
  info.textContent = "Zurückstellungen werden geladen …";
  try {
    const data = await request("/api/deferrals" + (selected ? "?id=" + encodeURIComponent(selected) : ""));
    if (generation !== deferralGeneration) return;
    info.textContent = message;
    const categories = $("deferral-category");
    const title = row => row.name === row.id ? row.id : row.name + " (" + row.id + ")";
    function edit(row) {
      list.hidden = true;
      form.hidden = false;
      info.textContent = row.current ? "OSM-Daten geändert. Speichern allein lässt die Prüfung offen." : "";
      $("deferral-title").textContent = title(row);
      categories.value = row.category;
      $("deferral-reason").value = row.reason;
      $("deferral-note").value = row.note;
      $("deferral-remove").hidden = !row.active;
      $("deferral-accept").hidden = !row.current;
      async function change(action) {
        if (action === "remove" && !confirm("Zurückstellung und Notizen für " + title(row) + " löschen?")) return;
        try {
          await request("/api/deferrals", {
            revision: data.revision, id: row.id, action, current: row.current,
            category: categories.value, reason: $("deferral-reason").value, note: $("deferral-note").value,
          });
          if (generation === deferralGeneration)
            await loadDeferrals(null, action === "remove" ? "Zurückstellung aufgehoben." : "Zurückstellung gespeichert.");
        } catch (error) {
          info.textContent = error.message;
        }
      }
      form.onsubmit = event => { event.preventDefault(); return change("save"); };
      $("deferral-remove").onclick = () => change("remove");
      $("deferral-accept").onclick = () => change("accept");
      $("deferral-cancel").onclick = () => loadDeferrals();
    }
    list.hidden = false;
    let category;
    for (const row of data.rows) {
      if (!row.active) continue;
      if (category !== row.category) {
        category = row.category;
        const option = Array.from(categories.options).find(o => o.value === category);
        list.append(make("h3", option?.textContent || category));
      }
      const item = make("article"), button = make("button", "Bearbeiten", "secondary");
      button.onclick = () => edit(row);
      item.append(make("strong", title(row)), badge(row.status), button);
      if (row.present) {
        const inspect = make("button", "In Prüfliste zeigen", "secondary");
        inspect.onclick = () => showInInspection(row.id, row.name);
        item.append(inspect);
      }
      item.append(make("p", row.reason));
      if (row.note) item.append(make("p", "Notiz · " + row.note, "muted"));
      list.append(item);
    }
    if (!list.children.length) list.append(make("p", "Keine zurückgestellten Gewässer."));
    if (selected) edit(data.rows.find(row => row.id === selected));
  } catch (error) {
    if (generation === deferralGeneration) info.textContent = error.message;
  }
}
function tab(name, selected) {
  document
    .querySelectorAll("[data-tab]")
    .forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $("inspect").hidden = name !== "inspect";
  $("deferrals").hidden = name !== "deferrals";
  if (name === "deferrals") loadDeferrals(selected);
  $("qa").hidden = name !== "qa";
  if (name === "qa") qaPage();
  $("jobs").hidden = name !== "jobs";
  $("config").hidden = name !== "config";
  if (name === "config") globalThis.FLUSSDIAGRAMME_ADMIN_CONFIG?.open();
  if (name === "jobs" && !state.retentionLoaded) loadRetention();
  if (name === "inspect") {
    map.invalidateSize();
    if (qaChanged) refreshInspection();
  }
}
function showRetention(data, saved = false) {
  $("job-retention-days").value = data.retention_days;
  $("job-directory").textContent = `Auftragsordner: ${data.directory} · Neue Unterordner verwenden UTC-Zeitstempel (ISO 8601).`;
  $("job-retention-days").disabled = false;
  $("job-retention-save").disabled = false;
  state.retentionLoaded = true;
  updateRetentionStatus(data, {saved, force: true});
}
function updateRetentionStatus(data, {saved = false, force = false} = {}) {
  const warning = data.recovery_warning || null;
  const cleanupError = data.cleanup_error || null;
  if (!force && warning === state.recoveryWarning && cleanupError === state.cleanupError) return;
  if (warning !== state.recoveryWarning) {
    state.recoveryWarning = warning;
    notice(state.notice);
  }
  state.cleanupError = cleanupError;
  const message = warning || (cleanupError
    ? `Bereinigung unvollständig: ${cleanupError}`
    : saved ? "Abgelaufene Aufträge wurden bereinigt." : "");
  $("job-retention-notice").textContent = (saved ? "Aufbewahrung gespeichert. " : "") + message;
}
async function loadRetention() {
  try {
    showRetention(await request("/api/settings"));
  } catch (error) {
    $("job-retention-notice").textContent = error.message;
  }
}
$("job-retention-form").onsubmit = async (event) => {
  event.preventDefault();
  $("job-retention-save").disabled = true;
  try {
    const data = await request("/api/settings", {
      retention_days: Number($("job-retention-days").value),
    });
    showRetention(data, true);
    await jobs();
    await records();
  } catch (error) {
    $("job-retention-notice").textContent = error.message;
  } finally {
    $("job-retention-save").disabled = false;
  }
};
async function submit(button, action, identity, options = {}) {
  button.disabled = true;
  try {
    const job = await request("/api/jobs", { action, identity, options });
    state.log = job.id;
    state.logManual = true;
    tab("jobs");
    if (isExport(job)) focusExport(job);
    await jobs();
  } catch (error) {
    notice(error.message);
  } finally {
    button.disabled = false;
  }
}

function isExport(job) {
  return ["tributaries", "gkz"].includes(job.action);
}
function revealPanel(panel) {
  const header = document.querySelector("header");
  if (header?.offsetHeight) panel.style.scrollMarginTop = (header.offsetHeight + 12) + "px";
  panel.scrollIntoView?.({block: "start"});
}
function focusExport(job) {
  state.focusExport = job.id;
  state.revealExport = true;
}
function activeJob(job) {
  return ["queued", "running"].includes(job.status);
}
function finishingJob(job) {
  return job?.status === "running" && job.returncode != null;
}
function jobWaterLabel(job) {
  const id = (job.identity || "").replace(/^waterbody:/, "");
  return job.water_name && id ? `${job.water_name} (${id})` : id;
}
function jobTitle(job) {
  const action = job.action === "build"
    ? (job.options.mode === "full" ? "Vollständiger Build" : "Inkrementeller Build")
    : job.action === "upload" && job.options.dry_run ? "Upload prüfen (Testlauf)" : actionLabels[job.action] || job.action;
  return `${action}${job.identity ? ` · ${jobWaterLabel(job)}` : ""}${job.regions ? ` · ${job.regions.join(", ")}` : ""}`;
}
function taskMonitor() {
  if (state.stopped) return;
  const active = state.jobs.filter(activeJob);
  const signature = JSON.stringify([state.jobsError, state.persistenceError, state.historyWarning, state.pbf.loaded, state.stopPending,
    active.map(job => [job.id, job.status, job.returncode, job.cancel_requested, jobTitle(job)])]);
  if (signature === state.monitorSignature) return;
  state.monitorSignature = signature;
  globalThis.FLUSSDIAGRAMME_ADMIN_CONFIG?.setBusy(!!state.jobsError || !state.pbf.loaded || active.length > 0);
  $("console-stop").disabled = !!state.stopPending || !!state.jobsError || !state.pbf.loaded || active.length > 0;
  $("task-status").textContent = state.jobsError ? "Auftragsstatus unbekannt"
    : active.length ? `${active.length} ${active.length === 1 ? "Auftrag aktiv" : "Aufträge aktiv"}`
    : state.pbf.loaded ? "Keine laufenden Aufträge" : "Auftragsstatus wird geladen …";
  if (state.historyWarning) {
    $("task-status").textContent += ` · ${state.historyWarning}`;
    if (state.persistenceError) $("task-status").textContent += " Statusänderungen sind noch nicht gespeichert.";
  } else if (state.persistenceError) {
    $("task-status").textContent += ` · ${state.persistenceError}. Die Konsole versucht erneut zu speichern.`;
  }
  $("task-monitor").className = `task-monitor${state.jobsError || state.persistenceError || state.historyWarning ? " unknown" : active.length ? " busy" : ""}`;
  $("active-tasks").replaceChildren(...active.map(job => {
    const button = make("button", `${jobTitle(job)} · ${job.cancel_requested ? "Abbruch angefordert" : finishingJob(job) ? "Nachverarbeitung" : labels[job.status]}`, "task-link");
    button.type = "button";
    button.onclick = () => {
      if (!isExport(job)) return selectLog(job, true);
      state.log = job.id;
      state.logManual = true;
      tab("jobs");
      focusExport(job);
      return jobs().catch(error => notice(error.message));
    };
    return button;
  }));
}
function selectLog(job, reveal = false) {
  state.log = job.id;
  state.logManual = true;
  tab("jobs");
  showLog().then(() => {
    if (reveal && state.log === job.id && !$("jobs").hidden) revealPanel($("log-section"));
  }).catch(error => notice(error.message));
}

async function jobs() {
  if (state.stopped) return;
  const generation = ++state.jobsGeneration;
  let snapshot;
  try {
    snapshot = await request("/api/jobs?state=1");
  } catch (error) {
    if (generation === state.jobsGeneration) {
      state.pbf.pollError = true;
      state.jobsError = `/api/jobs: ${error.message}`;
      taskMonitor();
      pbfControls();
      uploadControls();
    }
    throw error;
  }
  if (generation !== state.jobsGeneration) return;
  const data = snapshot.jobs;
  state.persistenceError = snapshot.persistence_error;
  state.historyWarning = snapshot.history_warning;
  updateRetentionStatus(snapshot);
  const signature = JSON.stringify(data);
  state.pbf.loaded = true;
  state.pbf.pollError = false;
  state.jobsError = null;
  state.jobs = data;
  globalThis.FLUSSDIAGRAMME_ADMIN_CONFIG?.setUpdates(data.filter(j => j.action === "pbf_update"));
  taskMonitor();
  if (!state.logManual) {
    const live = data.find(job => job.status === "running") || data.find(activeJob);
    if (live) state.log = live.id;
  }
  state.uploadJob = data.find(j => j.action === "upload" && ["queued", "running"].includes(j.status))
    || data.find(j => j.action === "upload") || null;
  uploadControls();
  state.pbf.job = data.find(j => j.action === "pbf_update" && j.status === "running")
    || data.find(j => j.action === "pbf_update" && j.status === "queued")
    || data.find(j => j.action === "pbf_update") || null;
  pbfControls();
  await pbfLog();
  if (generation !== state.jobsGeneration) return;
  $("job-count").textContent = number(
    data.filter((j) => ["queued", "running"].includes(j.status)).length,
  );
  if (signature !== state.jobsSignature || state.revealExport) {
    const previous = state.jobsSignature;
    state.jobsSignature = signature;
    renderCollection(data);
    const previousCards = state.jobCards;
    state.jobCards = new Map();
    const cards = data.map((job) => {
        const version = JSON.stringify(job);
        const existing = previousCards?.get(job.id);
        if (existing?.version === version) {
          state.jobCards.set(job.id, existing);
          return existing.box;
        }
        const box = make("article", undefined, `job ${/^[a-z_]+$/.test(job.status) ? job.status : ""}`),
          heading = make("div", undefined, "job-heading");
        heading.append(
          make(
            "h3",
            jobTitle(job),
          ),
          badge(job.status),
        );
        box.append(
          heading,
          make("p", new Date(job.created).toLocaleString("de-DE"), "muted"),
        );
        if (job.error) box.append(make("p", job.error));
        if (job.build_settings) box.append(make("p", `${job.build_settings.BUILD_OUTPUT} · ${job.build_settings.BUILD_ENGINE} · ${job.build_settings.PBF_REGIONS}`, "muted"));
        const actions = make("div", undefined, "links"),
          log = make("button", "Protokoll", "text-button");
        log.onclick = () => selectLog(job, true);
        actions.append(log);
        if (job.can_publish) {
          const adopt = make("button", "Geprüftes Ergebnis übernehmen", "secondary");
          adopt.onclick = () => submit(adopt, "publish", job.identity, { source_job: job.id });
          actions.append(adopt);
          box.append(make("p", job.identity?.startsWith("waterbody:")
            ? "Nach Prüfung der Vorschau übernehmen: ersetzt diese Wasserfläche und aktualisiert Karten- und Suchdaten im bestehenden Build."
            : "Nach Prüfung der Vorschau übernehmen: ersetzt dieses Gewässer und aktualisiert verbundene Wasserflächen, Karten- und Suchdaten im bestehenden Build.", "muted"));
        }
        if (job.can_publish_svg) {
          const adopt = make("button", "SVG in Build übernehmen", "secondary");
          adopt.onclick = () => submit(adopt, "publish_svg", job.identity, { source_job: job.id });
          actions.append(adopt);
          box.append(make("p", "Ersetzt das Diagramm dieses Gewässers durch die geprüfte Vorschau. Die Modelldaten bleiben erhalten.", "muted"));
        }
        if (job.published) box.append(make("p", "In den Build übernommen.", "muted"));
        if (finishingJob(job)) {
          box.append(make("p", "Nachverarbeitung läuft …", "muted"));
        } else if (activeJob(job)) {
          const cancel = make("button", "Abbrechen", "text-button");
          cancel.onclick = async () => {
            try {
              await request("/api/cancel", { id: job.id });
              await jobs();
            } catch (error) {
              notice(error.message);
            }
          };
          actions.append(cancel);
        }
        if (job.review_source) {
          const review = make("button", "Prüfliste dieses Auftrags öffnen", "secondary");
          review.onclick = async () => {
            try {
              await summary();
              const source = $("source");
              if (!Array.from(source.options).some(option => option.value === job.review_source)) {
                notice("Die Prüfliste dieses Auftrags enthält keine Einträge.");
                return;
              }
              source.value = job.review_source;
              clearMapScope();
              $("search").value = "";
              $("status").value = "all";
              state.offset = 0;
              state.selected = null;
              $("detail").replaceChildren(make("p", "Wähle einen Prüfeintrag.", "muted"));
              geometry.clearLayers();
              qaChanged = false;
              tab("inspect");
              await records();
              if (!$("inspect").hidden && source.value === job.review_source) {
                $("record-list").scrollTop = 0;
                revealPanel($("inspect"));
              }
            } catch (error) {
              notice(error.message);
            }
          };
          actions.append(review);
        }
        box.append(actions);
        const downloads = make("div", undefined, "files");
        for (const file of job.files) {
          const a = link(file, `/job/${job.id}/${encodeURIComponent(file)}`);
          if (!file.endsWith(".svg")) a.download = file;
          downloads.append(a);
        }
        box.append(downloads);
        if (job.files.includes("statements.qs")) {
          const count = job.qs_count;
          const result = make("div", undefined, "links");
          result.append(make("span", count ? number(count) + (count === 1 ? " Befehl" : " Befehle")
            : "Keine QuickStatements", "qs-count " + (count ? "ready" : "empty")));
          if (count && !job.superseded_export) result.append(collectionButton(job));
          box.append(result);
          if (count && !job.superseded_export) box.append(quickStatementsResult(job));
        }
        if (job.files.includes("preview.svg")) {
          const frame = make("div", undefined, "preview"),
            img = make("img");
          img.src = `/job/${job.id}/preview.svg`;
          img.alt = `Neugerenderte Vorschau ${jobWaterLabel(job)}`;
          frame.append(img);
          box.append(frame);
        }
        state.jobCards.set(job.id, {version, box});
        return box;
      });
    const focused = data.findIndex(job => job.id === state.focusExport && !job.superseded_export);
    $("export-focus").hidden = focused < 0;
    $("export-focus").replaceChildren(...(focused < 0 ? [] : [cards[focused]]));
    const groups = [];
    for (const [title, matches] of [
      ["Laufend & wartend", job => activeJob(job)],
      ["Fehlgeschlagen & unterbrochen", job => ["failed", "interrupted"].includes(job.status)],
      ["Abgeschlossen", job => !job.superseded_export && !activeJob(job) && !["failed", "interrupted"].includes(job.status)],
    ]) {
      const members = cards.filter((_, index) => index !== focused && matches(data[index]));
      if (!members.length) continue;
      const group = make("section", undefined, "job-group");
      group.append(make("h3", title), ...members);
      groups.push(group);
    }
    const superseded = cards.filter((_, index) => data[index].superseded_export);
    if (superseded.length) {
      const archive = make("details", undefined, "job-group");
      archive.append(make("summary", "Ersetzte Exporte"), ...superseded);
      groups.push(archive);
    }
    $("job-list").replaceChildren(...groups);
    if (!data.length)
      $("job-list").append(
        make(
          "p",
          "Noch keine Aufträge. Wähle ein Gewässer für eine Vorschau oder einen Wikidata-Export.",
          "muted",
        ),
      );
    if (state.revealExport && focused >= 0) {
      state.revealExport = false;
      if (!$("jobs").hidden) {
        revealPanel($("export-focus"));
      }
    }
    if (previous !== null && previous !== signature) {
      await summary();
      await records();
    }
  }
  if (state.log) await showLog();
}
function collectionButton(job, removeOnly = false) {
  const button = make("button", job.qs_added
    ? (removeOnly ? "Entfernen" : "Aus Sammlung entfernen") : "+ Zur Sammlung", "secondary");
  button.onclick = async () => {
    button.disabled = true;
    try {
      await request("/api/quickstatements", {id: job.id, selected: !job.qs_added});
      await jobs();
    } catch (error) {
      notice(error.message);
      button.disabled = false;
    }
  };
  return button;
}

let collectionSignature;
function renderCollection(data) {
  const selected = data.filter(job => job.qs_added).sort((a, b) => a.qs_added.localeCompare(b.qs_added));
  const signature = JSON.stringify(selected.map(job => [job.id, job.qs_added, job.superseded_export, job.qs_count]));
  if (signature === collectionSignature) return;
  collectionSignature = signature;
  $("qs-heading").textContent = "QuickStatements-Sammlung · " + number(selected.length)
    + (selected.length === 1 ? " Export" : " Exporte");
  $("qs-items").replaceChildren(...selected.map(job => {
    const item = make("li", jobTitle(job) + " · " + new Date(job.created).toLocaleString("de-DE")
      + (job.superseded_export ? " · Neuerer Export vorhanden" : ""));
    item.append(collectionButton(job, true));
    return item;
  }));
  $("qs-output").hidden = true;
  $("qs-text").value = "";
  $("qs-combine").disabled = !selected.length;
  $("qs-message").textContent = selected.length ? "" : "Noch keine Exporte gesammelt.";
}

$("qs-combine").onclick = async () => {
  const signature = collectionSignature;
  $("qs-combine").disabled = true;
  $("qs-output").hidden = true;
  try {
    const data = await request("/api/quickstatements");
    if (signature !== collectionSignature) return;
    $("qs-text").value = data.text;
    $("qs-output").hidden = !data.count;
    $("qs-message").textContent = number(data.count) + " Befehle nach Zusammenführung";
  } catch (error) {
    $("qs-message").textContent = error.message;
  } finally {
    if (signature === collectionSignature) $("qs-combine").disabled = false;
  }
};
$("qs-copy").onclick = () => copyStatements($("qs-text"), $("qs-message"));
$("qs-download").onclick = () => {
  const url = URL.createObjectURL(new Blob([$("qs-text").value], {type: "text/plain;charset=utf-8"}));
  const file = make("a");
  file.href = url;
  file.download = "sammlung.qs";
  file.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
async function copyStatements(text, status) {
  try {
    await navigator.clipboard.writeText(text.value);
    status.textContent = "QuickStatements kopiert.";
  } catch {
    text.focus();
    text.select();
    status.textContent = "QuickStatements markiert. Mit Strg+C kopieren.";
  }
}

function quickStatementsResult(job) {
  const url = `/job/${job.id}/statements.qs`;
  const panel = make("details", undefined, "qs-result"),
    title = make("summary", "QuickStatements anzeigen"),
    text = make("textarea"),
    copy = make("button", "Kopieren", "secondary"),
    status = make("p", "", "muted"),
    actions = make("div", undefined, "links");
  text.readOnly = true;
  text.rows = 7;
  text.setAttribute("aria-label", "QuickStatements");
  text.hidden = true;
  copy.disabled = true;
  status.setAttribute("role", "status");
  actions.append(copy, link("QuickStatements öffnen", "https://quickstatements.toolforge.org/"));
  panel.append(title, text, actions, status);
  const prepare = make("button", "Neue QIDs abrufen", "secondary"),
    known = make("label", "Bekannte QIDs (optional) "),
    input = make("input"),
    osmResult = make("div");
  prepare.type = "button";
  prepare.hidden = true;
  known.hidden = true;
  input.type = "text";
  input.placeholder = "Q123, Q456";
  input.maxLength = 4096;
  known.append(input);
  actions.append(known, prepare);
  panel.append(osmResult);
  prepare.onclick = async () => {
    prepare.disabled = true;
    osmResult.replaceChildren();
    status.textContent = "Wikidata und die aktuellen OSM-Objekte werden abgefragt …";
    try {
      const qids = input.value.trim().split(/[\s,;]+/).filter(Boolean);
      const result = await request("/api/wikidata-osm-change", qids.length ? {id: job.id, qids} : {id: job.id});
      status.textContent = `${result.count} von ${result.rows.length} OSM-Objekten für JOSM vorbereitet.`;
      if (result.unmatched_qids.length) {
        osmResult.append(make("p", `Keine passende OSM-Kennung im Export für ${result.unmatched_qids.join(", ")}.`));
      }
      if (result.osc) {
        const download = make("button", ".osc für JOSM herunterladen", "secondary");
        download.type = "button";
        download.onclick = () => {
          const url = URL.createObjectURL(new Blob([result.osc], {type: "application/xml"}));
          const file = document.createElement("a");
          file.href = url;
          file.download = "wikidata-zuordnungen.osc";
          file.click();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
        };
        osmResult.append(download);
      }
      const rows = make("ul");
      for (const row of result.rows) {
        const item = make("li"), ident = `${row.object_type}/${row.osm_id}`;
        item.append(link(ident, `https://www.openstreetmap.org/${ident}`));
        for (const qid of row.qids) item.append(" · ", link(qid, `https://www.wikidata.org/wiki/${qid}`));
        item.append(" · " + row.message);
        rows.append(item);
      }
      osmResult.append(rows);
    } catch (error) {
      status.textContent = error.message;
    } finally {
      prepare.disabled = false;
    }
  };
  let requested = false;
  panel.addEventListener("toggle", async () => {
    if (!panel.open || requested) return;
    requested = true;
    status.textContent = "QuickStatements werden geladen …";
    try {
      const response = await fetch(url);
      if (!response.ok) throw new Error();
      text.value = await response.text();
      text.hidden = !text.value;
      copy.disabled = !text.value;
      prepare.hidden = job.action !== "tributaries" ||
        !text.value.split("\n").some(line => line.trim() === "CREATE");
      known.hidden = prepare.hidden;
      status.textContent = text.value ? "" : "Der Export enthält keine QuickStatements.";
    } catch {
      requested = false;
      status.textContent = "Datei konnte nicht geladen werden. Abschnitt erneut öffnen.";
    }
  });
  copy.onclick = () => copyStatements(text, status);
  return panel;
}

async function showLog() {
  const id = state.log;
  if (!id) return;
  const generation = ++state.logGeneration;
  const job = state.jobs.find(job => job.id === id);
  $("log-section").hidden = false;
  $("log-title").textContent = job ? `Protokoll: ${jobTitle(job)}` : "Auftragsprotokoll";
  $("log-status").textContent = job
    ? `${labels[job.status] || job.status}${job.cancel_requested ? " · Abbruch angefordert" : ""}${job.error ? ` · ${job.error}` : ""}`
    : "";
  $("log-status").className = job && ["failed", "interrupted"].includes(job.status) ? "log-error" : "muted";
  const log = $("job-log");
  if (state.logJob !== id) log.textContent = "Protokoll wird geladen …";
  const response = await fetch(`/job/${id}/output.log`);
  const body = response.ok ? await response.text() : "Das Programm hat noch kein Protokoll angelegt.";
  if (generation !== state.logGeneration || state.log !== id) return;
  const position = log.scrollTop;
  const follow = state.logJob !== id || log.scrollHeight - position - log.clientHeight < 24;
  log.textContent = body.replace(/\r/g, "\n").slice(-65536);
  log.scrollTop = follow ? log.scrollHeight : position;
  state.logJob = id;
}
let searchTimer;
function clearMapScope() {
  state.mapKey = "";
  $("map-scope").hidden = true;
}
$("map-scope").onclick = () => {
  clearMapScope();
  state.offset = 0;
  return records().catch(e => notice(e.message));
};
$("search").oninput = () => {
  clearMapScope();
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.offset = 0;
    records().catch((e) => notice(e.message));
  }, 200);
};
for (const id of ["status", "source"])
  $(id).onchange = () => {
    clearMapScope();
    state.offset = 0;
    records().catch((e) => notice(e.message));
  };
$("previous").onclick = () => {
  state.offset = Math.max(0, state.offset - 100);
  records().catch((e) => notice(e.message));
};
$("next").onclick = () => {
  state.offset += 100;
  records().catch((e) => notice(e.message));
};
$("fit").onclick = () => {
  if (state.bbox)
    map.fitBounds(
      [
        [state.bbox[1], state.bbox[0]],
        [state.bbox[3], state.bbox[2]],
      ],
      { padding: [25, 25], maxZoom: 15 },
    );
};
$("refresh").onclick = async () => {
  try {
    if (!$("qa").hidden) await qaPage();
    await refreshInspection();
    await jobs();
  } catch (error) {
    notice(error.message);
  }
};
$("gkz-export").onclick = () => submit($("gkz-export"), "gkz", null);
function pbfActive() {
  return state.pbf.job && ["queued", "running"].includes(state.pbf.job.status);
}
function pbfControls() {
  const pbf = state.pbf, job = pbf.job, active = pbfActive(), button = $("pbf-update");
  button.textContent = pbf.pending === "start" ? "Update wird gestartet …"
    : pbf.pending === "cancel" || (active && job.cancel_requested) ? "Abbruch läuft …"
    : finishingJob(job) ? "Nachverarbeitung …" : active ? "Abbrechen" : "PBF aktualisieren";
  button.disabled = Boolean(pbf.pending || finishingJob(job) || (active && job.cancel_requested)
    || (!active && (!pbf.enabled || !pbf.loaded || pbf.pollError)));
  $("pbf-progress").hidden = !active;
  $("pbf-status").textContent = pbf.pollError
    ? `Status derzeit nicht abrufbar. ${jobStatusError()}Die Anzeige wird erneut aktualisiert.`
    : pbf.error && !active ? `PBF-Aktion fehlgeschlagen: ${pbf.error}`
    : pbf.pending === "start" ? "PBF-Update wird angefordert."
    : active && (job.cancel_requested || pbf.pending === "cancel") ? "Abbruch angefordert. Der Prozess wird beendet."
    : job?.status === "queued" ? "PBF-Update wartet in der Auftragsliste."
    : job?.status === "running" ? "PBF-Update läuft."
    : job ? `PBF-Update: ${labels[job.status] || job.status}.${job.error ? " " + job.error : ""}`
    : pbf.loaded ? "Kein PBF-Update aktiv." : "Auftragsstatus wird geladen …";
  if (pbf.error && active) $("pbf-status").textContent += ` Letzte Anfrage: ${pbf.error}`;
  $("pbf-log").hidden = !job;
}
async function pbfLog() {
  const pbf = state.pbf, job = pbf.job;
  if (!job) {
    ++pbf.logGeneration;
    pbf.logKey = null;
    pbf.logJob = null;
    $("pbf-log").textContent = "";
    return;
  }
  const key = `${job.id}:${job.status}`;
  if (!pbfActive() && pbf.logKey === key) return;
  const generation = ++pbf.logGeneration;
  try {
    const response = await fetch(`/job/${job.id}/output.log`);
    const body = response.ok ? await response.text() : "Das Programm hat noch kein Protokoll angelegt.";
    if (generation !== pbf.logGeneration || state.pbf.job?.id !== job.id) return;
    // Tools may report byte counts, replication sequences or download percentages.
    // Show their actual output; there is no reliable overall percentage across phases.
    const log = $("pbf-log"), position = log.scrollTop;
    const follow = pbf.logJob !== job.id || log.scrollHeight - position - log.clientHeight < 24;
    log.textContent = body.replace(/\r/g, "\n").slice(-16384);
    log.scrollTop = follow ? log.scrollHeight : position;
    pbf.logKey = key;
    pbf.logJob = job.id;
  } catch (error) {
    if (generation === pbf.logGeneration && state.pbf.job?.id === job.id)
      $("pbf-log").textContent = "Protokoll derzeit nicht abrufbar. Neuer Versuch folgt.";
  }
}
$("pbf-update").onclick = async () => {
  const pbf = state.pbf;
  if (pbf.pending || finishingJob(pbf.job) || (pbfActive() && pbf.job.cancel_requested)) return;
  if (!pbfActive() && (!pbf.enabled || !pbf.loaded || pbf.pollError)) return;
  pbf.pending = pbfActive() ? "cancel" : "start";
  pbf.error = null;
  pbfControls();
  try {
    if (pbf.pending === "cancel") {
      const job = pbf.job;
      await request("/api/cancel", { id: job.id });
      job.cancel_requested = true;
    } else {
      pbf.job = await request("/api/jobs", { action: "pbf_update", identity: null, options: {} });
      pbf.loaded = true;
      state.log = pbf.job.id;
      state.logManual = true;
      pbf.logKey = null;
      $("pbf-log").textContent = "Auftrag angenommen. Warte auf Programmausgabe …";
      pbfControls();
      tab("jobs");
    }
    ++state.jobsGeneration;
    notice();
    await jobs();
  } catch (error) {
    // A lost POST response may still have created/cancelled a job. Resync before allowing another start.
    pbf.error = error.message;
    pbf.pollError = true;
    ++state.jobsGeneration;
    try { await jobs(); } catch (_) { /* Keep status unknown until a later poll succeeds. */ }
    notice(error.message);
  } finally {
    pbf.pending = null;
    pbfControls();
  }
};
function jobStatusError() {
  return state.jobsError ? `${state.jobsError}. ` : "";
}
function uploadControls() {
  const job = state.uploadJob, active = job && ["queued", "running"].includes(job.status);
  for (const id of ["upload-check", "upload-start"])
    $(id).disabled = !state.uploadEnabled || !state.pbf.loaded || state.pbf.pollError || !!state.uploadPending || !!active;
  $("upload-status").textContent = state.pbf.pollError ? `Auftragsstatus derzeit unbekannt. ${jobStatusError()}Neuer Versuch folgt.`
    : job ? `${job.options.dry_run ? "Upload-Testlauf" : "Upload"}: ${job.cancel_requested && active ? "wird abgebrochen …" : labels[job.status] || job.status}. Protokoll und Abbrechen stehen beim Auftrag.`
    : state.pbf.loaded ? "Kein Upload aktiv." : "Auftragsstatus wird geladen …";
}
for (const [id, dryRun] of [["upload-check", true], ["upload-start", false]]) {
  $(id).onclick = async () => {
    uploadControls();
    if ($(id).disabled) return;
    state.uploadPending = true;
    uploadControls();
    try {
      await submit($(id), "upload", null, { dry_run: dryRun });
    } finally {
      state.uploadPending = false;
      uploadControls();
    }
  };
}
function buildControls() {
  const full = $("build-mode").value === "full";
  $("build-replace-row").hidden = !full;
  $("build-start").disabled = !state.buildEnabled || (full && !$("build-replace").checked);
}
$("build-mode").onchange = () => { $("build-replace").checked = false; buildControls(); };
$("build-replace").onchange = buildControls;
$("build-start").onclick = async () => {
  const mode = $("build-mode").value;
  if (!state.buildEnabled || (mode === "full" && !$("build-replace").checked)) return;
  await submit($("build-start"), "build", null, { mode, replace: mode === "full" });
  $("build-replace").checked = false;
  buildControls();
};

$("console-stop").onclick = async () => {
  if (state.stopped || state.stopPending || $("console-stop").disabled) return;
  if (!confirm("Lokale Admin-Konsole beenden? Die Webseite kann danach geschlossen werden.")) return;
  state.stopPending = true;
  taskMonitor();
  try {
    await request("/api/shutdown", {});
    state.stopped = true;
    ++state.jobsGeneration;
    $("task-status").textContent = "Konsole beendet";
    $("active-tasks").replaceChildren();
    $("console-stop").disabled = true;
    $("refresh").disabled = true;
    for (const button of document.querySelectorAll("[data-tab]")) button.disabled = true;
    for (const id of ["inspect", "qa", "deferrals", "jobs", "config"]) $(id).hidden = true;
    notice("Admin-Konsole beendet. Du kannst dieses Browser-Tab schließen.");
  } catch (error) {
    state.stopPending = false;
    taskMonitor();
    notice(error.message);
  }
};
document
  .querySelectorAll("[data-tab]")
  .forEach((b) => (b.onclick = () => tab(b.dataset.tab)));
(async () => {
  try {
    await summary();
    await records();
    await jobs();
    if (state.bbox) $("fit").click();
  } catch (error) {
    notice(error.message);
  }
})();
setInterval(() => jobs().catch((e) => notice(e.message)), 4000);
