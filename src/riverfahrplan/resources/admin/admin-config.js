"use strict";
(function () {
  const $ = id => document.getElementById(id);
  const make = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const controls = new Map();
  let snapshot = null;
  let loading = null;
  async function request(body) {
    const options = body === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json",
        "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content },
      body: JSON.stringify(body),
    };
    const response = await fetch("/api/config", options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
  }
  function render(data) {
    snapshot = data;
    controls.clear();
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
        for (const choice of field.choices) {
          const option = make("option", choice);
          option.value = choice;
          input.append(option);
        }
        // Preserve unsupported existing values so saving another field cannot silently reset them.
        if (!field.choices.includes(field.value)) {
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
      controls.set(field.key, input);
      box.append(label, input);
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
      if (snapshot.revision === null || value !== field.value) updates[field.key] = value;
    }
    if (!Object.keys(updates).length) {
      $("config-notice").textContent = "Keine Änderungen.";
      return;
    }
    $("config-save").disabled = true;
    try {
      const result = await request({ revision: snapshot.revision, updates });
      render(result);
      $("config-notice").textContent = result.saved
        ? `Gespeichert.${result.backup ? ` Sicherung: ${result.backup}` : ""}` : "Keine Änderungen.";
    } catch (error) {
      // Keep the draft after validation errors or an external edit.
      $("config-notice").textContent = error.message;
    } finally {
      $("config-save").disabled = snapshot.read_only === true;
    }
  };
  globalThis.RIVERFAHRPLAN_ADMIN_CONFIG = { open: () => snapshot ? Promise.resolve() : load() };
}());
