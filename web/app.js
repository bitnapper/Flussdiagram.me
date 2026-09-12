(function () {
  "use strict";

  const config = Object.assign({
    manifestUrl: "manifest.json",
    catalogueUrl: "catalogue.geojson",
    initialCentre: [51.75, 10.5],
    initialZoom: 9,
    catalogueMinZoom: 8,
    tileUrl: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    tileOptions: {}
  }, window.RIVERFAHRPLAN_CONFIG || {});

  const elements = {
    status: document.getElementById("app-status"),
    overviewView: document.getElementById("overview-view"),
    overviewHint: document.getElementById("overview-hint"),
    riverList: document.getElementById("river-list"),
    riverView: document.getElementById("river-view"),
    errorView: document.getElementById("error-view"),
    errorMessage: document.getElementById("error-message"),
    overviewButton: document.getElementById("overview-button"),
    riverName: document.getElementById("river-name"),
    diagram: document.getElementById("diagram"),
    riverMetadata: document.getElementById("river-metadata"),
    objectSection: document.getElementById("object-section"),
    objectMetadata: document.getElementById("object-metadata")
  };

  const state = {
    mode: "overview",
    catalogue: null,
    manifest: null,
    manifestByQid: new Map(),
    overviewLayer: null,
    selectedLayer: null,
    selectedRiver: null,
    requestId: 0
  };

  const map = L.map("map", { zoomControl: true }).setView(
    config.initialCentre,
    config.initialZoom
  );
  L.tileLayer(config.tileUrl, config.tileOptions).addTo(map);
  L.control.scale({ imperial: false }).addTo(map);

  function setStatus(message) {
    elements.status.textContent = message;
  }

  function refreshMapLayout(callback) {
    window.requestAnimationFrame(() => {
      map.invalidateSize({ pan: false, animate: false });
      if (callback) {
        callback();
      }
    });
  }

  async function fetchText(url) {
    const response = await fetch(url);
    if (!response.ok) {
      throw new Error(`${response.status} ${response.statusText}: ${url}`);
    }
    return response.text();
  }

  async function fetchJson(url) {
    return JSON.parse(await fetchText(url));
  }

  function resolveFromManifest(path) {
    return new URL(path, new URL(config.manifestUrl, document.baseURI)).href;
  }

  function featureBounds(feature) {
    if (!Array.isArray(feature.bbox) || feature.bbox.length !== 4) {
      return null;
    }
    return L.latLngBounds(
      [feature.bbox[1], feature.bbox[0]],
      [feature.bbox[3], feature.bbox[2]]
    );
  }

  function visibleFeatures() {
    if (!state.catalogue || map.getZoom() < config.catalogueMinZoom) {
      return [];
    }
    const viewport = map.getBounds();
    return state.catalogue.features.filter((feature) => {
      const bounds = featureBounds(feature);
      return bounds && viewport.intersects(bounds);
    });
  }

  function featureName(feature) {
    return feature.properties.name || feature.properties.wikidata_id;
  }

  function overviewStyle(feature) {
    const available = Boolean(feature.properties.diagram_available);
    return {
      color: available ? "#0d6f9f" : "#64777f",
      weight: available ? 5 : 3,
      opacity: available ? 0.8 : 0.55,
      dashArray: available ? null : "5 6"
    };
  }

  function renderOverview() {
    if (state.mode !== "overview" || !state.catalogue) {
      return;
    }

    const features = visibleFeatures().sort((left, right) =>
      featureName(left).localeCompare(featureName(right), "de")
    );
    elements.riverList.replaceChildren();

    if (map.getZoom() < config.catalogueMinZoom) {
      elements.overviewHint.textContent =
        `Zoome mindestens auf Stufe ${config.catalogueMinZoom}, um Gewässer auszuwählen.`;
    } else if (!features.length) {
      elements.overviewHint.textContent = "In diesem Kartenausschnitt wurden keine Gewässer gefunden.";
    } else {
      elements.overviewHint.textContent =
        `${features.length} Gewässer im aktuellen Kartenausschnitt.`;
    }

    for (const feature of features) {
      const item = document.createElement("li");
      const available = Boolean(feature.properties.diagram_available);
      const control = document.createElement(available ? "button" : "div");
      control.className = available ? "river-button" : "river-unavailable";
      if (available) {
        control.type = "button";
        control.addEventListener("click", () => selectRiver(feature.properties.wikidata_id, true));
      }

      const identity = document.createElement("span");
      const name = document.createElement("span");
      name.className = "river-name";
      name.textContent = featureName(feature);
      const qid = document.createElement("span");
      qid.className = "river-id";
      qid.textContent = feature.properties.wikidata_id;
      identity.append(name, qid);

      const badge = document.createElement("span");
      badge.className = "availability";
      badge.textContent = available ? "Diagramm" : "noch ohne Diagramm";
      control.append(identity, badge);
      item.append(control);
      elements.riverList.append(item);
    }

    if (state.overviewLayer) {
      state.overviewLayer.remove();
    }
    state.overviewLayer = L.geoJSON(
      { type: "FeatureCollection", features },
      {
        style: overviewStyle,
        onEachFeature(feature, layer) {
          layer.bindTooltip(featureName(feature), { className: "river-tooltip" });
          if (feature.properties.diagram_available) {
            layer.on("click", () => selectRiver(feature.properties.wikidata_id, true));
          }
        }
      }
    ).addTo(map);
  }

  function addMetadataRow(list, term, value) {
    if (value === null || value === undefined || value === "") {
      return;
    }
    const dt = document.createElement("dt");
    dt.textContent = term;
    const dd = document.createElement("dd");
    if (value instanceof Node) {
      dd.append(value);
    } else {
      dd.textContent = String(value);
    }
    list.append(dt, dd);
  }

  function osmRelationLinks(ids) {
    const fragment = document.createDocumentFragment();
    ids.forEach((id, index) => {
      if (index) {
        fragment.append(", ");
      }
      const link = document.createElement("a");
      link.href = `https://www.openstreetmap.org/relation/${id}`;
      link.target = "_blank";
      link.rel = "noreferrer";
      link.textContent = String(id);
      fragment.append(link);
    });
    return fragment;
  }

  function wikidataLink(qid) {
    const link = document.createElement("a");
    link.href = `https://www.wikidata.org/wiki/${encodeURIComponent(qid)}`;
    link.target = "_blank";
    link.rel = "noreferrer";
    link.textContent = qid;
    return link;
  }

  function renderRiverMetadata(entry, river) {
    elements.riverMetadata.replaceChildren();
    addMetadataRow(
      elements.riverMetadata,
      "Wikidata-ID",
      wikidataLink(river.wikidata_id)
    );
    addMetadataRow(elements.riverMetadata, "Länge des Hauptlaufs", `${river.main_length_km.toFixed(2)} km`);
    addMetadataRow(elements.riverMetadata, "Quelltyp", river.source_kind);
    if (entry.osm_relation_ids && entry.osm_relation_ids.length) {
      addMetadataRow(elements.riverMetadata, "OSM-Relation", osmRelationLinks(entry.osm_relation_ids));
    }
    addMetadataRow(elements.riverMetadata, "Erfasste Wegpunkte", river.events.length);
    addMetadataRow(elements.riverMetadata, "Nebengewässer", river.branches.length);
  }

  function sanitiseSvg(svgText) {
    const documentNode = new DOMParser().parseFromString(svgText, "image/svg+xml");
    if (documentNode.querySelector("parsererror")) {
      throw new Error("Das Flussdiagramm ist kein gültiges SVG.");
    }
    const svg = documentNode.documentElement;
    svg.querySelectorAll("script, foreignObject").forEach((node) => node.remove());
    svg.querySelectorAll("*").forEach((node) => {
      for (const attribute of Array.from(node.attributes)) {
        if (attribute.name.toLowerCase().startsWith("on")) {
          node.removeAttribute(attribute.name);
        }
      }
    });
    svg.removeAttribute("width");
    svg.removeAttribute("height");
    const viewBox = (svg.getAttribute("viewBox") || "")
      .trim()
      .split(/[\s,]+/)
      .map(Number);
    if (viewBox.length === 4 && Number.isFinite(viewBox[2]) && viewBox[2] > 0) {
      svg.style.setProperty("--diagram-native-width", `${viewBox[2]}px`);
    }
    return document.importNode(svg, true);
  }

  function objectCandidates(river) {
    return [
      ...river.events,
      ...river.branches,
      ...river.passages,
      ...river.source_branches,
      river.mouth_receiver,
      river.source_waterbody
    ].filter(Boolean);
  }

  function findObject(river, target) {
    const identifiers = {
      node: target.dataset.osmNodeId,
      way: target.dataset.osmWayId,
      relation: target.dataset.osmRelationId
    };
    return objectCandidates(river).find((candidate) =>
      (identifiers.node && String(candidate.node_id) === identifiers.node) ||
      (identifiers.way && [candidate.way_id, candidate.osm_id]
        .filter((value) => value !== undefined)
        .some((value) => String(value) === identifiers.way)) ||
      (identifiers.relation && String(candidate.relation_id) === identifiers.relation)
    );
  }

  function showObjectMetadata(record) {
    elements.objectMetadata.replaceChildren();
    const summary = document.createElement("p");
    summary.textContent = record.label || record.name || record.kind || "OSM-Objekt";
    const details = document.createElement("details");
    details.className = "raw-data";
    const heading = document.createElement("summary");
    heading.textContent = "Alle Attribute anzeigen";
    const pre = document.createElement("pre");
    pre.textContent = JSON.stringify(record, null, 2);
    details.append(heading, pre);
    elements.objectMetadata.append(summary, details);
    elements.objectSection.hidden = false;
    elements.objectSection.scrollIntoView({ block: "nearest" });
  }

  function diagramActivation(event) {
    const link = event.target.closest("[data-wikidata-id][role='link']");
    if (link) {
      event.preventDefault();
      selectRiver(link.dataset.wikidataId, true);
      return;
    }
    const objectElement = event.target.closest(
      "[data-osm-node-id], [data-osm-way-id], [data-osm-relation-id]"
    );
    if (!objectElement || !state.selectedRiver) {
      return;
    }
    const record = findObject(state.selectedRiver, objectElement);
    if (record) {
      showObjectMetadata(record);
    }
  }

  function setRiverHash(qid) {
    const url = new URL(window.location.href);
    url.hash = `river=${encodeURIComponent(qid)}`;
    history.pushState({ qid }, "", url);
  }

  function clearRiverHash() {
    const url = new URL(window.location.href);
    url.hash = "";
    history.pushState({}, "", url.pathname + url.search);
  }

  function qidFromHash() {
    return new URLSearchParams(window.location.hash.slice(1)).get("river");
  }

  async function selectRiver(qid, updateHistory) {
    const entry = state.manifestByQid.get(qid);
    if (!entry) {
      setStatus(`Für ${qid} ist noch kein Diagramm verfügbar.`);
      return;
    }

    const requestId = ++state.requestId;
    state.mode = "river";
    document.body.classList.add("river-selected");
    elements.errorView.hidden = true;
    elements.overviewView.hidden = true;
    elements.riverView.hidden = false;
    elements.objectSection.hidden = true;
    elements.riverName.textContent = entry.name;
    elements.diagram.textContent = "Diagramm wird geladen …";
    setStatus(`${entry.name} wird geladen …`);
    if (updateHistory) {
      setRiverHash(qid);
    }

    try {
      const [geometry, river, svgText] = await Promise.all([
        fetchJson(resolveFromManifest(entry.artifacts.geojson)),
        fetchJson(resolveFromManifest(entry.artifacts.river_json)),
        fetchText(resolveFromManifest(entry.artifacts.embedded_svg))
      ]);
      if (requestId !== state.requestId) {
        return;
      }

      state.selectedRiver = river;
      if (state.overviewLayer) {
        state.overviewLayer.remove();
        state.overviewLayer = null;
      }
      if (state.selectedLayer) {
        state.selectedLayer.remove();
      }
      state.selectedLayer = L.geoJSON(geometry, {
        style: { color: "#064e71", weight: 8, opacity: 0.95 }
      }).addTo(map);
      if (state.selectedLayer.getBounds().isValid()) {
        const bounds = state.selectedLayer.getBounds();
        refreshMapLayout(() => {
          if (requestId === state.requestId && state.mode === "river") {
            map.fitBounds(bounds, { padding: [34, 34] });
          }
        });
      }

      elements.diagram.replaceChildren(sanitiseSvg(svgText));
      renderRiverMetadata(entry, river);
      setStatus(`${entry.name} · ${river.main_length_km.toFixed(2)} km`);
    } catch (error) {
      if (requestId === state.requestId) {
        showError(error);
      }
    }
  }

  function showOverview(updateHistory) {
    ++state.requestId;
    state.mode = "overview";
    document.body.classList.remove("river-selected");
    state.selectedRiver = null;
    elements.riverView.hidden = true;
    elements.errorView.hidden = true;
    elements.overviewView.hidden = false;
    if (state.selectedLayer) {
      state.selectedLayer.remove();
      state.selectedLayer = null;
    }
    if (updateHistory) {
      clearRiverHash();
    }
    refreshMapLayout(renderOverview);
    setStatus("Übersicht");
  }

  function showError(error) {
    state.mode = "error";
    document.body.classList.remove("river-selected");
    elements.overviewView.hidden = true;
    elements.riverView.hidden = true;
    elements.errorView.hidden = false;
    elements.errorMessage.textContent = error.message;
    refreshMapLayout();
    setStatus("Fehler beim Laden der Daten");
  }

  async function initialise() {
    try {
      const [manifest, catalogue] = await Promise.all([
        fetchJson(config.manifestUrl),
        fetchJson(config.catalogueUrl)
      ]);
      state.manifest = manifest;
      state.catalogue = catalogue;
      state.manifestByQid = new Map(
        manifest.rivers.map((entry) => [entry.wikidata_id, entry])
      );

      if (Array.isArray(catalogue.bbox) && catalogue.bbox.length === 4) {
        const bounds = L.latLngBounds(
          [catalogue.bbox[1], catalogue.bbox[0]],
          [catalogue.bbox[3], catalogue.bbox[2]]
        );
        map.fitBounds(bounds, { padding: [30, 30], maxZoom: config.initialZoom });
      }

      const initialQid = qidFromHash();
      if (initialQid) {
        await selectRiver(initialQid, false);
      } else {
        showOverview(false);
      }
    } catch (error) {
      showError(error);
    }
  }

  map.on("moveend zoomend", renderOverview);
  elements.overviewButton.addEventListener("click", () => showOverview(true));
  elements.diagram.addEventListener("click", diagramActivation);
  elements.diagram.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      diagramActivation(event);
    }
  });
  window.addEventListener("popstate", () => {
    const qid = qidFromHash();
    if (qid) {
      selectRiver(qid, false);
    } else {
      showOverview(false);
    }
  });

  initialise();
}());
