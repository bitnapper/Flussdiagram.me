"use strict";
(function () {
  const $ = id => document.getElementById(id);
  const make = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const controls = new Map();
  const touched = new Set();
  let snapshot = null;
  let loading = null;
  let regionsRequest = null;
  let maintenanceBusy = true;
  let deletePending = false;
  const deleteButtons = new Map();
  function updateDeleteButtons() {
    for (const [button, revision] of deleteButtons) button.disabled = maintenanceBusy || updates.length > 0 || deletePending || !revision;
    updateControls();
  }
  function regionPicker(box, input, data) {
    const files = data.pbf_files || [];
    const present = new Set(files.filter(file => file.bytes > 0).map(file => file.name));
    const filename = region => `${region.split('/').at(-1)}-latest.osm.pbf`;
    const inventory = make("p", `PBF-Verzeichnis: ${data.pbf_directory || "unbekannt"}. Vorhanden: ${files.length
      ? files.map(file => `${file.name} (${(file.bytes / 1048576).toLocaleString("de-DE", {maximumFractionDigits: 2})} MiB)`).join(", ")
      : "keine PBF-Dateien"}.`);
    inventory.className = "muted";
    const selection = make("p");
    selection.className = "muted";
    function selectedFiles() {
      selection.textContent = input.value.split(/\s+/).filter(Boolean).map(region =>
        `${region}: ${present.has(filename(region)) ? "lokal vorhanden" : "fehlt; wird beim Update heruntergeladen"}`).join(" · ");
    }
    const changed = input.oninput;
    input.oninput = input.onchange = () => { changed(); selectedFiles(); };
    const filter = make("input");
    filter.type = "search";
    filter.placeholder = "Geofabrik-Bereiche filtern";
    filter.id = "region-filter";
    const filterLabel = make("label", "Bereich suchen");
    filterLabel.htmlFor = filter.id;
    const select = make("select");
    select.id = "region-select";
    const label = make("label", "Verfügbare Geofabrik-Bereiche");
    label.htmlFor = select.id;
    const add = make("button", "Hinzufügen");
    const reload = make("button", "Bereiche aktualisieren");
    add.type = reload.type = "button";
    const status = make("p", "Geofabrik-Verzeichnis wird geladen …");
    status.className = "muted";
    status.setAttribute("role", "status");
    let rows = [];
    function options() {
      const previous = select.value;
      select.replaceChildren();
      const choices = rows.filter(row => row.label.toLocaleLowerCase().includes(filter.value.toLocaleLowerCase()));
      for (const row of choices) {
        const option = make("option", row.label + (present.has(filename(row.value)) ? " · lokal vorhanden" : ""));
        option.value = row.value;
        select.append(option);
      }
      select.value = choices.some(row => row.value === previous) ? previous : choices[0]?.value || "";
      select.disabled = input.disabled || !choices.length;
      add.disabled = select.disabled;
    }
    async function loadRegions(refresh = false) {
      reload.disabled = true;
      status.textContent = "Geofabrik-Verzeichnis wird geladen …";
      try {
        if (!regionsRequest || refresh) regionsRequest = (async () => {
          const response = await fetch(`/api/regions${refresh ? "?refresh=1" : ""}`);
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
          return data;
        })();
        const data = await regionsRequest;
        rows = data.regions || [];
        status.textContent = data.warning || `${rows.length} Bereiche verfügbar. Auswahl hinzufügen und anschließend speichern.`;
      } catch (error) {
        regionsRequest = null;
        status.textContent = `Bereiche konnten nicht geladen werden: ${error.message}. Manuelle Eingabe bleibt möglich.`;
      } finally {
        options();
        reload.disabled = false;
      }
    }
    filter.oninput = options;
    add.onclick = () => {
      if (add.disabled || !select.value) return;
      const values = input.value.split(/\s+/).filter(Boolean);
      if (!values.includes(select.value)) values.push(select.value);
      input.value = values.join(" ");
      touched.add("PBF_REGIONS");
      selectedFiles();
    };
    reload.onclick = () => loadRegions(true);
    box.append(inventory, selection, filterLabel, filter, label, select, add, reload, status);
    selectedFiles();
    options();
    loadRegions();
  }
  async function request(body, url = "/api/config") {
    const options = body === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json",
        "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content },
      body: JSON.stringify(body),
    };
    const response = await fetch(url, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
  }

  let updates = [];
  const updateRows = new Map();
  function updateControls() {
    for (const [name, row] of updateRows) {
      const job = updates.find(j => !j.options?.name || j.options.name === name);
      row.button.disabled = !!job || row.pending || !row.available || deletePending;
      row.status.textContent = job ? (job.status === "running" ? "Läuft" : "In Warteschlange") : row.label;
      row.button.className = "secondary pbf-refresh " + (job ? "busy" : row.color);
      row.button.title = `${name} aktualisieren · ${row.status.textContent}`;
    }
  }
  function refreshInventory(files) {
    // Preserve unsaved fields and the original config revision.
    const draft = new Map([...controls].map(([key, input]) => [key, input.value]));
    const dirty = new Set(touched);
    render({...snapshot, pbf_files:files});
    for (const [key, value] of draft) controls.get(key).value = value;
    controls.get("PBF_REGIONS")?.oninput();
    touched.clear();
    for (const key of dirty) touched.add(key);
  }
  async function setUpdates(jobs) {
    const finished = updates.find(old => jobs.some(j => j.id === old.id && !["queued", "running"].includes(j.status)));
    updates = jobs.filter(j => ["queued", "running"].includes(j.status));
    updateDeleteButtons();
    if (finished && snapshot) {
      const current = snapshot;
      try {
        const data = await request();
        if (snapshot === current) refreshInventory(data.pbf_files);
      } catch (error) { $("pbf-delete-status").textContent = error.message; }
    }
  }
  async function checkFile(file, row) {
    try {
      const data = await request(undefined, "/api/pbf/status?name=" + encodeURIComponent(file.name)
        + "&revision=" + encodeURIComponent(file.revision));
      const known = data.local != null && data.remote != null;
      row.available = !known || data.remote > data.local;
      row.color = !known ? "unknown" : row.available ? "available" : "current";
      row.label = !known ? "Stand unbekannt" : row.available
        ? `Update verfügbar (#${data.local} → #${data.remote})` : `Aktuell (#${data.local})`;
    } catch (error) {
      row.label = error.message;
    }
    updateControls();
  }
  function renderLocalFiles(data) {
    const list = $("pbf-files-list");
    list.replaceChildren();
    deleteButtons.clear();
    updateRows.clear();
    for (const file of data.pbf_files || []) {
      const row = make("li", `${file.name} (${(file.bytes / 1048576).toLocaleString("de-DE", {maximumFractionDigits: 2})} MiB) `);
      const refresh = make("button", "↻");
      refresh.type = "button";
      refresh.setAttribute("aria-label", file.name + " aktualisieren");
      const entry = {button:refresh, status:make("span"), label:"Prüfe Stand …", color:"", available:false};
      updateRows.set(file.name, entry);
      checkFile(file, entry);
      refresh.onclick = async () => {
        if (refresh.disabled) return;
        entry.pending = true;
        updateControls();
        try {
          const job = await request({action:"pbf_update", identity:null,
            options:{name:file.name, revision:file.revision}}, "/api/jobs");
          updates.push(job);
          updateDeleteButtons();
          $("pbf-delete-status").textContent = "";
        } catch (error) {
          $("pbf-delete-status").textContent = error.message;
        } finally {
          entry.pending = false;
          updateControls();
        }
      };
      const remove = make("button", "🗑︎");
      remove.title = file.name + " löschen";
      remove.setAttribute("aria-label", remove.title);
      remove.type = "button";
      remove.className = "secondary";
      deleteButtons.set(remove, file.revision);
      remove.onclick = async () => {
        if (remove.disabled) return;
        if (!confirm(`${file.name} dauerhaft aus var/pbf löschen? Ein späteres PBF-Update lädt die Datei erneut.`)) return;
        deletePending = true;
        updateDeleteButtons();
        try {
          const result = await request({name:file.name, revision:file.revision}, "/api/pbf/delete");
          refreshInventory(result.pbf_files);
          $("pbf-delete-status").textContent = `Gelöscht: ${file.name}`;
        } catch (error) {
          $("pbf-delete-status").textContent = error.message;
        } finally {
          deletePending = false;
          updateDeleteButtons();
        }
      };
      row.append(refresh, remove, entry.status);
      list.append(row);
    }
    if (!list.children.length) list.append(make("li", "Keine lokalen PBF-Dateien vorhanden."));
    updateDeleteButtons();
  }

  function render(data) {
    snapshot = data;
    renderLocalFiles(data);
    controls.clear();
    touched.clear();
    $("config-path").textContent = data.path || "Kein Konfigurationseditor verfügbar.";
    $("config-fields").replaceChildren();
    for (const field of data.fields || []) {
      const box = make("div");
      const label = make("label", field.label);
      const input = make(field.choices ? "select" : "input");
      input.id = `setting-${field.key}`;
      input.name = field.key;
      label.htmlFor = input.id;
      if (field.choices) {
        if (field.dynamic) {
          const option = make("option", "Aus Shell-Konfiguration (unverändert)");
          option.value = "";
          input.append(option);
        }
        for (const choice of field.choices) {
          const option = make("option", choice);
          option.value = choice;
          input.append(option);
        }
        // Preserve unsupported existing values so saving another field cannot silently reset them.
        if (!field.choices.includes(field.value) && !field.dynamic) {
          const option = make("option", field.value);
          option.value = field.value;
          input.append(option);
        }
      } else {
        input.type = "text";
        input.maxLength = 4096;
        input.placeholder = field.placeholder || "";
      }
      input.value = field.value;
      input.disabled = data.read_only === true;
      input.oninput = input.onchange = () => touched.add(field.key);
      controls.set(field.key, input);
      box.append(label, input);
      if (field.key === "PBF_REGIONS") regionPicker(box, input, data);
      if (field.key === "BUILD_OUTPUT" && data.build_output) {
        const adopt = make("button", "Ausgabeordner aus --output übernehmen");
        adopt.type = "button";
        adopt.disabled = input.disabled;
        adopt.onclick = () => { input.value = data.build_output; touched.add(field.key); };
        box.append(adopt);
      }
      if (field.dynamic) {
        const help = make("p", "Wert wird durch Shell-Code bestimmt und hier nicht ausgewertet. Eine Eingabe überschreibt dessen Ergebnis am Dateiende; der ursprüngliche Ausdruck bleibt erhalten.");
        help.className = "muted";
        box.append(help);
      }
      if (field.help) {
        const help = make("p", field.help);
        help.className = "muted";
        box.append(help);
      }
      $("config-fields").append(box);
    }
    $("config-save").disabled = data.enabled === false || data.read_only === true;
    $("config-notice").textContent = (data.warnings || []).join("\n");
  }
  async function load() {
    if (loading) return loading;
    loading = (async () => {
      try { render(await request()); }
      catch (error) { $("config-notice").textContent = error.message; }
      finally { loading = null; }
    })();
    return loading;
  }
  $("config-reload").onclick = () => load();
  $("config-form").onsubmit = async event => {
    event.preventDefault();
    if (!snapshot || snapshot.read_only || snapshot.enabled === false) return;
    const updates = {};
    for (const field of snapshot.fields) {
      const value = controls.get(field.key).value;
      if (snapshot.revision === null || value !== field.value || field.dynamic && !field.choices && touched.has(field.key)) updates[field.key] = value;
    }
    $("config-save").disabled = true;
    try {
      const result = await request({ revision: snapshot.revision, updates });
      if (result.output_changed) return window.location.reload();
      render(result);
      $("config-notice").textContent = result.saved
        ? `Gespeichert: ${result.path}.${result.backup ? ` Sicherung: ${result.backup}` : ""}`
        : `Keine Änderungen. Datei: ${result.path}`;
      if (result.warnings?.length) $("config-notice").textContent += "\n" + result.warnings.join("\n");
    } catch (error) {
      // Keep the draft after validation errors or an external edit.
      $("config-notice").textContent = error.message;
    } finally {
      $("config-save").disabled = snapshot.read_only === true;
    }
  };
  globalThis.FLUSSDIAGRAMME_ADMIN_CONFIG = {
    open: () => snapshot ? Promise.resolve() : load(),
    setUpdates,
    setBusy: busy => { maintenanceBusy = Boolean(busy); updateDeleteButtons(); },
  };
}());
