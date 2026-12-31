(function () {
  "use strict";

  // Keep older /index.html links working without exposing the filename in the URL.
  if (window.location.protocol !== "file:" && window.location.pathname.endsWith("/index.html")) {
    const url = new URL(window.location.href);
    url.pathname = url.pathname.slice(0, -"index.html".length);
    history.replaceState(history.state, "", url);
  }

  const config = Object.assign({
    manifestUrl: "manifest.json",
    webIndexUrl: "web-index.json",
    initialCentre: [51.75, 10.5],
    initialZoom: 9,
    zoomSnap: 0.25,
    catalogueMinZoom: 13,
    wikidataApiUrl: "https://www.wikidata.org/w/api.php",
    commonsApiUrl: "https://commons.wikimedia.org/w/api.php",
    tileUrl: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    catchmentsIndexUrl: "catchments-index.json",
    tileOptions: {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap-Mitwirkende</a>'
    }
  }, window.FLUSSDIAGRAMME_CONFIG || {});

  const elements = {
    status: document.getElementById("app-status"),
    osmMapLink: document.getElementById("osm-map-link"),
    overviewView: document.getElementById("overview-view"),
    overviewHint: document.getElementById("overview-hint"),
    exampleRivers: document.getElementById("example-rivers"),
    exampleRiverLinks: document.getElementById("example-river-links"),
    overviewLoading: document.getElementById("overview-loading"),
    riverList: document.getElementById("river-list"),
    riverSearch: document.getElementById("river-search"),
    riverView: document.getElementById("river-view"),
    riverLoading: document.getElementById("river-loading"),
    errorView: document.getElementById("error-view"),
    errorMessage: document.getElementById("error-message"),
    overviewButton: document.getElementById("overview-button"),
    debugButton: document.getElementById("debug-button"),
    legendButton: document.getElementById("legend-button"),
    riverLegend: document.getElementById("river-legend"),
    riverName: document.getElementById("river-name"),
    riverJumps: document.getElementById("river-jumps"),
    riverDataHeading: document.getElementById("river-data-heading"),
    diagram: document.getElementById("diagram"),
    riverImage: document.getElementById("river-image"),
    riverImageSection: document.getElementById("river-image-section"),
    catchmentJump: document.getElementById("catchment-jump"),
    catchmentSection: document.getElementById("catchment-section"),
    catchmentView: document.getElementById("catchment-view"),
    riverIdentifiers: document.getElementById("river-identifiers"),
    riverMetadata: document.getElementById("river-metadata"),
    wikidataMetadata: document.getElementById("wikidata-metadata"),
    objectSection: document.getElementById("object-section"),
    objectMetadata: document.getElementById("object-metadata"),
    debugSection: document.getElementById("debug-section"),
    debugFindings: document.getElementById("debug-findings"),
    debugNameComparison: document.getElementById("debug-name-comparison")
  };

  const state = {
    mode: "overview",
    catalogue: null,
    tileIndex: new Map(),
    tileCache: new Map(),
    tileControllers: new Map(),
    tileViewKey: null,
    tileActiveKeys: [],
    tileGeneration: 0,
    tileError: null,
    manifest: null,
    searchIndex: [],
    searchQuery: "",
    searchMatches: [],
    overviewOrigin: null,
    manifestByQid: new Map(),
    riverGeometryByQid: new Map(),
    overviewLayer: null,
    selectedLayer: null,
    qaLayer: null,
    diagramHighlightLayer: null,
    diagramFeatureIndex: new Map(),
    hoveredDiagramObject: null,
    focusedDiagramObject: null,
    selectedRiver: null,
    wikidataQaFindings: [],
    wikidataDibavodIds: null,
    wikidataIdvtIds: [],
    wikidataOperators: [],
    selectedGeometry: null,
    selectedObject: null,
    waterwayImage: null,
    objectImage: null,
    displayedImage: null,
    waterwayImageRequest: 0,
    referenceError: null,
    debugMode: false,
    expertMode: false,
    catchmentView: null,
    catchmentArea: null,
    wikidataAreaMissing: false,
    catchmentHoverKeys: null,
    catchmentIndexPromise: null,
    requestId: 0
  };

  const diagramObjectSelector = [
    "[data-osm-node-id]",
    "[data-osm-way-id]",
    "[data-osm-relation-id]"
  ].join(", ");

  const metadataApi = window.FLUSSDIAGRAMME_METADATA;
  const riverIds = window.FLUSSDIAGRAMME_RIVER_IDS;
  const osmEditor = window.FLUSSDIAGRAMME_OSM_EDITOR;
  const metadataLanguages = metadataApi.preferredLanguages(
    navigator.languages,
    document.documentElement.lang
  );
  const wikidataClient = metadataApi.createClient({
    endpoint: config.wikidataApiUrl,
    languages: metadataLanguages,
    browserLanguages: navigator.languages || [navigator.language]
  });
  const commonsClient = metadataApi.createCommonsClient({
    endpoint: config.commonsApiUrl,
    language: metadataLanguages[0]
  });

  const map = L.map("map", {
    zoomControl: true,
    zoomSnap: config.zoomSnap,
    maxBoundsViscosity: 1.0
  }).setView(
    config.initialCentre,
    config.initialZoom
  );
  // Existing deployments keep config.js. Honour custom legacy tile servers,
  // while upgrading the previous standard OSM configuration to two basemaps.
  const baseLayerDefinitions = config.baseLayers || (
    config.tileUrl !== "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      ? [{ name: "Karte", url: config.tileUrl, options: config.tileOptions }]
      : [
          {
            name: "OpenTopoMap",
            url: "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
            options: {
              maxNativeZoom: 17,
              maxZoom: 19,
              attribution: 'Kartendaten: &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap-Mitwirkende</a>, SRTM | Kartendarstellung: &copy; <a href="https://opentopomap.org/">OpenTopoMap</a> (<a href="https://creativecommons.org/licenses/by-sa/3.0/">CC-BY-SA</a>)'
            }
          },
          {
            name: "OpenStreetMap",
            url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            options: config.tileOptions
          }
        ]
  );
  if (!Array.isArray(baseLayerDefinitions) || !baseLayerDefinitions.length) {
    throw new Error("Mindestens eine Hintergrundkarte muss konfiguriert sein.");
  }
  const baseLayers = Object.create(null);
  for (const definition of baseLayerDefinitions) {
    if (!definition || typeof definition.name !== "string" || !definition.name.trim() ||
        typeof definition.url !== "string" || !definition.url.trim() || baseLayers[definition.name]) {
      throw new Error("Hintergrundkarten benötigen eindeutige Namen und eine Kachel-URL.");
    }
    baseLayers[definition.name] = L.tileLayer(definition.url, definition.options);
  }
  // Constructing a TileLayer does not request tiles. Add only the selected one.
  Object.values(baseLayers)[0].addTo(map);
  if (baseLayerDefinitions.length > 1) {
    L.control.layers(baseLayers, null, { position: "topright" }).addTo(map);
  }
  L.control.scale({ imperial: false }).addTo(map);

  const editButton = document.getElementById("map-edit");
  const locateButton = document.getElementById("map-locate");
  const shareButton = document.getElementById("map-share");
  const mastodonShare = document.getElementById("map-share-mastodon");
  const toolStatus = document.getElementById("map-tool-status");
  const shareInput = document.getElementById("map-share-url");
  function toolMessage(message) {
    toolStatus.textContent = message;
    toolStatus.hidden = !message;
  }
  function selectedIdentity() {
    const record = state.mode === "river" ? state.selectedObject : null;
    let identity = window.FLUSSDIAGRAMME_OSM_MAP_LINK.objectIdentity(record);
    if (!identity && record && state.selectedRiver) {
      const osm = osmRecordsForObject(state.selectedRiver, record)[0];
      identity = window.FLUSSDIAGRAMME_OSM_MAP_LINK.objectIdentity(osm);
    }
    return identity;
  }
  function editPosition(record) {
    const object = osmEditor.validObject(record);
    if (!object) return null;
    const features = state.diagramFeatureIndex.get(`${object.objectType}/${object.objectId}`);
    let bounds = features?.length && L.geoJSON({ type: "FeatureCollection", features }).getBounds();
    const entry = state.manifestByQid.get(state.selectedRiverId);
    const ids = object.objectType === "relation" ? entry?.osm_relation_ids
      : object.objectType === "way" ? entry?.osm_way_ids : [];
    if (!bounds?.isValid() && ids?.some((id) => Number(id) === object.objectId)) {
      bounds = state.selectedLayer?.getBounds();
    }
    if (bounds?.isValid()) {
      const centre = bounds.getCenter();
      return { lat: centre.lat, lon: centre.lng, zoom: map.getBoundsZoom(bounds) };
    }
    return null;
  }
  function updateOsmMapLink() {
    const identity = selectedIdentity();
    const entry = state.mode === "river" && state.selectedRiver &&
      state.manifestByQid.get(state.selectedRiverId);
    const riverIdentity = entry?.osm_relation_ids?.[0]
      ? { type: "relation", id: entry.osm_relation_ids[0] }
      : entry?.osm_way_ids?.[0] ? { type: "way", id: entry.osm_way_ids[0] } : null;
    const editable = identity || riverIdentity;
    const editUrl = editable && osmEditor.webEditUrl({ object_type: editable.type, osm_id: editable.id },
      editPosition({ object_type: editable.type, osm_id: editable.id }));
    mastodonShare.hidden = !(identity || (state.mode === "river" && state.selectedRiver));
    if (!mastodonShare.hidden) {
      const record = state.selectedObject || state.selectedRiver;
      const label = record.label || record.name || "Flussdiagram.me";
      mastodonShare.href = `https://share.joinmastodon.org/#text=${encodeURIComponent(`${label}\n${sharedViewUrl()}`)}`;
    }
    editButton.hidden = !editUrl;
    if (editUrl) editButton.href = editUrl;
    const centre = map.getCenter();
    elements.osmMapLink.href = window.FLUSSDIAGRAMME_OSM_MAP_LINK.mapUrl(
      map.getZoom(), centre.lat, centre.lng,
      state.mode === "river" ? state.selectedObject : null
    );
  }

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

  async function fetchText(url, options = {}) {
    // Generated artefacts keep stable filenames. Revalidate them so a new
    // regional build cannot continue showing an older River JSON or SVG.
    const response = await fetch(url, { cache: "no-cache", ...options });
    if (!response.ok) {
      throw new Error(`${response.status} ${response.statusText}: ${url}`);
    }
    if (String(url).split(/[?#]/, 1)[0].endsWith(".gz")) {
      // HTTP Content-Encoding may already have been decoded by fetch.
      const blob = await response.blob();
      const header = new Uint8Array(await blob.slice(0, 2).arrayBuffer());
      if (header[0] !== 0x1f || header[1] !== 0x8b) return blob.text();
      if (!globalThis.DecompressionStream) throw new Error("Dieser Browser unterstützt keine gzip-Dekompression.");
      return new Response(blob.stream().pipeThrough(new DecompressionStream("gzip"))).text();
    }
    return response.text();
  }

  // The XML stylesheet applies to direct SVG views. Inline SVGs need the
  // same rules inside the diagram, with the original cascade and lifetime.
  const diagramStyles = new Map();
  async function fetchDiagram(url) {
    const text = await fetchText(url);
    const match = text.match(/^<\?xml-stylesheet type="text\/css" href="(\.\.\/\.\.\/diagram-[a-f0-9]{16}\.css)"\?>$/m);
    if (!match) return text;
    const stylesheet = new URL(match[1], url).href;
    if (!diagramStyles.has(stylesheet)) {
      diagramStyles.set(stylesheet, fetchText(stylesheet).catch(error => {
        diagramStyles.delete(stylesheet);
        throw error;
      }));
    }
    const css = await diagramStyles.get(stylesheet);
    return text.replace(match[0], "").replace("<!--diagram-style-->", () => `<style>${css}</style>`);
  }

  async function fetchJson(url, options = {}) {
    return JSON.parse(await fetchText(url, options));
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

  function catalogueBounds(bbox) {
    if (!Array.isArray(bbox) || bbox.length !== 4 || !bbox.every(Number.isFinite)) {
      return null;
    }
    const [west, south, east, north] = bbox;
    if (west > east || south > north) {
      return null;
    }
    // Leave room around the data, including point-like or very narrow extents.
    const lonMargin = Math.max((east - west) * 0.1, 0.02);
    const latMargin = Math.max((north - south) * 0.1, 0.02);
    return L.latLngBounds(
      [south - latMargin, west - lonMargin],
      [north + latMargin, east + lonMargin]
    );
  }

  function pointInBounds(point, bounds) {
    return point[0] >= bounds.getWest() && point[0] <= bounds.getEast() &&
      point[1] >= bounds.getSouth() && point[1] <= bounds.getNorth();
  }

  function segmentIntersectsBounds(start, end, bounds) {
    if (pointInBounds(start, bounds) || pointInBounds(end, bounds)) {
      return true;
    }
    const deltaX = end[0] - start[0];
    const deltaY = end[1] - start[1];
    let lower = 0;
    let upper = 1;
    const edges = [
      [-deltaX, start[0] - bounds.getWest()],
      [deltaX, bounds.getEast() - start[0]],
      [-deltaY, start[1] - bounds.getSouth()],
      [deltaY, bounds.getNorth() - start[1]]
    ];
    for (const [denominator, numerator] of edges) {
      if (denominator === 0) {
        if (numerator < 0) {
          return false;
        }
        continue;
      }
      const ratio = numerator / denominator;
      if (denominator < 0) {
        lower = Math.max(lower, ratio);
      } else {
        upper = Math.min(upper, ratio);
      }
      if (lower > upper) {
        return false;
      }
    }
    return true;
  }

  function ringContainsPoint(ring, point) {
    let inside = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const a = ring[i], b = ring[j];
      if ((a[1] > point[1]) !== (b[1] > point[1]) &&
          point[0] < (b[0] - a[0]) * (point[1] - a[1]) / (b[1] - a[1]) + a[0]) {
        inside = !inside;
      }
    }
    return inside;
  }

  function polygonIntersectsBounds(rings, bounds) {
    if (!rings.length) return false;
    // Include polygon edges (also hole edges) crossing or lying in the viewport.
    if (rings.some(ring => ring.slice(1).some((end, index) =>
      segmentIntersectsBounds(ring[index], end, bounds)))) return true;
    // Zooming entirely inside a surface must still keep it selectable, but a
    // viewport entirely inside an island/hole must not select the water.
    const corners = [
      [bounds.getWest(), bounds.getSouth()], [bounds.getWest(), bounds.getNorth()],
      [bounds.getEast(), bounds.getSouth()], [bounds.getEast(), bounds.getNorth()]
    ];
    return corners.some(point => ringContainsPoint(rings[0], point) &&
      !rings.slice(1).some(hole => ringContainsPoint(hole, point)));
  }

  function featureIntersectsBounds(feature, bounds) {
    const geometry = feature.geometry || {};
    if (geometry.type === "Polygon") {
      return polygonIntersectsBounds(geometry.coordinates || [], bounds);
    }
    if (geometry.type === "MultiPolygon") {
      return (geometry.coordinates || []).some(polygon => polygonIntersectsBounds(polygon, bounds));
    }
    const lines = geometry.type === "LineString"
      ? [geometry.coordinates || []]
      : geometry.type === "MultiLineString"
        ? geometry.coordinates || []
        : [];
    return lines.some((line) => {
      if (line.length === 1) {
        return pointInBounds(line[0], bounds);
      }
      return line.slice(1).some((end, index) =>
        segmentIntersectsBounds(line[index], end, bounds)
      );
    });
  }

  function visibleFeatures() {
    if (!state.catalogue || map.getZoom() < config.catalogueMinZoom) {
      return [];
    }
    const viewport = map.getBounds();
    const pieces = state.tileActiveKeys.flatMap((key) =>
      state.tileCache.get(key)?.features || []
    );
    return pieces.filter((feature) => {
      const bounds = featureBounds(feature);
      return bounds && viewport.intersects(bounds) &&
        featureIntersectsBounds(feature, viewport);
    });
  }

  function visibleTileKeys() {
    if (!state.catalogue || map.getZoom() < config.catalogueMinZoom) return [];
    const bounds = map.getBounds();
    const size = state.catalogue.tile_size;
    const keys = [];
    for (let x = Math.floor(bounds.getWest() / size); x <= Math.floor(bounds.getEast() / size); x++) {
      for (let y = Math.floor(bounds.getSouth() / size); y <= Math.floor(bounds.getNorth() / size); y++) {
        const key = `${x}_${y}`;
        if (state.tileIndex.has(key)) keys.push(key);
      }
    }
    return keys;
  }

  function ensureVisibleTiles() {
    const keys = visibleTileKeys();
    const viewKey = keys.join(",");
    if (viewKey === state.tileViewKey) return;
    state.tileViewKey = viewKey;
    state.tileActiveKeys = keys;
    state.tileError = null;
    const generation = ++state.tileGeneration;
    for (const controller of state.tileControllers.values()) controller.abort();
    state.tileControllers.clear();
    const queue = keys.filter((key) => !state.tileCache.has(key));
    async function worker() {
      while (queue.length && generation === state.tileGeneration) {
        const key = queue.shift();
        const controller = new AbortController();
        state.tileControllers.set(key, controller);
        try {
          const tile = await fetchJson(`catalogue-tiles/${state.tileIndex.get(key)}`, { signal: controller.signal });
          if (generation !== state.tileGeneration) return;
          state.tileCache.delete(key);
          state.tileCache.set(key, tile);
          while (state.tileCache.size > 24) {
            const oldest = [...state.tileCache.keys()].find((candidate) => !keys.includes(candidate));
            if (!oldest) break;
            state.tileCache.delete(oldest);
          }
          renderOverview();
        } catch (error) {
          if (error.name !== "AbortError" && generation === state.tileGeneration) {
            state.tileError = `Kartendaten konnten nicht geladen werden: ${error.message}`;
            renderOverview();
          }
        } finally {
          if (state.tileControllers.get(key) === controller) state.tileControllers.delete(key);
        }
      }
    }
    const workerCount = Math.min(6, queue.length);
    for (let index = 0; index < workerCount; index++) worker();
  }

  function cancelTileLoads() {
    ++state.tileGeneration;
    for (const controller of state.tileControllers.values()) controller.abort();
    state.tileControllers.clear();
    state.tileViewKey = null;
  }

  let diagramWorker;
  let cancelDiagram;
  function renderInBrowser(model) {
    const config = globalThis.FLUSSDIAGRAMME_RENDERER;
    return new Promise((resolve, reject) => {
      diagramWorker ||= new Worker(resolveFromManifest(config.worker));
      cancelDiagram = () => {
        diagramWorker.terminate();
        diagramWorker = cancelDiagram = null;
        resolve(null);
      };
      diagramWorker.onmessage = ({ data }) => {
        cancelDiagram = null;
        if (data.error) reject(new Error(data.error));
        else resolve(data.svg);
      };
      diagramWorker.onerror = (error) => {
        diagramWorker.terminate();
        diagramWorker = cancelDiagram = null;
        reject(new Error(error.message || "Diagramm-Worker konnte nicht geladen werden."));
      };
      // The shared layout only needs underground sections from the potentially
      // large metadata block. Keep QA records and OSM tags on the main thread.
      const metadata = { underground_main_sections: model.metadata?.underground_main_sections || [] };
      diagramWorker.postMessage({
        model: { ...model, metadata }, request: config.request, module: resolveFromManifest(config.module)
      });
    });
  }

  async function loadDetail(entry, requestId) {
    if (globalThis.FLUSSDIAGRAMME_RENDERER) {
      const { geojson, ...river } = await fetchJson(resolveFromManifest(entry.artifacts.river_json));
      if (requestId !== state.requestId) return [];
      if (geojson?.type !== "FeatureCollection") throw new Error("Fehlende Gewässergeometrie");
      const draw = entry.entity_kind !== "waterbody" || entry.diagram_available;
      try {
        return [geojson, river, draw ? await renderInBrowser(river) : null];
      } catch (error) {
        return [geojson, river, null, error];
      }
    }
    return Promise.all([
      loadRiverGeometry(entry),
      fetchJson(resolveFromManifest(entry.artifacts.river_json)),
      entry.artifacts.svg ? fetchDiagram(resolveFromManifest(entry.artifacts.svg)) : Promise.resolve(null)
    ]);
  }

  function loadRiverGeometry(entry) {
    const qid = entry.river_id || entry.wikidata_id;
    if (!state.riverGeometryByQid.has(qid)) {
      const request = fetchJson(
        resolveFromManifest(entry.artifacts.geojson)
      ).catch((error) => {
        state.riverGeometryByQid.delete(qid);
        throw error;
      });
      state.riverGeometryByQid.set(qid, request);
    }
    return state.riverGeometryByQid.get(qid);
  }

  function featureName(feature) {
    return feature.properties.name || feature.properties.river_id || feature.properties.wikidata_id;
  }

  function overviewStyle(feature) {
    const available = Boolean(feature.properties.diagram_available || feature.properties.detail_available);
    return {
      color: available ? "#0d6f9f" : "#64777f",
      weight: available ? 5 : 3,
      opacity: available ? 0.8 : 0.55,
      dashArray: available ? null : "5 6"
    };
  }

  function diagramObjectFromTarget(target) {
    if (!(target instanceof Element)) {
      return null;
    }
    const objectElement = target.closest(diagramObjectSelector) ||
      target.querySelector(diagramObjectSelector);
    return objectElement && elements.diagram.contains(objectElement)
      ? objectElement
      : null;
  }

  function osmIdentityKeys(objectElement) {
    if (!objectElement) {
      return [];
    }
    return [
      ["node", objectElement.dataset.osmNodeId],
      ["way", objectElement.dataset.osmWayId],
      ["relation", objectElement.dataset.osmRelationId]
    ]
      .filter((entry) => entry[1])
      .map((entry) => `${entry[0]}/${entry[1]}`);
  }

  function indexDiagramFeatures(collection) {
    const index = new Map();
    const identityProperties = [
      ["osm_node_ids", "node"],
      ["osm_way_ids", "way"],
      ["osm_relation_ids", "relation"]
    ];
    for (const feature of collection.features || []) {
      if (feature.properties?.feature_type === "main_stem") {
        const main = index.get("main_stem") || [];
        main.push(feature);
        index.set("main_stem", main);
      }
      if (feature.properties?.feature_type !== "diagram_object") {
        continue;
      }
      for (const [property, objectType] of identityProperties) {
        for (const osmId of feature.properties[property] || []) {
          const key = `${objectType}/${osmId}`;
          const features = index.get(key) || [];
          if (!features.includes(feature)) {
            features.push(feature);
          }
          index.set(key, features);
        }
      }
    }
    state.diagramFeatureIndex = index;
  }

  function featureIdentityKeys(feature) {
    const properties = feature.properties || {};
    return [
      ["node", properties.osm_node_ids],
      ["way", properties.osm_way_ids],
      ["relation", properties.osm_relation_ids]
    ].flatMap(([objectType, ids]) =>
      (Array.isArray(ids) ? ids : []).map((osmId) => `${objectType}/${osmId}`)
    );
  }

  function findingIdentities(finding) {
    const identities = [];
    const add = (objectType, osmId) => {
      if (
        ["node", "way", "relation"].includes(objectType) &&
        Number.isInteger(Number(osmId)) &&
        Number(osmId) > 0
      ) {
        const identity = {
          object_type: objectType,
          osm_id: Number(osmId)
        };
        if (!identities.some((item) =>
          item.object_type === identity.object_type &&
          item.osm_id === identity.osm_id
        )) {
          identities.push(identity);
        }
      }
    };
    add(finding.object_type, finding.osm_id);
    if (finding.code === "missing_mouth_relation_member") {
      add("node", finding.details?.mouth_node_id);
    } else if (finding.code === "missing_spring_relation_members") {
      (finding.details?.spring_node_ids || []).forEach(id => add("node", id));
    }
    [
      ["node_ids", "node"],
      ["way_ids", "way"],
      ["relation_ids", "relation"]
    ].forEach(([key, objectType]) => {
      (finding.details?.[key] || []).forEach((osmId) => add(objectType, osmId));
    });
    (finding.details?.members || []).forEach((member) =>
      add(member.object_type, member.osm_id)
    );
    return identities;
  }

  const branchQaMessages = {
    name_from_relation_missing_way_name:
      "Der Name stammt aus der OSM-Relation; am zugehörigen Way fehlt name=*.",
    junction_in_way_interior:
      "Der Anschluss liegt im Inneren eines Ways; die Zu- oder Abflussrichtung ist nicht eindeutig."
  };

  function operatorQaFindings(records, operators) {
    const suggestedId = operators.length === 1 ? operators[0].qid : null;
    return records.flatMap((record) => {
      const operator = record.tags?.operator?.trim();
      if (!operator || record.tags["operator:wikidata"]?.trim()) {
        return [];
      }
      const candidate = suggestedId
        ? ` Betreiber laut Wikidata (P137). Vorschlag zur Prüfung: operator:wikidata=${suggestedId}.`
        : "";
      return [{
        code: "missing_operator_wikidata",
        severity: "warning",
        message: `Für „${operator}“ fehlt in OSM operator:wikidata.${candidate}`,
        object_type: record.object_type,
        osm_id: record.osm_id
      }];
    });
  }

  // Older exports contain one finding per missing way.
  function groupWaterwayFindings(findings) {
    const groups = new Map();
    const result = [];
    for (const finding of findings) {
      const relation = finding.details?.relation_ids?.[0];
      if (finding.code !== "incomplete_waterway_relation" ||
          finding.object_type !== "way" || !relation) {
        result.push(finding);
        continue;
      }
      if (!groups.has(relation)) {
        const grouped = { ...finding, object_type: "relation", osm_id: relation,
          details: { relation_ids: [relation], way_ids: [] } };
        groups.set(relation, grouped);
        result.push(grouped);
      }
      groups.get(relation).details.way_ids.push(finding.osm_id);
    }
    for (const group of groups.values()) {
      const ways = [...new Set(group.details.way_ids)].sort((a, b) => a - b);
      group.details.way_ids = ways;
      group.message = ways.length === 1
        ? `In Wasserweg-Relation ${group.osm_id} fehlt ein gleichnamiger Weg des Hauptlaufs.`
        : `In Wasserweg-Relation ${group.osm_id} fehlen ${ways.length} gleichnamige Wege des Hauptlaufs.`;
    }
    return result;
  }

  function riverQaFindings(river) {
    const findings = Array.isArray(river.metadata?.qa_findings)
      ? groupWaterwayFindings(river.metadata.qa_findings)
      : [];
    if (river === state.selectedRiver) {
      findings.push(...state.wikidataQaFindings);
      const area = state.catchmentArea;
      if (river.entity_kind !== "waterbody" && river.wikidata_id && state.wikidataAreaMissing &&
          Number.isFinite(area?.total_area_km2) && area.total_area_km2 > 0) {
        const extent = area.coverage === "complete"
          ? "Fläche der importierten Gebietsgrenze"
          : "Summe der vorliegenden Teilflächen, Gesamtabdeckung ungeprüft";
        const source = area.source?.name || "Einzugsgebietsimport";
        findings.push({
          code: "missing_wikidata_watershed_area",
          severity: "warning",
          message: `In Wikidata fehlt die Einzugsgebietsfläche (P2053). ${source}: ${formatNumber(area.total_area_km2)} km² (${extent}). Vor einer Übernahme Gesamtfläche und Lizenz der Quelle prüfen.`,
          wikidata_id: river.wikidata_id
        });
      }
    }
    const operators = river === state.selectedRiver ? state.wikidataOperators : [];
    findings.push(...operatorQaFindings(osmRiverNameObjects(river), operators));
    (river.branches || []).forEach((branch) => {
      (branch.qa_flags || []).forEach((code) => {
        findings.push({
          code,
          severity: "warning",
          message: branchQaMessages[code] || `Prüfhinweis am Gewässerast: ${code}`,
          wikidata_id: river.wikidata_id,
          object_type: "way",
          osm_id: branch.way_id,
          details: {
            relation_ids: branch.relation_id ? [branch.relation_id] : [],
            node_ids: branch.junction_node_id ? [branch.junction_node_id] : []
          }
        });
      });
    });
    const seen = new Set();
    return findings.filter((finding) => {
      const key = [
        finding.code,
        finding.object_type || "",
        finding.osm_id || "",
        finding.message
      ].join("|");
      if (seen.has(key)) {
        return false;
      }
      seen.add(key);
      return true;
    }).sort((a, b) => Number(b.severity === "error") - Number(a.severity === "error"));
  }

  function qaFeatures(collection, findings) {
    const findingsByIdentity = new Map();
    const mainStemFindings = [];
    const mainStemCodes = new Set([
      "multiple_main_relations",
      "missing_main_relation_members",
      "duplicate_main_relation_members",
      "unsupported_main_waterway_type",
      "missing_main_way_nodes",
      "missing_mouth_receiver",
      "disconnected_main_relation",
      "reversed_main_way",
      "mixed_main_way_direction"
    ]);
    findings.forEach((finding) => {
      const identities = findingIdentities(finding);
      identities.forEach((identity) => {
        const key = `${identity.object_type}/${identity.osm_id}`;
        const matching = findingsByIdentity.get(key) || [];
        matching.push(finding);
        findingsByIdentity.set(key, matching);
      });
      if (mainStemCodes.has(finding.code)) {
        mainStemFindings.push(finding);
      }
    });
    return (collection?.features || []).flatMap((feature) => {
      const matches = [];
      featureIdentityKeys(feature).forEach((key) => {
        (findingsByIdentity.get(key) || []).forEach((finding) => {
          if (!matches.includes(finding)) {
            matches.push(finding);
          }
        });
      });
      if (feature.properties?.feature_type === "main_stem") {
        mainStemFindings.forEach((finding) => {
          if (!matches.includes(finding)) {
            matches.push(finding);
          }
        });
      }
      if (!matches.length) {
        return [];
      }
      return [{
        ...feature,
        properties: {
          ...feature.properties,
          qa_severity: matches.some((finding) => finding.severity === "error")
            ? "error"
            : "warning"
        }
      }];
    });
  }

  function clearQaLayer() {
    if (state.qaLayer) {
      state.qaLayer.remove();
      state.qaLayer = null;
    }
  }

  function renderQaLayer(findings) {
    clearQaLayer();
    if (!state.debugMode || state.mode !== "river" || !state.selectedGeometry) {
      return;
    }
    const features = qaFeatures(state.selectedGeometry, findings);
    if (!features.length) {
      return;
    }
    state.qaLayer = L.geoJSON(
      { type: "FeatureCollection", features },
      {
        interactive: false,
        style(feature) {
          const error = feature.properties?.qa_severity === "error";
          return {
            color: error ? "#b42318" : "#e16b36",
            weight: 11,
            opacity: 0.88,
            dashArray: error ? null : "7 6",
            fillColor: error ? "#b42318" : "#e16b36",
            fillOpacity: 0.3
          };
        },
        pointToLayer(feature, latlng) {
          const error = feature.properties?.qa_severity === "error";
          return L.circleMarker(latlng, {
            radius: 10,
            color: "#ffffff",
            weight: 3,
            fillColor: error ? "#b42318" : "#e16b36",
            fillOpacity: 1,
            interactive: false
          });
        }
      }
    ).addTo(map);
  }

  function clearDiagramHighlight() {
    if (state.diagramHighlightLayer) {
      state.diagramHighlightLayer.remove();
      state.diagramHighlightLayer = null;
    }
  }

  function clearCatchments() {
    state.catchmentView?.destroy();
    state.catchmentView = null;
    state.catchmentArea = null;
    if (state.catchmentHoverKeys !== null && state.catchmentHoverKeys !== undefined) {
      state.catchmentHoverKeys = null;
      clearDiagramHighlight();
    }
    elements.catchmentSection.hidden = true;
    elements.catchmentJump.hidden = true;
    elements.catchmentJump.removeAttribute("aria-current");
    elements.catchmentView.replaceChildren();
    elements.diagram.querySelectorAll(".catchment-selected").forEach(node => node.classList.remove("catchment-selected"));
  }

  async function loadCatchments(riverId, requestId) {
    try {
      if (!state.catchmentIndexPromise) {
        state.catchmentIndexPromise = fetchJson(config.catchmentsIndexUrl).catch(() => null);
      }
      const index = await state.catchmentIndexPromise;
      const path = index?.schema_version === 1 && index.rivers?.[riverId];
      if (!path || requestId !== state.requestId || !/^catchments\/[QRW][1-9][0-9]*-[a-f0-9]{16}\.geojson$/.test(path) || !path.startsWith(`catchments/${riverId}-`)) return;
      const data = await fetchJson(path);
      if (requestId !== state.requestId || state.mode !== "river") return;
      state.catchmentView = window.FLUSSDIAGRAMME_CATCHMENTS.create({
        container: elements.catchmentView, map, L, data,
        onHover(keys) {
          state.catchmentHoverKeys = keys;
          updateDiagramHighlight();
        },
        onSelect(keys) {
          elements.diagram.querySelectorAll(diagramObjectSelector).forEach(node => {
            node.classList.toggle("catchment-selected", osmIdentityKeys(node).some(key => keys.includes(key)));
          });
        }
      });
      elements.catchmentSection.hidden = false;
      elements.catchmentJump.hidden = false;
      state.catchmentArea = data;
      if (state.debugMode && state.selectedRiver) renderDebugFindings(state.selectedRiver);
    } catch (error) {
      if (requestId !== state.requestId) return;
      elements.catchmentSection.hidden = false;
      elements.catchmentView.textContent = "Einzugsgebietsdaten konnten nicht geladen werden.";
    }
  }

  function updateDiagramHighlight() {
    clearDiagramHighlight();
    const objectElement = state.hoveredDiagramObject || state.focusedDiagramObject;
    const diagramKeys = osmIdentityKeys(objectElement);
    state.catchmentView?.highlightFor(diagramKeys);
    if (state.mode !== "river") {
      return;
    }
    const features = [];
    const catchmentKeys = state.catchmentHoverKeys;
    for (const key of catchmentKeys ?? diagramKeys) {
      for (const feature of state.diagramFeatureIndex.get(key) || []) {
        if (catchmentKeys && !["LineString", "MultiLineString"].includes(feature.geometry?.type)) continue;
        if (!features.includes(feature)) {
          features.push(feature);
        }
      }
    }
    if (!features.length) {
      return;
    }
    state.diagramHighlightLayer = L.geoJSON(
      { type: "FeatureCollection", features },
      {
        interactive: false,
        style: {
          color: "#e16b36",
          weight: 10,
          opacity: 1,
          fillColor: "#f4a261",
          fillOpacity: 0.28
        },
        pointToLayer(_feature, latlng) {
          return L.circleMarker(latlng, {
            radius: 9,
            color: "#ffffff",
            weight: 3,
            fillColor: "#e16b36",
            fillOpacity: 1,
            interactive: false
          });
        }
      }
    ).addTo(map);
  }

  function resetDiagramInteraction() {
    state.hoveredDiagramObject = null;
    state.focusedDiagramObject = null;
    state.diagramFeatureIndex = new Map();
    clearDiagramHighlight();
  }

  function renderOverview() {
    if (state.mode !== "overview" || !state.catalogue) {
      return;
    }

    ensureVisibleTiles();
    const features = visibleFeatures().sort((left, right) =>
      featureName(left).localeCompare(featureName(right), "de")
    );
    const query = elements.riverSearch.value.trim();
    if (query !== state.searchQuery) {
      state.searchQuery = query;
      state.searchMatches = query ? riverIds.searchIndex(state.searchIndex, query) : [];
    }
    const matching = query ? state.searchMatches : null;
    const listed = matching ? matching.slice(0, 100).map((entry) => ({
      id: entry.river_id || entry.wikidata_id,
      properties: { ...entry, diagram_available: entry.entity_kind !== "waterbody" || entry.diagram_available,
        detail_available: entry.entity_kind === "waterbody" }
    })) : [...new Map(features.map((feature) => [feature.id, feature])).values()];
    const focusedRiver = document.activeElement?.dataset?.overviewRiver;
    elements.riverList.replaceChildren();

    if (matching) {
      elements.overviewHint.textContent = matching.length > 100
        ? `${matching.length} Treffer im Buildgebiet; die ersten 100 werden angezeigt. Bitte Suche eingrenzen.`
        : `${matching.length} Treffer im Buildgebiet.`;
    } else if (map.getZoom() < config.catalogueMinZoom) {
      elements.overviewHint.textContent =
        `Zoome mindestens auf Stufe ${config.catalogueMinZoom}, um Gewässer auszuwählen.`;
    } else if (state.tileActiveKeys.some((key) => !state.tileCache.has(key)) && !state.tileError) {
      elements.overviewHint.textContent = "Gewässer im Kartenausschnitt werden geladen …";
    } else if (!listed.length) {
      elements.overviewHint.textContent = "In diesem Kartenausschnitt wurden keine Gewässer gefunden.";
    } else {
      elements.overviewHint.textContent =
        `${listed.length} Gewässer im aktuellen Kartenausschnitt.`;
    }
    if (state.referenceError) {
      elements.overviewHint.textContent =
        `${state.referenceError} ${elements.overviewHint.textContent}`;
    }
    if (state.tileError && !matching) elements.overviewHint.textContent = state.tileError;

    for (const feature of listed) {
      const item = document.createElement("li");
      const available = Boolean(feature.properties.diagram_available || feature.properties.detail_available);
      const control = document.createElement(available ? "button" : "div");
      control.className = available ? "river-button" : "river-unavailable";
      if (available) {
        const riverId = feature.properties.river_id || feature.properties.wikidata_id;
        control.type = "button";
        control.dataset.overviewRiver = riverId;
        control.addEventListener("click", () => selectRiver(riverId, true, null, true));
      }

      const identity = document.createElement("span");
      const name = document.createElement("span");
      name.className = "river-name";
      const receiver = matching && feature.properties.entity_kind !== "waterbody" && feature.properties.mouth_receiver_name;
      name.textContent = receiver ? `${featureName(feature)} (${receiver})` : featureName(feature);
      const qid = document.createElement("span");
      qid.className = "river-id";
      const { wikidata_id, river_id, osm_relation_ids, mouth_way_id } = feature.properties;
      const relation = river_id?.startsWith("R") ? river_id.slice(1) : osm_relation_ids?.[0];
      const identifier = wikidata_id || (relation
        ? `OSM-Relation ${relation}`
        : `OSM-Way ${mouth_way_id ?? river_id?.slice(1)}`);
      const standingWater = feature.properties.entity_kind === "waterbody";
      qid.textContent = matching
        ? `${standingWater ? "Stehendes Gewässer" : "Fließgewässer"} · ${identifier}`
        : identifier;
      identity.append(name, qid);

      const badge = document.createElement("span");
      badge.className = "availability";
      badge.textContent = standingWater ? "Gewässerdaten" : available ? "Diagramm" : "noch ohne Diagramm";
      control.append(identity, badge);
      item.append(control);
      elements.riverList.append(item);
      if (focusedRiver && focusedRiver === control.dataset.overviewRiver) {
        control.focus({ preventScroll: true });
      }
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
          if (feature.properties.diagram_available || feature.properties.detail_available) {
            layer.on("click", () => selectRiver(feature.properties.river_id || feature.properties.wikidata_id, true));
          }
        }
      }
    ).addTo(map);
  }

  function renderExampleRivers() {
    elements.exampleRiverLinks.replaceChildren();
    for (const name of ["Sperrlutter", "Sieber"]) {
      const entry = state.manifest.rivers.find((river) => river.name === name);
      if (!entry) {
        continue;
      }
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = name;
      button.addEventListener("click", () => selectRiver(entry.river_id || entry.wikidata_id, true));
      elements.exampleRiverLinks.append(button);
    }
    elements.exampleRivers.hidden = !elements.exampleRiverLinks.childElementCount;
  }

  function addMetadataRow(list, term, value) {
    if (value === null || value === undefined || value === "") {
      return;
    }
    const dt = document.createElement("dt");
    if (list === elements.riverMetadata) term = term.replace(/\s*\([^)]*\)/g, "");
    dt.textContent = term;
    const dd = document.createElement("dd");
    if (value instanceof Node) {
      dd.append(value);
    } else {
      dd.textContent = String(value);
    }
    if (list === elements.riverMetadata && ["Länge", "Wasserfläche", "Umfang"].includes(term)) {
      dt.classList.add("water-measurement"); dd.classList.add("water-measurement");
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

  function wikidataLink(qid, label = qid) {
    const link = document.createElement("a");
    link.href = `https://www.wikidata.org/wiki/${encodeURIComponent(qid)}`;
    link.target = "_blank";
    link.rel = "noreferrer";
    link.textContent = label;
    return link;
  }

  function osmObjectLink(record) {
    const link = document.createElement("a");
    link.href = `https://www.openstreetmap.org/${record.object_type}/${record.osm_id}`;
    link.target = "_blank";
    link.rel = "noreferrer";
    link.textContent = `${record.object_type} ${record.osm_id}`;
    return link;
  }

  function osmEditLink(record) {
    const url = osmEditor.webEditUrl(record, editPosition(record));
    if (!url) {
      return null;
    }
    const link = externalLink(
      url,
      "bearbeiten"
    );
    link.className = "osm-edit-link";
    link.title = "Im bevorzugten OpenStreetMap-Editor bearbeiten";
    return link;
  }

  function osmObjectReference(record, editable = false) {
    const fragment = document.createDocumentFragment();
    fragment.append(osmObjectLink(record));
    const editLink = editable ? osmEditLink(record) : null;
    if (editLink) {
      fragment.append(" · ", editLink);
    }
    return fragment;
  }

  function osmObjectLabel(record) {
    const labels = { node: "Node", way: "Way", relation: "Relation" };
    return `${labels[record.object_type] || record.object_type} ${record.osm_id}`;
  }

  function expertEditLink(url, label, symbol, className) {
    const link = externalLink(url, "");
    link.className = `expert-edit-link ${className}`;
    link.title = label;
    link.setAttribute("aria-label", label);
    const icon = document.createElement("span");
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = symbol;
    link.append(icon);
    return link;
  }

  function expertNameEditLinks(records) {
    const controls = document.createElement("span");
    controls.className = "expert-edit-links";
    controls.setAttribute("role", "group");
    controls.setAttribute("aria-label", "Bearbeitungslinks für abweichende OSM-Namen");
    const seen = new Set();
    records.forEach((record) => {
      const object = osmEditor.validObject(record);
      if (!object) return;
      const key = `${object.objectType}/${object.objectId}`;
      if (seen.has(key)) return;
      seen.add(key);
      const objectLabel = osmObjectLabel(record);
      controls.append(
        expertEditLink(
          osmEditor.webEditUrl(record, editPosition(record)),
          `${objectLabel} über OpenStreetMap bearbeiten`,
          "✎",
          "expert-edit-link-osm"
        ),
        expertEditLink(
          osmEditor.josmRemoteUrl(record),
          `${objectLabel} in JOSM öffnen`,
          "J",
          "expert-edit-link-josm"
        )
      );
    });
    return controls.childElementCount ? controls : null;
  }

  function osmMetadataObjects(river, role) {
    const records = river.metadata?.osm_objects;
    if (!Array.isArray(records)) {
      return [];
    }
    return role
      ? records.filter((record) => record.roles?.includes(role))
      : records;
  }

  function osmNameTags(records) {
    return metadataApi.osmNames(records);
  }

  function osmRiverNameObjects(river) {
    const endpointNodeIds = new Set([
      river.source_node_id,
      river.mouth_node_id
    ]);
    return osmMetadataObjects(river, "main").filter((record) =>
      record.object_type !== "node" || !endpointNodeIds.has(record.osm_id)
    );
  }

  function osmWaterbodyIdentifiers(river) {
    return metadataApi.osmWaterbodyIds(osmMetadataObjects(river));
  }

  function osmRecordsForObject(river, record) {
    const identities = new Set();
    const add = (type, id) => {
      if (type && id !== undefined && id !== null) {
        identities.add(`${type}/${id}`);
      }
    };
    add(record.object_type, record.osm_id);
    add("node", record.node_id);
    add("way", record.way_id);
    (record.way_ids || []).forEach((id) => add("way", id));
    add("relation", record.relation_id);
    add(record.boundary_object_type, record.boundary_osm_id);
    return osmMetadataObjects(river).filter((candidate) =>
      identities.has(`${candidate.object_type}/${candidate.osm_id}`)
    );
  }

  function displayedOsmWayIds(entry, river) {
    if (!entry?.osm_way_ids?.length) return [];
    if (river.entity_kind === "waterbody") {
      return entry.osm_relation_ids?.length ? [] : [...new Set(entry.osm_way_ids)];
    }
    return entry.river_id?.startsWith("W") ? [Number(entry.river_id.slice(1))] : [];
  }

  function renderRiverMetadata(entry, river) {
    elements.riverIdentifiers.replaceChildren();
    elements.riverMetadata.replaceChildren();
    if (river.wikidata_id) {
      addMetadataRow(elements.riverIdentifiers, "Wikidata-ID", wikidataLink(river.wikidata_id));
    }
    if (entry.osm_relation_ids && entry.osm_relation_ids.length) {
      addMetadataRow(
        elements.riverIdentifiers,
        "OSM-Relation",
        osmRelationLinks(entry.osm_relation_ids)
      );
    }
    const wayIds = displayedOsmWayIds(entry, river);
    if (wayIds.length) {
      const links = document.createDocumentFragment();
      wayIds.forEach((wayId, index) => {
        if (index) links.append(", ");
        const link = osmObjectLink({ object_type: "way", osm_id: wayId });
        link.textContent = String(wayId);
        links.append(link);
      });
      addMetadataRow(elements.riverIdentifiers, "OSM-Way", links);
    }
    const osmWaterbodyIds = osmWaterbodyIdentifiers(river);
    if (osmWaterbodyIds.length) {
      addMetadataRow(
        elements.riverIdentifiers,
        "LAWA-Gewässerkennzahl",
        waterbodyIdentifierCell(osmWaterbodyIds, {label: "OpenStreetMap"})
      );
    }
    for (const { name, entries } of osmSwissWaterbodyIdentifiers(river)) {
      addMetadataRow(elements.riverIdentifiers, name, waterbodyIdentifierCell(entries, {label: "OpenStreetMap"}));
    }
    renderDibavodIdentifier(river, null);
    if (river.entity_kind === "waterbody") {
      addMetadataRow(elements.riverMetadata, "Gewässertyp", sourceKindLabel(river.waterbody_kind));
      const waterArea = formatWaterArea(river.area_m2);
      const geometrySource = {label: "OpenStreetMap", detail: "Aus der Gewässergeometrie berechnet."};
      if (waterArea) addMetadataRow(elements.riverMetadata, "Wasserfläche", valueWithSource(waterArea, geometrySource));
      if (Number.isFinite(river.perimeter_m)) addMetadataRow(elements.riverMetadata, "Umfang",
        valueWithSource(metadataApi.formatCalculatedKilometres(river.perimeter_m / 1000), geometrySource));
      const connections = document.createDocumentFragment();
      (river.connections || []).forEach((connection, index) => {
        if (index) connections.append(", ");
        const link = document.createElement("a");
        const id = connection.river_id;
        link.href = "#" + (id.startsWith("Q") ? riverIds.wikidataHash(id) :
          riverIds.osmHash(id.slice(1), "", id.startsWith("R") ? "relation" : "way"));
        link.textContent = connection.name;
        connections.append(link);
      });
      addMetadataRow(elements.riverMetadata, "Verbundene Fließgewässer", connections);
      return;
    }
    const waterbodies = state.manifest.rivers.filter((candidate) =>
      candidate.entity_kind === "waterbody" &&
      candidate.connected_river_ids?.includes(state.selectedRiverId));
    if (waterbodies.length) {
      const links = document.createDocumentFragment();
      waterbodies.forEach((waterbody, index) => {
        if (index) links.append(", ");
        const link = document.createElement("a");
        const id = waterbody.river_id || waterbody.wikidata_id;
        link.href = "#" + (id.startsWith("Q") ? riverIds.wikidataHash(id) :
          riverIds.osmHash(id.slice(1), "", id.startsWith("R") ? "relation" : "way"));
        link.textContent = waterbody.name;
        links.append(link);
      });
      addMetadataRow(elements.riverMetadata, "Verbundene Wasserflächen", links);
    }
    addMetadataRow(elements.riverMetadata, "Länge", metadataApi.formatCalculatedKilometres(river.main_length_km));
    addMetadataRow(elements.riverMetadata, "Quelle", sourceDescription(river));
    renderRiverElevations(river);
    addMetadataRow(elements.riverMetadata, "Erfasste Wegpunkte", river.events.length);
    if (river.branches.length) {
      const sides = { left: 0, right: 0, unknown: 0 };
      river.branches.forEach((branch) => {
        if (branch.side === "left" || branch.side === "right") {
          sides[branch.side] += 1;
        } else {
          sides.unknown += 1;
        }
      });
      const sideCounts = [`links: ${sides.left}`, `rechts: ${sides.right}`];
      if (sides.unknown) {
        sideCounts.push(`Seite unbekannt: ${sides.unknown}`);
      }
      addMetadataRow(
        elements.riverMetadata,
        "Nebengewässer",
        `${river.branches.length} (${sideCounts.join(", ")})`
      );
    }
    const sideTributaries = river.branches.reduce(
      (count, branch) => count + (branch.side_tributaries || []).length, 0
    );
    if (sideTributaries) {
      addMetadataRow(elements.riverMetadata, "Zuflüsse zu Seitenarmen", sideTributaries);
    }
    const areas = river.metadata && river.metadata.traversed_areas;
    if (Array.isArray(areas)) {
      [["administrative", "Durchflossene Verwaltungsgebiete"],
        ["protected", "Durchflossene Schutzgebiete"]].forEach(([category, label]) => {
        const selected = areas.filter((area) => area.category === category);
        if (!selected.length) return;
        const links = document.createDocumentFragment();
        selected.forEach((area, index) => {
          if (index) links.append(", ");
          const name = area.name || `${area.object_type}/${area.osm_id}`;
          links.append(externalLink(
            `https://www.openstreetmap.org/${area.object_type}/${area.osm_id}`,
            name
          ));
          if (area.wikidata_id) {
            links.append(" (", wikidataLink(area.wikidata_id), ")");
          }
        });
        addMetadataRow(elements.riverMetadata, label, links);
      });
    }
  }

  function externalLink(url, label) {
    const link = document.createElement("a");
    link.href = url;
    link.target = "_blank";
    link.rel = "noreferrer";
    link.referrerPolicy = "no-referrer";
    link.textContent = label;
    return link;
  }

  function svgNode(name, attributes = {}) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", name);
    Object.entries(attributes).forEach(([key, value]) =>
      node.setAttribute(key, value)
    );
    return node;
  }

  function projectIcon(project) {
    const svg = svgNode("svg", {
      viewBox: "0 0 24 24",
      "aria-hidden": "true",
      focusable: "false"
    });
    svg.classList.add("metadata-project-icon", `metadata-project-icon-${project}`);
    if (project === "wikidata") {
      [
        [2, 4, 2, 16, "#990000"],
        [6, 4, 1.5, 16, "#339966"],
        [9.5, 4, 3, 16, "#006699"],
        [14.5, 4, 1.5, 16, "#990000"],
        [18, 4, 4, 16, "#339966"]
      ].forEach(([x, y, width, height, fill]) =>
        svg.append(svgNode("rect", { x, y, width, height, fill }))
      );
    } else if (project === "wikipedia") {
      const letter = svgNode("text", {
        x: "12",
        y: "18",
        "text-anchor": "middle"
      });
      letter.textContent = "W";
      svg.append(letter);
    } else {
      svg.append(
        svgNode("circle", { cx: "12", cy: "13", r: "7" }),
        svgNode("path", { d: "M12 2 7.5 8h3v5h3V8h3z" })
      );
    }
    return svg;
  }

  function projectLink(url, label, project, language) {
    const link = externalLink(url, label);
    const text = document.createElement("span");
    text.textContent = label;
    link.replaceChildren(projectIcon(project), text);
    if (language) {
      const badge = document.createElement("span");
      badge.className = "metadata-link-language";
      badge.textContent = language;
      badge.setAttribute("lang", language);
      link.append(badge);
      link.setAttribute("aria-label", `${label} (${language})`);
    }
    return link;
  }

  function renderMetadataLinks(data) {
    const links = document.createElement("nav");
    links.className = "metadata-links";
    links.setAttribute("aria-label", "Projekt- und Wissenslinks");
    links.append(projectLink(
      `https://www.wikidata.org/wiki/${encodeURIComponent(data.qid)}`,
      "Wikidata",
      "wikidata"
    ));
    data.wikipedia.forEach((entry) => {
      links.append(projectLink(
        entry.url,
        "Wikipedia",
        "wikipedia",
        entry.language
      ));
    });
    if (data.commons) {
      links.append(projectLink(
        data.commons,
        "Wikimedia Commons",
        "commons"
      ));
    }
    return links;
  }

  function roundUpTwo(value) {
    return Math.ceil(Number((value * 100).toPrecision(15))) / 100;
  }

  function formatWaterArea(squareMetres) {
    if (!Number.isFinite(squareMetres) || squareMetres <= 0) return null;
    const area = roundUpTwo(squareMetres / 1000000);
    return area > 0 ? `${formatNumber(area, 2)} km²` : null;
  }

  function formatArea(entry) {
    if (entry.squareMetres === null) {
      return `${formatNumber(entry.amount)} ${entry.unitQid || "unbekannte Einheit"}`;
    }
    if (entry.squareMetres >= 1000000) {
      return `${formatNumber(entry.squareMetres / 1000000, 3)} km²`;
    }
    if (entry.squareMetres >= 10000) {
      return `${formatNumber(entry.squareMetres / 10000, 3)} ha`;
    }
    return `${formatNumber(entry.squareMetres, 3)} m²`;
  }

  function formatVolume(entry) {
    if (entry.cubicMetres === null) {
      return `${formatNumber(entry.amount)} ${entry.unitQid || "unbekannte Einheit"}`;
    }
    if (entry.cubicMetres >= 1000000000) {
      return `${formatNumber(entry.cubicMetres / 1000000000, 3)} km³`;
    }
    return `${formatNumber(entry.cubicMetres, 3)} m³`;
  }

  function valueWithSource(value, ...sources) {
    if (!sources.length) return value;
    const content = document.createDocumentFragment();
    const source = document.createElement("span");
    source.className = "metadata-source";
    const button = document.createElement("button");
    button.type = "button";
    const names = sources.map(({label}) => label).join(" · ");
    button.setAttribute("aria-label", `Quelle: ${names}`);
    const icon = document.createElement("span");
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = "i";
    button.append(icon);
    const tooltip = document.createElement("span");
    tooltip.className = "metadata-source-tooltip";
    tooltip.setAttribute("aria-hidden", "true");
    tooltip.textContent = names;
    const panel = document.createElement("span");
    panel.className = "metadata-source-panel";
    panel.setAttribute("popover", "auto");
    for (const {label, url, detail} of sources) {
      const row = document.createElement("span");
      const heading = document.createElement("strong");
      heading.textContent = label;
      row.append(heading);
      if (url) row.append(externalLink(url, label === "OpenStreetMap" ? "OSM-Objekt öffnen" : "Wikidata-Aussage öffnen"));
      if (detail) row.append(detail);
      panel.append(row);
    }
    button.popoverTargetElement = panel;
    source.append(button, tooltip, panel);
    content.append(value, " ", source);
    return content;
  }

  function wikidataStatementUrl(qid, property, statementId) {
    const fragment = typeof statementId === "string" && statementId.startsWith(qid + "$")
      ? statementId : property;
    return `https://www.wikidata.org/wiki/${qid}#${fragment}`;
  }

  function renderRiverElevations(river, facts) {
    elements.riverMetadata.querySelectorAll(".river-elevation").forEach(node => node.remove());
    const {source, mouth, difference, gradient} = metadataApi.riverElevations(river, facts);
    const altitude = (value, node, property) => value ? valueWithSource(
      `${formatNumber(value.metres)} m`, value.source === "OSM"
        ? {label: "OpenStreetMap", url: `https://www.openstreetmap.org/node/${node}`}
        : {label: "Wikidata", url: wikidataStatementUrl(river.wikidata_id, property)}
    ) : null;
    const calculated = (value, unit, detail) => value === null ? null :
      valueWithSource(`${formatNumber(value)} ${unit}`, {label: "Berechnet", detail});
    const rows = [
      ["Quellhöhe", altitude(source, river.source_node_id, "P885")],
      ["Mündungshöhe", altitude(mouth, river.mouth_node_id, "P403")],
      ["Höhenunterschied", calculated(difference, "m", "Quellhöhe minus Mündungshöhe.")],
      ["Mittleres Gefälle", calculated(gradient, "‰", "Höhenunterschied geteilt durch die Länge des Hauptlaufs.")]
    ];
    for (const [label, value] of rows) {
      if (value === null) continue;
      addMetadataRow(elements.riverMetadata, label, value);
      elements.riverMetadata.lastElementChild.classList.add("river-elevation");
      elements.riverMetadata.lastElementChild.previousElementSibling.classList.add("river-elevation");
    }
  }

  async function renderDrainageChain(river, data, requestId) {
    elements.riverMetadata.querySelectorAll(".drainage-chain").forEach(node => node.remove());
    const isCurrent = () => requestId === state.requestId && state.selectedRiver === river;
    const chain = await wikidataClient.loadDrainage(data.qid, data.facts.mouths, isCurrent);
    if (!isCurrent() || !chain.length) return;
    const links = document.createDocumentFragment();
    chain.forEach(({qid, label, url}, index) => {
      if (index) links.append(" → ");
      if (state.manifestByQid.has(qid)) {
        const link = document.createElement("a");
        link.href = "#" + riverIds.wikidataHash(qid);
        link.textContent = label;
        links.append(link);
      } else {
        links.append(externalLink(url, label));
      }
    });
    addMetadataRow(elements.riverMetadata, "Abfluss über",
      valueWithSource(links, {label: "Wikidata", url: wikidataStatementUrl(data.qid, "P403")}));
    elements.riverMetadata.lastElementChild.classList.add("drainage-chain");
    elements.riverMetadata.lastElementChild.previousElementSibling.classList.add("drainage-chain");
  }

  function renderWikidataMeasurements(facts, river) {
    elements.riverMetadata.querySelectorAll(".wikidata-measurement, .water-measurement").forEach(node => node.remove());
    const timeUnits = {Q11574:"s",Q7727:"min",Q25235:"h",Q573:"Tage",Q5151:"Monate",Q577:"Jahre"};
    const length = entry => entry.calculated ? metadataApi.formatCalculatedKilometres(entry.kilometres) :
      entry.kilometres === null ? `${formatNumber(entry.amount)} ${entry.unitQid || "unbekannte Einheit"}` : `${formatNumber(entry.kilometres, 9)} km`;
    const lengths = [...(facts?.lengths || [])];
    if (river.entity_kind !== "waterbody" && Number.isFinite(river.main_length_km)) lengths.push({kilometres:river.main_length_km, resolution:0, calculated:true});
    const areas = [...(facts?.areas || [])];
    if (river.entity_kind === "waterbody" && Number.isFinite(river.area_m2) && river.area_m2 > 0) areas.push({squareMetres:river.area_m2,resolution:0});
    const perimeters = [...(facts?.perimeters || [])];
    if (river.entity_kind === "waterbody" && Number.isFinite(river.perimeter_m)) perimeters.push({kilometres:river.perimeter_m/1000,resolution:0,calculated:true});
    const rows = [
      ["Einzugsgebiet", facts?.watershedAreas || [], formatArea, "squareMetres", "P2053"],
      ["Abflussmenge", (facts?.discharges || []).filter(value => Number.isFinite(value.cubicMetresPerSecond) && value.cubicMetresPerSecond >= 0),
        value => `${formatNumber(value.cubicMetresPerSecond, 3)} m³/s`, null, "P2225"],
      ["Wassererneuerungszeit", facts?.residenceTimes || [], entry => `${formatNumber(entry.amount)} ${timeUnits[entry.unitQid] || entry.unitQid || "unbekannte Einheit"}`, "amount"],
      ["Länge", lengths, length, "kilometres"],
      ["Vertikale Tiefe", facts?.depths || [], entry => entry.metres === null ? `${formatNumber(entry.amount)} ${entry.unitQid || "unbekannte Einheit"}` : `${formatNumber(entry.metres, 9)} m`, "metres"],
      ["Umfang", perimeters, entry => entry.calculated || entry.kilometres === null ? length(entry) : `${formatNumber(roundUpTwo(entry.kilometres), 2)} km`, "kilometres"],
      ["Wasserfläche", areas, entry => Number.isFinite(entry.squareMetres) ? formatWaterArea(entry.squareMetres) || "" : formatArea(entry), "squareMetres"],
      ["Volumen", facts?.volumes || [], formatVolume, "cubicMetres"]
    ];
    for (const [label, values, format, key, property] of rows) {
      if (!values.length) continue;
      const before = elements.riverMetadata.children.length;
      addMetadataRow(elements.riverMetadata, label, metadataValueList(key ? metadataApi.mergeMeasurements(values, key) : values, entry => {
        if (!property) return document.createTextNode(format(entry));
        const value = valueWithSource(format(entry), {
          label: "Wikidata", url: wikidataStatementUrl(river.wikidata_id, property, entry.statementId)
        });
        for (const place of entry.places || []) value.append(" · ", wikidataLink(place.qid, place.label));
        for (const date of entry.dates || []) value.append(` · ${date}`);
        if (entry.starts?.length) value.append(` · ab ${entry.starts.join(", ")}`);
        if (entry.ends?.length) value.append(` · bis ${entry.ends.join(", ")}`);
        return value;
      }));
      Array.from(elements.riverMetadata.children).slice(before).forEach(node => node.classList.add("wikidata-measurement"));
    }
  }

  function osmComparisonCell(entries) {
    const list = document.createElement("ul");
    list.className = "comparison-values";
    entries.forEach((entry) => {
      const item = document.createElement("li");
      const tag = document.createElement("code");
      tag.textContent = `${entry.key}=`;
      item.append(tag, entry.value, " · ", osmObjectLink(entry.record));
      list.append(item);
    });
    return list;
  }

  function dibavodComparison(river, wikidataIds) {
    // Older Wikidata imports stored integer IDs with a decimal zero suffix.
    const normalize = value => value.trim().replace(/^(\d+)\.0+$/, "$1");
    const entries = osmMetadataObjects(river, "main")
      .filter(record => ["way", "relation"].includes(record.object_type))
      .flatMap(record => (record.tags?.["dibavod:id"] || "").split(";")
        .map(value => value.trim()).filter(Boolean)
        .map(value => ({ key: "dibavod:id", value, record })));
    const osm = new Set(entries.map(({ value }) => normalize(value)));
    const wikidata = new Set((wikidataIds || []).map(normalize).filter(Boolean));
    const values = [...new Set([...osm, ...wikidata])].map(value => ({
      value, osm: osm.has(value), wikidata: wikidata.has(value)
    }));
    return { entries, values };
  }

  function renderDibavodIdentifier(river, wikidataIds) {
    const list = elements.riverIdentifiers;
    list.querySelectorAll(".dibavod-identifier").forEach(node => node.remove());
    const { values } = dibavodComparison(river, wikidataIds);
    if (!values.length) return;
    const valueList = metadataValueList(values, entry => {
      const sources = [];
      if (entry.osm) sources.push({label: "OpenStreetMap"});
      if (entry.wikidata) sources.push({label: "Wikidata", url: wikidataStatementUrl(river.wikidata_id, "P7227")});
      return valueWithSource(entry.value, ...sources);
    });
    const start = list.children.length;
    addMetadataRow(list, "DIBAVOD-ID (Tschechien)", valueList);
    Array.from(list.children).slice(start).forEach(node => node.classList.add("dibavod-identifier"));
  }

  function osmSwissWaterbodyIdentifiers(river) {
    const records = osmMetadataObjects(river, "main").filter(record =>
      ["way", "relation"].includes(record.object_type));
    return [["ref:gewiss", "GEWISS (Schweiz)"], ["ref:gwlnr", "GWLNR (Schweiz)"]]
      .map(([key, name]) => ({
        name,
        entries: records.flatMap(record => (record.tags?.[key] || "").split(";")
          .map(value => value.trim()).filter(Boolean).map(value => ({ key, value, record })))
      }))
      .filter(({ entries }) => entries.length);
  }

  function waterbodyIdentifierCell(identifiers, source) {
    const values = [...new Set(identifiers.map((entry) =>
      typeof entry === "string" ? entry : entry.value
    ))];
    return metadataValueList(values, (value) => source ? valueWithSource(value, source) : document.createTextNode(value));
  }

  function wikidataComparisonCell(entries) {
    const list = document.createElement("ul");
    list.className = "comparison-values";
    entries.forEach((entry) => {
      const item = document.createElement("li");
      const kind = entry.kind === "label" ? "Label" : "Alias";
      item.textContent = `${entry.value} · ${kind} (${entry.language})`;
      list.append(item);
    });
    return list;
  }

  function comparisonStatus(status, label) {
    const symbols = {
      exact: "✓",
      close: "✓",
      variant: "≈",
      partial: "≈",
      different: "≠",
      missing: "∅",
      unverified: "?",
      unsupported: "!",
      osm_only: "O",
      wikidata_only: "W"
    };
    const badge = document.createElement("span");
    badge.className = `comparison-status comparison-status-${status}`;
    badge.textContent = symbols[status] || "?";
    badge.title = label;
    badge.setAttribute("aria-label", label);
    return badge;
  }

  function renderNameComparison(osmEntries, wikidataEntries) {
    const statuses = {
      exact: "identisch",
      variant: "Schreibvariante",
      osm_only: "nur OSM",
      wikidata_only: "nur Wikidata"
    };
    const table = document.createElement("table");
    table.className = "name-comparison";
    const caption = document.createElement("caption");
    caption.textContent = "Namensabgleich";
    const head = document.createElement("thead");
    const headingRow = document.createElement("tr");
    ["OpenStreetMap", "Wikidata", "Ergebnis"].forEach((label, index) => {
      const heading = document.createElement("th");
      heading.scope = "col";
      heading.textContent = label;
      if (index === 2) {
        heading.className = "comparison-result";
      }
      headingRow.append(heading);
    });
    head.append(headingRow);
    const body = document.createElement("tbody");
    metadataApi.compareNames(osmEntries, wikidataEntries).forEach((group) => {
      const row = document.createElement("tr");
      const osm = document.createElement("td");
      const wikidata = document.createElement("td");
      const result = document.createElement("td");
      result.className = "comparison-result";
      if (group.osm.length) {
        osm.append(osmComparisonCell(group.osm));
        if (state.expertMode && group.status !== "exact") {
          const editLinks = expertNameEditLinks(group.osm.map((entry) => entry.record));
          if (editLinks) osm.append(editLinks);
        }
      } else {
        osm.textContent = "—";
      }
      if (group.wikidata.length) {
        wikidata.append(wikidataComparisonCell(group.wikidata));
      } else {
        wikidata.textContent = "—";
      }
      result.append(comparisonStatus(group.status, statuses[group.status]));
      row.append(osm, wikidata, result);
      body.append(row);
    });
    table.append(caption, head, body);
    return table;
  }

  function formatNumber(value, maximumFractionDigits = 2) {
    return new Intl.NumberFormat("de-DE", {
      maximumFractionDigits
    }).format(value);
  }

  function metadataValueList(items, formatter) {
    if (!items.length) {
      return document.createTextNode("—");
    }
    const list = document.createElement("ul");
    list.className = "comparison-values";
    items.forEach((item) => {
      const row = document.createElement("li");
      row.append(formatter(item));
      list.append(row);
    });
    return list;
  }

  function linkedFact(item) {
    if (!item.qid) {
      return document.createTextNode(item.label);
    }
    const label = item.label === item.qid
      ? item.qid
      : `${item.label} (${item.qid})`;
    return wikidataLink(item.qid, label);
  }

  const sourceKindLabels = {
    spring: "Quelle",
    hot_spring: "Quelle",
    confluence: "Zusammenfluss",
    lake: "See",
    reservoir: "Stausee",
    pond: "Teich",
    basin: "Becken",
    water: "Gewässer",
    wetland: "Feuchtgebiet",
    bog: "Moor",
    fen: "Niedermoor",
    marsh: "Sumpf",
    swamp: "Sumpf",
    reedbed: "Röhricht",
    wet_meadow: "Feuchtwiese"
  };

  function sourceNodeRecord(river) {
    return osmMetadataObjects(river).find((record) =>
      record.object_type === "node" &&
      record.osm_id === river.source_node_id
    ) || null;
  }

  function sourceObjectKind(kind, tags = {}) {
    if (tags.natural === "spring") {
      return "spring";
    }
    if (tags.natural === "wetland") {
      return tags.wetland || "wetland";
    }
    return kind;
  }

  function sourceKindLabel(kind, tags = {}) {
    const resolvedKind = sourceObjectKind(kind, tags);
    return sourceKindLabels[resolvedKind] ||
      (resolvedKind ? String(resolvedKind) : "Quellpunkt");
  }

  function sourceDescription(river) {
    if (river.source_donor) {
      return river.source_donor.name
        ? `Ausleitung aus ${river.source_donor.name}`
        : "Ausleitung aus einem Quellfluss";
    }
    if (river.source_branches?.length) {
      const names = river.source_branches
        .map((branch) => branch.name)
        .filter(Boolean);
      return names.length
        ? `Zusammenfluss von ${new Intl.ListFormat("de", {
          style: "long",
          type: "conjunction"
        }).format(names)}`
        : "Zusammenfluss mehrerer Quellflüsse";
    }
    if (river.source_waterbody) {
      const type = sourceKindLabel(river.source_waterbody.kind);
      return river.source_waterbody.name
        ? `${type}: ${river.source_waterbody.name}`
        : type;
    }
    const record = sourceNodeRecord(river);
    const tags = record?.tags || {};
    const type = sourceKindLabel(sourceObjectKind(null, tags), tags);
    return tags.name ? `${type}: ${tags.name}` : type;
  }

  function modelSourceFacts(river) {
    if (river.source_donor) {
      return [{
        label: sourceDescription(river),
        qid: river.source_donor.wikidata_id || null
      }];
    }
    if (river.source_waterbody) {
      return [{
        label: sourceDescription(river),
        qid: river.source_waterbody.wikidata_id || null
      }];
    }
    if (river.source_branches?.length) {
      return river.source_branches.map((branch) => ({
        label: branch.name ? `Quellfluss: ${branch.name}` : "Quellfluss",
        qid: branch.wikidata_id || null
      }));
    }
    const record = sourceNodeRecord(river);
    const qid = record?.tags?.wikidata;
    return [{
      label: sourceDescription(river),
      qid: /^Q[1-9]\d*$/.test(qid || "") ? qid : null
    }];
  }

  function modelMouthFacts(river) {
    if (!river.mouth_receiver) {
      return [{ label: "Mündungspunkt", qid: null }];
    }
    return [{
      label: river.mouth_receiver.name || "Mündungsgewässer",
      qid: river.mouth_receiver.wikidata_id || null
    }];
  }

  function tributarySideLabel(side) {
    return {
      left: "Links",
      right: "Rechts"
    }[side] || null;
  }

  function tributarySideValue(entry) {
    const label = tributarySideLabel(entry.side);
    if (label) {
      return document.createTextNode(label);
    }
    return wikidataLink(entry.qid, `nicht unterstützt (${entry.qid})`);
  }

  function factStatus(status, label) {
    return comparisonStatus(status, label);
  }

  function formatFactLength(entry) {
    if (entry.kilometres === null) {
      return `${formatNumber(entry.amount)} ${entry.unitQid || "unbekannte Einheit"}`;
    }
    return Number.isFinite(entry.kilometres)
      ? `${formatNumber(entry.kilometres, entry.kilometres < 1 ? 3 : 2)} km`
      : "—";
  }

  function lengthFactResult(comparison) {
    if (comparison.differencePercent !== null) {
      return `${formatNumber(comparison.differencePercent, 1)} % Unterschied`;
    }
    return {
      missing: "fehlt in Wikidata",
      unverified: "nicht vergleichbar",
      unsupported: "Einheit nicht vergleichbar"
    }[comparison.status];
  }

  function structuredFactValue(item) {
    if (item.objectType) {
      return externalLink(
        `https://www.openstreetmap.org/${item.objectType}/${item.objectId}`, item.label
      );
    }
    if (item.qid) {
      return item.url ? externalLink(item.url, item.label) : wikidataLink(item.qid, item.label);
    }
    return document.createTextNode(
      item.kilometres === undefined ? item.label || item.value : formatFactLength(item)
    );
  }

  function appendStructuredFactRow(body, row) {
    if (!row.osm.length && !row.wikidata.length) return;
    addFactRow(
      body,
      row.label,
      metadataValueList(row.osm, structuredFactValue),
      metadataValueList(row.wikidata, structuredFactValue),
      factStatus(row.status, row.labelResult ?? lengthFactResult(row)),
      row.explanation
    );
  }

  function addFactRow(body, label, modelValue, wikidataValue, result, explanation = null) {
    label = label.replace(/\s*\(P\d+\)/g, "");
    const row = document.createElement("tr");
    const heading = document.createElement("th");
    heading.scope = "row";
    if (explanation) {
      const term = document.createElement("abbr");
      term.textContent = label;
      term.title = explanation;
      term.tabIndex = 0;
      term.className = "fact-term";
      heading.append(term);
    } else {
      heading.textContent = label;
    }
    const model = document.createElement("td");
    const wikidata = document.createElement("td");
    const comparison = document.createElement("td");
    comparison.className = "comparison-result";
    model.append(modelValue);
    wikidata.append(wikidataValue);
    comparison.append(result);
    row.append(heading, model, wikidata, comparison);
    body.append(row);
  }

  function directTributaryCount(river) {
    return (river.branches || []).filter((branch) =>
      branch.kind === "tributary"
    ).length;
  }

  function throughWaterbodyCount(river) {
    const waterbodyKinds = new Set([
      "lake",
      "pond",
      "reservoir",
      "basin",
      "water"
    ]);
    return (river.passages || []).filter((passage) =>
      waterbodyKinds.has(passage.kind)
    ).length;
  }

  function administrativeAreaCell(areas, matchedQids) {
    const matches = (areas || []).filter((area) =>
      area.category === "administrative" &&
        matchedQids.includes(area.wikidata_id)
    );
    if (!matches.length) {
      const count = (areas || []).filter(
        (area) => area.category === "administrative"
      ).length;
      return document.createTextNode(
        count ? `${count} Gebiete erfasst` : "keine Gebiete erfasst"
      );
    }
    return metadataValueList(matches, (area) => externalLink(
      `https://www.openstreetmap.org/${area.object_type}/${area.osm_id}`,
      area.name || area.wikidata_id
    ));
  }

  function renderFactComparison(river, facts) {
    const table = document.createElement("table");
    table.className = "name-comparison fact-comparison";
    const head = document.createElement("thead");
    const headingRow = document.createElement("tr");
    ["Merkmal", "OSM-Modell", "Wikidata", "Ergebnis"].forEach((label, index) => {
      const heading = document.createElement("th");
      heading.scope = "col";
      heading.textContent = label;
      if (index === 3) {
        heading.className = "comparison-result";
      }
      headingRow.append(heading);
    });
    head.append(headingRow);
    const body = document.createElement("tbody");
    const records = osmRiverNameObjects(river);
    const standing = river.entity_kind === "waterbody";
    appendStructuredFactRow(body, metadataApi.operatorFactRow(records, facts?.operators || []));
    const relationRow = metadataApi.osmRelationFactRow(records, facts || {});
    if (relationRow) appendStructuredFactRow(body, relationRow);

    const administrativeAreas = river.metadata?.traversed_areas || [];
    const administrativeEntities = facts?.administrativeEntities || [];
    const administrativeComparison = metadataApi.compareAdministrativeEntities(
      administrativeAreas,
      administrativeEntities
    );
    const administrativeLabels = {
      exact: "P131-Zuordnung bestätigt",
      partial: "P131 teilweise bestätigt",
      missing: "keine P131-Angabe",
      unverified: "P131 nicht zuordenbar"
    };
    if (administrativeAreas.some(area => area.category === "administrative") || administrativeEntities.length) {
      addFactRow(
        body,
        "Gebietszuordnung",
        administrativeAreaCell(
          administrativeAreas,
          administrativeComparison.matchedQids
        ),
        administrativeEntities.length
          ? metadataValueList(administrativeEntities, (entity) =>
            wikidataLink(entity.qid, entity.label)
          )
          : document.createTextNode("—"),
        factStatus(
          administrativeComparison.status,
          administrativeLabels[administrativeComparison.status]
        ),
        "Wikidata P131 beschreibt eine Gebietszuordnung, während das OSM-Modell räumliche Überschneidungen mit Verwaltungsgebieten erfasst. Verglichen werden deshalb nur identische Wikidata-IDs; die vollständige OSM-Liste steht in den Gewässerdaten."
      );
    }

    const osmWaterbodyIds = osmWaterbodyIdentifiers(river);
    const wikidataWaterbodyIds = facts?.waterbodyIds || [];
    const waterbodyIdStatus = metadataApi.compareWaterbodyIds(
      osmWaterbodyIds,
      wikidataWaterbodyIds
    );
    const waterbodyIdLabels = {
      exact: "stimmt überein",
      partial: "teilweise übereinstimmend",
      different: "abweichend",
      missing: "fehlt in Wikidata",
      unverified: "fehlt in OSM"
    };
    if (osmWaterbodyIds.length || wikidataWaterbodyIds.length) {
      addFactRow(
        body,
        "LAWA-Gewässerkennzahl",
        osmWaterbodyIds.length
          ? waterbodyIdentifierCell(osmWaterbodyIds)
          : document.createTextNode("—"),
        waterbodyIdentifierCell(wikidataWaterbodyIds),
        factStatus(waterbodyIdStatus, waterbodyIdLabels[waterbodyIdStatus])
      );
    }

    if (standing) {
      metadataApi.waterbodyFactRows(records, facts || {}, river).forEach(row =>
        appendStructuredFactRow(body, row)
      );
    } else {
      appendFlowFactRows(body, river, facts);
    }

    const details = document.createElement("details");
    const summary = document.createElement("summary");
    details.className = "metadata-fact-comparison";
    summary.textContent = "Faktenabgleich";
    table.setAttribute("aria-label", summary.textContent);
    table.append(head, body);
    details.append(summary, table);
    return details;
  }

  function appendFlowFactRows(body, river, facts) {
    const lengths = facts?.lengths || [];
    const lengthComparison = metadataApi.compareLength(river.main_length_km, lengths);
    addFactRow(
      body,
      "Länge",
      document.createTextNode(metadataApi.formatCalculatedKilometres(river.main_length_km)),
      metadataValueList(lengths, entry => document.createTextNode(formatFactLength(entry))),
      factStatus(lengthComparison.status, lengthFactResult(lengthComparison))
    );

    const entityLabels = {
      exact: "stimmt überein",
      partial: "teilweise übereinstimmend",
      different: "abweichend",
      missing: "fehlt in Wikidata",
      unverified: "kein Wikidata-Bezug im OSM-Modell"
    };
    [
      ["Quelle", modelSourceFacts(river), facts?.sources || []],
      ["Mündung", modelMouthFacts(river), facts?.mouths || []]
    ].forEach(([label, modelItems, wikidataItems]) => {
      const status = metadataApi.compareEntityIds(
        modelItems.map((item) => item.qid),
        wikidataItems
      );
      addFactRow(
        body,
        label,
        metadataValueList(modelItems, linkedFact),
        metadataValueList(wikidataItems, linkedFact),
        factStatus(status, entityLabels[status])
      );
    });

    const modelSide = river.mouth_receiver?.bank || null;
    const wikidataSides = facts?.tributarySides || [];
    const sideStatus = metadataApi.compareTributarySide(
      modelSide,
      wikidataSides
    );
    const suggestedSide = metadataApi.tributarySideCorrection(river.mouth_receiver, facts);
    const sideLabels = {
      exact: "stimmt überein",
      partial: "mehrdeutige Wikidata-Angabe",
      different: "abweichend",
      missing: "fehlt in Wikidata",
      unsupported: "Wikidata-Wert nicht unterstützt",
      unverified: "nicht aus OSM ermittelbar"
    };
    addFactRow(
      body,
      "Orografische Zuflussseite",
      document.createTextNode(
        modelSide
          ? tributarySideLabel(modelSide)
          : "—"
      ),
      metadataValueList(wikidataSides, tributarySideValue),
      factStatus(sideStatus, suggestedSide
        ? `Wikidata-Korrektur (P3871) nach OSM: ${tributarySideLabel(suggestedSide)}`
        : sideLabels[sideStatus]),
      "Links und rechts beziehen sich auf die Fließrichtung des Mündungsgewässers: flussabwärts blickend mündet der Zufluss auf der linken oder rechten Seite."
    );

    const countLabels = {
      exact: "stimmt überein",
      different: "abweichend",
      missing: "fehlt in Wikidata",
      unverified: "nicht vergleichbar"
    };

    [
      ["Direkte Nebenflüsse", directTributaryCount(river), facts?.tributaries || []],
      [
        "Durchflossene Gewässer",
        throughWaterbodyCount(river),
        facts?.throughWaterbodies || []
      ]
    ].forEach(([label, modelCount, wikidataItems]) => {
      if (modelCount === 0 && wikidataItems.length === 0) return;
      const status = metadataApi.compareCounts(modelCount, wikidataItems);
      addFactRow(
        body,
        label,
        document.createTextNode(String(modelCount)),
        document.createTextNode(
          wikidataItems.length ? String(wikidataItems.length) : "—"
        ),
        factStatus(status, countLabels[status])
      );
    });
  }

  function renderWikidataIdentifiers(river, facts) {
    elements.riverIdentifiers.querySelectorAll(".wikidata-drainage-code, .wikidata-idvt").forEach(node => node.remove());
    if (facts?.drainageCodes?.length) {
      const before = elements.riverIdentifiers.children.length;
      addMetadataRow(elements.riverIdentifiers, "Gewässerkennzahl", waterbodyIdentifierCell(facts.drainageCodes,
        {label: "Wikidata", url: wikidataStatementUrl(river.wikidata_id, "P1183")}));
      Array.from(elements.riverIdentifiers.children).slice(before).forEach(node => node.classList.add("wikidata-drainage-code"));
    }
    if (facts?.idvtIds?.length) {
      const before = elements.riverIdentifiers.children.length;
      const values = metadataValueList([...new Set(facts.idvtIds)], value =>
        valueWithSource(value, {label: "Wikidata", url: wikidataStatementUrl(river.wikidata_id, "P12163")}));
      addMetadataRow(elements.riverIdentifiers, "IDVT (Tschechien)", values);
      Array.from(elements.riverIdentifiers.children).slice(before).forEach(node => node.classList.add("wikidata-idvt"));
    }
    const identifiers = facts?.waterbodyIds || [];
    if (!identifiers.length || osmWaterbodyIdentifiers(river).length) {
      return;
    }
    addMetadataRow(
      elements.riverIdentifiers,
      "LAWA-Gewässerkennzahl",
      waterbodyIdentifierCell(identifiers, {label: "Wikidata", url: wikidataStatementUrl(river.wikidata_id, "P3866")})
    );
  }

  function safeHttpsUrl(value, baseUrl) {
    try {
      const url = new URL(value, baseUrl);
      return url.protocol === "https:" ? url.href : null;
    } catch (error) {
      return null;
    }
  }

  function appendSafeAttribution(target, html) {
    if (!html) {
      return false;
    }
    const source = new DOMParser().parseFromString(html, "text/html").body;
    const appendNode = (parent, node) => {
      if (node.nodeType === 3) {
        parent.append(document.createTextNode(node.textContent));
        return;
      }
      if (node.nodeType !== 1 || ["SCRIPT", "STYLE"].includes(node.tagName)) {
        return;
      }
      if (node.tagName === "BR") {
        parent.append(" ");
        return;
      }
      if (node.tagName === "A") {
        const href = safeHttpsUrl(
          node.getAttribute("href"),
          "https://commons.wikimedia.org/"
        );
        if (href) {
          const link = externalLink(href, "");
          Array.from(node.childNodes).forEach((child) => appendNode(link, child));
          parent.append(link);
          return;
        }
      }
      Array.from(node.childNodes).forEach((child) => appendNode(parent, child));
    };
    Array.from(source.childNodes).forEach((node) => appendNode(target, node));
    return Boolean(target.textContent.trim());
  }

  function openImageViewer(subject, imageData, event) {
    if (event.button > 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const dialog = document.createElement("dialog");
    if (typeof dialog.showModal !== "function") return;
    event.preventDefault();
    const opener = event.currentTarget;
    dialog.className = "image-viewer";
    dialog.setAttribute("aria-label", `Großansicht: ${imageData.caption || subject}`);
    const close = document.createElement("button");
    close.type = "button";
    close.className = "image-viewer-close";
    close.textContent = "×";
    close.setAttribute("aria-label", "Großansicht schließen");
    close.autofocus = true;
    close.addEventListener("click", () => dialog.close());
    const figure = renderCommonsImage(subject, imageData, () => {
      figure.querySelector("img").src = imageData.thumbUrl;
    }, true);
    dialog.append(close, figure);
    dialog.addEventListener("click", click => {
      if (click.target === dialog) dialog.close();
    });
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (opener.isConnected) opener.focus({ preventScroll: true });
    }, { once: true });
    document.body.append(dialog);
    dialog.showModal();
  }

  function renderCommonsImage(subject, imageData, onError, expanded = false) {
    const figure = document.createElement("figure");
    figure.className = "wikidata-image";
    const originalUrl = safeHttpsUrl(imageData.originalUrl) || imageData.thumbUrl;
    const link = externalLink(expanded ? imageData.descriptionUrl : originalUrl, imageData.filename);
    link.className = "wikidata-image-link";
    if (!expanded) {
      link.setAttribute("aria-label", `Bild groß anzeigen: ${imageData.caption || subject}`);
      link.title = "Bild groß anzeigen";
      link.addEventListener("click", event => openImageViewer(subject, imageData, event));
    }
    const image = document.createElement("img");
    image.src = expanded ? originalUrl : imageData.thumbUrl;
    image.alt = imageData.caption || `${subject}: Bild aus Wikimedia Commons`;
    image.loading = expanded ? "eager" : "lazy";
    image.decoding = "async";
    image.referrerPolicy = "no-referrer";
    image.addEventListener("error", onError, { once: true });
    link.replaceChildren(image);

    const caption = document.createElement("figcaption");
    if (imageData.caption) {
      const description = document.createElement("span");
      description.className = "wikidata-image-description";
      description.textContent = imageData.caption;
      caption.append(description, document.createElement("br"));
    }
    caption.append("Foto: ");
    const author = document.createElement("span");
    if (!appendSafeAttribution(author, imageData.artistHtml) &&
        !appendSafeAttribution(author, imageData.creditHtml)) {
      author.textContent = "Urheber nicht angegeben";
    }
    caption.append(author, " · ");
    const licenseUrl = safeHttpsUrl(imageData.licenseUrl);
    if (imageData.licenseName && licenseUrl) {
      caption.append(externalLink(licenseUrl, imageData.licenseName), " · ");
    } else if (imageData.licenseName) {
      caption.append(imageData.licenseName, " · ");
    }
    caption.append(externalLink(
      imageData.descriptionUrl,
      "Wikimedia Commons"
    ));
    figure.append(link, caption);
    return figure;
  }

  function renderImageCarousel(subject, images, onEmpty) {
    const carousel = document.createElement("div");
    carousel.className = "image-carousel";
    carousel.setAttribute("role", "region");
    carousel.setAttribute("aria-roledescription", "Karussell");
    carousel.setAttribute("aria-label", `Bilder von ${subject}`);
    const slide = document.createElement("div");
    const controls = document.createElement("div");
    const dots = document.createElement("div");
    dots.className = "image-carousel-dots";
    dots.setAttribute("role", "group");
    dots.setAttribute("aria-label", "Bild auswählen");
    const status = document.createElement("span");
    status.className = "image-carousel-status";
    status.setAttribute("aria-live", "polite");
    let index = 0;
    const move = (position) => {
      index = (position + images.length) % images.length;
      render();
    };
    const button = (label, text, action, className) => {
      const control = document.createElement("button");
      control.type = "button";
      control.className = className;
      control.setAttribute("aria-label", label);
      control.textContent = text;
      control.addEventListener("click", action);
      return control;
    };
    const previous = button("Vorheriges Bild", "‹", () => move(index - 1),
      "image-carousel-arrow image-carousel-previous");
    const next = button("Nächstes Bild", "›", () => move(index + 1),
      "image-carousel-arrow image-carousel-next");
    controls.append(previous, next, dots);
    carousel.append(slide, controls, status);
    const render = () => {
      const image = images[index];
      slide.replaceChildren(renderCommonsImage(subject, image, () => {
        if (images[index] !== image) return;
        images.splice(index, 1);
        if (!images.length) {
          onEmpty();
          return;
        }
        index %= images.length;
        render();
      }));
      controls.hidden = images.length < 2;
      status.textContent = `Bild ${index + 1} von ${images.length}`;
      status.hidden = images.length < 2;
      status.classList.toggle("image-carousel-status-compact", images.length <= 9);
      dots.replaceChildren();
      const start = images.length <= 9 ? 0 : Math.max(0, Math.min(index - 3, images.length - 7));
      const end = images.length <= 9 ? images.length : start + 7;
      for (let position = start; position < end; position++) {
        const dot = button(`Bild ${position + 1} von ${images.length}`, "", () => {
          move(position);
          dots.querySelector('[aria-current="true"]')?.focus();
        }, "image-carousel-dot");
        dot.setAttribute("aria-current", String(position === index));
        dots.append(dot);
      }
    };
    carousel.addEventListener("keydown", event => {
      const positions = {ArrowLeft:index - 1, ArrowRight:index + 1, Home:0, End:images.length - 1};
      if (Object.hasOwn(positions, event.key) && images.length > 1) {
        event.preventDefault();
        const focusDot = dots.contains(document.activeElement);
        move(positions[event.key]);
        if (focusDot) dots.querySelector('[aria-current="true"]')?.focus();
      }
    });
    let touchStart = null;
    slide.addEventListener("touchstart", event => {
      touchStart = event.touches.length === 1
        ? { x:event.touches[0].clientX, y:event.touches[0].clientY } : null;
    }, {passive:true});
    slide.addEventListener("touchmove", event => {
      const point = event.touches[0];
      if (touchStart && point && images.length > 1 &&
          Math.abs(point.clientX - touchStart.x) > Math.abs(point.clientY - touchStart.y)) {
        event.preventDefault();
      }
    }, {passive:false});
    slide.addEventListener("touchend", event => {
      const end = event.changedTouches[0];
      if (touchStart && end) {
        const dx = end.clientX - touchStart.x;
        const dy = end.clientY - touchStart.y;
        if (images.length > 1 && Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy)) {
          event.preventDefault();
          move(index + (dx < 0 ? 1 : -1));
        }
      }
      touchStart = null;
    }, {passive:false});
    slide.addEventListener("touchcancel", () => { touchStart = null; }, {passive:true});
    render();
    return carousel;
  }

  function renderSelectedImage() {
    const image = state.objectImage || state.waterwayImage;
    if (image === state.displayedImage) {
      return;
    }
    state.displayedImage = image;
    elements.riverImageSection.hidden = !image;
    if (!image) {
      elements.riverImage.replaceChildren();
      return;
    }
    elements.riverImage.replaceChildren(renderImageCarousel(image.subject, image.images, () => {
      if (state.displayedImage === image) {
        if (state.objectImage === image) {
          state.objectImage = null;
        } else {
          state.waterwayImage = null;
        }
        renderSelectedImage();
      }
    }));
  }

  function clearSelectedImages() {
    state.objectImage = null;
    state.waterwayImage = null;
    state.waterwayImageRequest++;
    renderSelectedImage();
  }

  async function loadCommonsImages(groups) {
    const result = [];
    const seen = new Set();
    for (const candidates of groups) {
      for (let offset = 0; offset < candidates.length; offset += 50) {
        try {
          const images = await commonsClient.loadMany(candidates.slice(offset, offset + 50));
          for (const image of images) {
            const key = image.descriptionUrl;
            if (!seen.has(key)) {
              seen.add(key);
              result.push(image);
            }
          }
        } catch (error) {
          // Other batches may still contain available images.
        }
      }
    }
    return result;
  }

  async function loadWikidataImage(river, facts, requestId) {
    const imageRequest = ++state.waterwayImageRequest;
    const bbox = state.selectedGeometry?.bbox;
    const latitude = bbox?.length === 4 ? (bbox[1] + bbox[3]) / 2 : null;
    const osmImages = metadataApi.osmImageCandidates(
      [river, river.tags, ...osmRiverNameObjects(river).map(record => record.tags)]
    );
    const images = await loadCommonsImages(metadataApi.galleryCandidateGroups(facts, latitude, osmImages));
    if (imageRequest === state.waterwayImageRequest &&
        requestId === state.requestId && state.selectedRiver === river) {
      state.waterwayImage = images.length ? { subject: river.name, images } : null;
      renderSelectedImage();
    }
  }

  function wikidataWayFinding(wayIds, wikidataWayIds, qid) {
    if (!wayIds.length) return null;
    const expected = new Set(wayIds.map(String));
    if (wikidataWayIds.length === expected.size && wikidataWayIds.every(id => expected.has(id))) {
      return null;
    }
    return {
      code: "wikidata_osm_way_mismatch",
      severity: "warning",
      message: wikidataWayIds.length
        ? `OSM-Way (P10689) weicht ab. Gewässerdaten: ${wayIds.join(", ")}. Wikidata: ${wikidataWayIds.join(", ")}.`
        : `In Wikidata fehlt OSM-Way (P10689). Gewässerdaten: ${wayIds.join(", ")}.`,
      wikidata_id: qid
    };
  }

  function renderWikidataResult(river, data, requestId) {
    state.wikidataOperators = data.facts.operators;
    state.wikidataDibavodIds = data.facts.dibavodIds || [];
    state.wikidataIdvtIds = data.facts.idvtIds || [];
    state.wikidataAreaMissing = data.facts.watershedAreas?.length === 0;
    state.wikidataQaFindings = river.entity_kind === "waterbody" ? [] :
      data.missingWaterwayStatements.map(({property, label}) => ({
        code: "missing_wikidata_statement",
        severity: "warning",
        message: `In Wikidata fehlt die Aussage „${label}“ (${property}).`,
        wikidata_id: data.qid
      }));
    const entry = state.manifestByQid.get(state.selectedRiverId);
    const wayFinding = wikidataWayFinding(
      displayedOsmWayIds(entry, river), data.facts.osmWayIds, data.qid
    );
    if (wayFinding) {
      state.wikidataQaFindings.push(wayFinding);
    }
    if (river.entity_kind !== "waterbody") {
      const expectedSide = metadataApi.tributarySideCorrection(river.mouth_receiver, data.facts);
      if (expectedSide) {
        const [mouth] = data.facts.mouths;
        const tributaryName = river.name || data.qid;
        const receiverName = river.mouth_receiver.name || mouth.label || mouth.qid;
        const expected = tributarySideLabel(expectedSide).toLowerCase();
        const actual = tributarySideLabel(data.facts.tributarySides[0].side).toLowerCase();
        state.wikidataQaFindings.push({
          code: "wikidata_tributary_side_mismatch",
          severity: "error",
          message: `${tributaryName} → ${receiverName}: Orografische Zuflussseite (P3871) weicht ab. ` +
            `In Fließrichtung des Mündungsgewässers ${receiverName} berechnet das OSM-Modell „${expected}“. ` +
            `Wikidata gibt „${actual}“ an. Prüfe die Mündungsseite. Bestätigt sich die OSM-Seite, ` +
            `ändere P3871 in Wikidata auf „${expected}“.`,
          wikidata_id: data.qid,
          tributary_name: tributaryName,
          receiver_name: receiverName,
          receiver_wikidata_id: mouth.qid
        });
      }
    }
    if (state.debugMode) {
      renderDebugFindings(river);
    }
    elements.wikidataMetadata.replaceChildren();
    const note = document.createElement("p");
    note.className = "metadata-note";
    note.textContent = "Wikidata-Daten wurden beim Öffnen dieser Ansicht live geladen.";
    const osmEntries = osmNameTags(osmRiverNameObjects(river));
    elements.debugNameComparison.replaceChildren(
      renderNameComparison(osmEntries, data.names)
    );
    renderWikidataIdentifiers(river, data.facts);
    renderDibavodIdentifier(river, state.wikidataDibavodIds);
    loadWikidataImage(river, data.facts, requestId);
    renderWikidataMeasurements(data.facts, river);
    if (river.entity_kind !== "waterbody") {
      renderRiverElevations(river, data.facts);
      void renderDrainageChain(river, data, requestId);
    }
    elements.wikidataMetadata.append(
      note,
      renderMetadataLinks(data),
      renderFactComparison(river, data.facts)
    );
  }

  function renderWikidataError(river, requestId) {
    elements.wikidataMetadata.replaceChildren();
    elements.debugNameComparison.textContent = "Namensabgleich derzeit nicht verfügbar.";
    const message = document.createElement("p");
    message.className = "metadata-note metadata-error";
    message.textContent = "Wikidata-Daten sind derzeit nicht verfügbar.";
    const retry = document.createElement("button");
    retry.className = "metadata-retry";
    retry.type = "button";
    retry.textContent = "Erneut versuchen";
    retry.addEventListener("click", () => loadWikidataMetadata(river, requestId));
    elements.wikidataMetadata.append(message, retry);
  }

  async function loadWikidataMetadata(river, requestId) {
    loadWikidataImage(river, {}, requestId);
    if (!river.wikidata_id) {
      elements.wikidataMetadata.replaceChildren();
      elements.debugNameComparison.textContent = "Keine Wikidata-ID vorhanden.";
      return;
    }
    elements.debugNameComparison.textContent = "Namensabgleich wird geladen …";
    const loading = document.createElement("p");
    loading.className = "metadata-note metadata-loading";
    loading.textContent = "Wikidata-Daten werden geladen …";
    elements.wikidataMetadata.replaceChildren(loading);
    try {
      const data = await wikidataClient.load(river.wikidata_id);
      if (requestId === state.requestId && state.selectedRiver === river) {
        renderWikidataResult(river, data, requestId);
      }
    } catch (error) {
      if (requestId === state.requestId && state.selectedRiver === river) {
        renderWikidataError(river, requestId);
      }
    }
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
    svg.querySelectorAll(diagramObjectSelector).forEach((objectElement) => {
      if (!objectElement.closest("[tabindex]") && !objectElement.querySelector("[tabindex]")) {
        objectElement.setAttribute("tabindex", "0");
        const label = objectElement.querySelector("text")?.textContent?.trim();
        if (label) {
          objectElement.setAttribute("aria-label", label);
        }
      }
    });
    // Resolve against the live catalogue, including cached SVGs created before
    // standing-water detail views existed. Never link an unavailable identity.
    svg.querySelectorAll(diagramObjectSelector).forEach(objectElement => {
      const entry = riverIds.waterbodyForObject(state.manifest.rivers, objectElement.dataset);
      if (!entry) return;
      const target = objectElement.closest(".waterway-link") || objectElement;
      target.setAttribute("data-river-id", entry.river_id || entry.wikidata_id);
      target.removeAttribute("data-wikidata-id");
      target.setAttribute("role", "link");
      target.setAttribute("tabindex", "0");
      target.classList.add("waterway-link", "waterway-link-hosted");
    });
    return document.importNode(svg, true);
  }

  function objectCandidates(river) {
    return [
      ...river.events,
      ...river.branches,
      ...river.passages,
      ...river.source_branches,
      river.mouth_receiver,
      river.source_waterbody,
      river.source_donor
    ].filter(Boolean);
  }

  function findObject(river, target) {
    const identifiers = {
      node: target.dataset.osmNodeId,
      way: target.dataset.osmWayId,
      relation: target.dataset.osmRelationId
    };
    return objectCandidates(river).find((candidate) => {
      const genericMatch = candidate.object_type && candidate.osm_id !== undefined &&
        identifiers[candidate.object_type] &&
        String(candidate.osm_id) === identifiers[candidate.object_type];
      const nodeMatch = identifiers.node &&
        [candidate.node_id]
          .filter((value) => value !== undefined && value !== null)
          .some((value) => String(value) === identifiers.node);
      const wayMatch = identifiers.way &&
        [
          candidate.way_id,
          ...(candidate.way_ids || []),
          ...(candidate.object_type === "way" ? [candidate.osm_id] : [])
        ]
          .filter((value) => value !== undefined && value !== null)
          .some((value) => String(value) === identifiers.way);
      const relationMatch = identifiers.relation &&
        String(candidate.relation_id) === identifiers.relation;
      return genericMatch || nodeMatch || wayMatch || relationMatch;
    });
  }

  function findingJosmUrl(finding, identities) {
    return osmEditor.josmRemoteUrl(identities, {
      relationMembers: finding.code === "incomplete_waterway_relation"
    });
  }

  function renderDebugFindings(river) {
    const findings = riverQaFindings(river);
    elements.debugFindings.replaceChildren();
    for (const { name, entries } of osmSwissWaterbodyIdentifiers(river)) {
      const heading = document.createElement("h4");
      heading.textContent = name;
      elements.debugFindings.append(heading, osmComparisonCell(entries));
    }
    if (state.wikidataIdvtIds.length) {
      const heading = document.createElement("h4");
      heading.textContent = "IDVT (Tschechien)";
      const link = wikidataLink(river.wikidata_id, `P12163: ${state.wikidataIdvtIds.join(", ")}`);
      link.href += "#P12163";
      const status = document.createElement("p");
      status.textContent = "OSM-Zuordnung fehlt · kein Abgleich";
      elements.debugFindings.append(heading, link, status);
    }
    const dibavod = dibavodComparison(river, state.wikidataDibavodIds);
    if (dibavod.values.length) {
      const heading = document.createElement("h4");
      heading.textContent = "DIBAVOD-ID (Tschechien)";
      const status = document.createElement("p");
      const hasOsm = dibavod.entries.length > 0;
      const hasWikidata = dibavod.values.some(entry => entry.wikidata);
      status.textContent = state.wikidataDibavodIds === null
        ? "Wikidata-Abgleich fehlt"
        : !hasOsm ? "Nur in Wikidata" : !hasWikidata ? "Nur in OSM"
          : dibavod.values.every(entry => entry.osm && entry.wikidata)
            ? "OSM und Wikidata stimmen überein" : "OSM und Wikidata weichen ab";
      elements.debugFindings.append(heading, status);
      if (hasOsm) elements.debugFindings.append(osmComparisonCell(dibavod.entries));
      if (hasWikidata) {
        const link = wikidataLink(river.wikidata_id, `P7227: ${state.wikidataDibavodIds.join(", ")}`);
        link.href += "#P7227";
        elements.debugFindings.append(link);
      }
    }
    if (!findings.length) {
      const empty = document.createElement("p");
      empty.className = "debug-empty";
      empty.textContent = "Für dieses Gewässer liegen keine Prüfhinweise vor.";
      elements.debugFindings.append(empty);
      renderQaLayer(findings);
      return;
    }
    const summary = document.createElement("p");
    summary.className = "debug-summary";
    const errors = findings.filter(finding => finding.severity === "error").length;
    const notices = findings.length - errors;
    summary.textContent = [
      errors ? `${errors} Fehler` : null,
      notices ? `${notices} Hinweis${notices === 1 ? "" : "e"}` : null
    ].filter(Boolean).join(" · ");
    const list = document.createElement("ul");
    list.className = "debug-finding-list";
    findings.forEach((finding) => {
      const item = document.createElement("li");
      item.className = `debug-finding debug-finding-${
        finding.severity === "error" ? "error" : "warning"
      }`;
      const header = document.createElement("div");
      header.className = "debug-finding-header";
      const severity = document.createElement("span");
      severity.className = "debug-severity";
      severity.textContent = finding.severity === "error" ? "Fehler" : "Hinweis";
      const code = document.createElement("code");
      code.textContent = finding.code;
      header.append(severity, code);
      const message = document.createElement("p");
      message.textContent = finding.message;
      item.append(header, message);
      if (finding.code === "wikidata_tributary_side_mismatch") {
        const receiverLink = wikidataLink(finding.receiver_wikidata_id, `Wikidata: ${finding.receiver_name} (Nebenflüsse)`);
        receiverLink.href += "#P974";
        item.append(
          wikidataLink(finding.wikidata_id, `Wikidata: ${finding.tributary_name} (Zufluss)`),
          " · ", receiverLink
        );
      } else if (["missing_wikidata_statement", "wikidata_osm_way_mismatch",
        "missing_wikidata_watershed_area"].includes(finding.code)) {
        item.append(wikidataLink(finding.wikidata_id, `Wikidata ${finding.wikidata_id}`));
      }

      const identities = findingIdentities(finding);
      if (identities.length) {
        const objects = document.createElement("p");
        objects.className = "debug-osm-objects";
        identities.forEach((identity, index) => {
          if (index) {
            objects.append(", ");
          }
          objects.append(osmObjectReference(identity));
        });
        const josmButton = document.createElement("button");
        josmButton.type = "button";
        josmButton.className = "osm-edit-link josm-open";
        josmButton.textContent = "In JOSM öffnen";
        const status = document.createElement("span");
        status.setAttribute("role", "status");
        josmButton.addEventListener("click", async () => {
          josmButton.disabled = true;
          status.textContent = " Verbindung zu JOSM …";
          try {
            const response = await fetch(findingJosmUrl(finding, identities), {
              cache: "no-store",
              credentials: "omit",
              redirect: "error"
            });
            if (!response.ok) {
              status.textContent = " JOSM hat den Aufruf abgelehnt.";
            } else {
              status.textContent = " An JOSM gesendet.";
            }
          } catch {
            status.textContent = " JOSM nicht erreichbar. Fernsteuerung und Browserfreigabe prüfen.";
          } finally {
            josmButton.disabled = false;
          }
        });
        objects.append(" · ", josmButton, status);
        item.append(objects);
      }
      list.append(item);
    });
    elements.debugFindings.prepend(summary, list);
    renderQaLayer(findings);
  }

  function setDebugMode(enabled) {
    state.debugMode = Boolean(enabled);
    elements.debugButton.setAttribute("aria-pressed", String(state.debugMode));
    elements.debugButton.textContent = state.debugMode ? "Debug an" : "Debug";
    elements.debugSection.hidden = !state.debugMode || state.mode !== "river";
    document.body.classList.toggle("debug-mode", state.debugMode);
    if (state.selectedRiver && state.mode === "river") {
      if (state.selectedObject) {
        showObjectMetadata(state.selectedObject, state.selectedRiver, false);
      }
      if (state.debugMode) {
        renderDebugFindings(state.selectedRiver);
      } else {
        clearQaLayer();
      }
    } else {
      clearQaLayer();
    }
  }

  function showObjectMetadata(record, river, scroll = true) {
    if (state.selectedObject !== record) {
      state.objectImage = null;
      renderSelectedImage();
    }
    state.selectedObject = record;
    updateOsmMapLink();
    elements.objectMetadata.replaceChildren();
    const summary = document.createElement("p");
    summary.textContent = record.label || record.name || record.kind || "OSM-Objekt";
    const metadata = document.createElement("dl");
    metadata.className = "metadata-list";
    const osmRecords = osmRecordsForObject(river, record);
    const names = [...new Set(osmNameTags(osmRecords).map((entry) => entry.value))]
      .join("; ");
    if (names) {
      addMetadataRow(metadata, "Namen in OSM", names);
    }
    if (osmRecords.length) {
      const objects = document.createDocumentFragment();
      osmRecords.forEach((osmRecord, index) => {
        if (index) {
          objects.append(", ");
        }
        objects.append(osmObjectReference(osmRecord, state.debugMode));
      });
      addMetadataRow(metadata, "OSM-Objekte", objects);
    }
    const details = document.createElement("details");
    details.className = "raw-data";
    const heading = document.createElement("summary");
    heading.textContent = "Alle Attribute anzeigen";
    const pre = document.createElement("pre");
    pre.textContent = JSON.stringify(record, null, 2);
    details.append(heading, pre);
    elements.objectMetadata.append(summary, metadata, details);
    const candidates = metadataApi.osmImageCandidates([
      record, record.tags, ...osmRecords.map((osmRecord) => osmRecord.tags)
    ]);
    if (candidates.length && !state.objectImage) {
      const requestId = state.requestId;
      loadCommonsImages([candidates]).then((images) => {
        if (images.length && requestId === state.requestId && state.selectedRiver === river &&
            state.selectedObject === record && !state.objectImage) {
          state.objectImage = { subject: summary.textContent, images };
          renderSelectedImage();
        }
      });
    }
    elements.objectSection.hidden = false;
    if (scroll) {
      if (candidates.length && !elements.riverImageSection.hidden) {
        elements.riverImageSection.open = true;
        elements.riverImageSection.scrollIntoView({ block: "start" });
      } else {
        elements.objectSection.scrollIntoView({ block: "nearest" });
      }
    }
  }

  function diagramActivation(event) {
    const link = event.target.closest("[data-wikidata-id][role='link'], [data-river-id][role='link']");
    if (link) {
      event.preventDefault();
      selectRiver(link.dataset.riverId || link.dataset.wikidataId, true);
      return;
    }
    const objectElement = diagramObjectFromTarget(event.target);
    if (!objectElement || !state.selectedRiver) {
      return;
    }
    const record = findObject(state.selectedRiver, objectElement);
    if (record) {
      showObjectMetadata(record, state.selectedRiver);
    }
  }

  function setRiverHash(qid) {
    const url = new URL(window.location.href);
    url.hash = qid.startsWith("R") || qid.startsWith("W")
      ? riverIds.osmHash(qid.slice(1), window.location.hash,
          qid.startsWith("R") ? "relation" : "way")
      : riverIds.wikidataHash(qid, window.location.hash);
    history.pushState({ qid }, "", url);
    navigatedHash = window.location.hash;
  }

  function clearRiverHash() {
    const url = new URL(window.location.href);
    url.hash = riverIds.hashWithoutRiver(window.location.hash);
    history.pushState({}, "", url);
    navigatedHash = window.location.hash;
  }

  function hashSelection() {
    return riverIds.resolveHash(window.location.hash, state.manifest.rivers);
  }

  function findIdentityRecord(value, identity) {
    if (!value || typeof value !== "object") return null;
    const own = window.FLUSSDIAGRAMME_OSM_MAP_LINK.objectIdentity(value);
    if (own?.type === identity.type && own.id === identity.id) return value;
    for (const child of Object.values(value)) {
      const found = findIdentityRecord(child, identity);
      if (found) return found;
    }
    return null;
  }

  async function selectFromHash() {
    if (!state.manifest) return;
    state.expertMode = riverIds.optionEnabled(
      window.location.search,
      window.location.hash,
      "expert"
    );
    document.body.classList.toggle("expert-mode", state.expertMode);
    const requestedHash = window.location.hash;
    const selection = hashSelection();
    const identity = riverIds.objectReference(requestedHash);
    let qid = selection.status === "found" ? selection.qid : null;
    if (identity && !qid) {
      try {
        const shard = String(identity.id % 256).padStart(3, "0");
        const lookup = await fetchJson(`object-index/${shard}.json`);
        if (window.location.hash !== requestedHash) return;
        qid = (lookup[identity.key] || []).find((id) => state.manifestByQid.has(id));
      } catch (error) {
        toolMessage("Objektlink nicht auflösbar. Bitte Web-Dateien und Objektindex aktualisieren.");
      }
    }
    if (qid) {
      await selectRiver(qid, false, identity);
      if (window.location.hash !== requestedHash || !state.selectedRiver) return;
      if (identity) {
        const dataset = { [`osm${identity.type[0].toUpperCase()}${identity.type.slice(1)}Id`]: String(identity.id) };
        const record = findObject(state.selectedRiver, { dataset }) || findIdentityRecord(state.selectedRiver, identity);
        if (record) showObjectMetadata(record, state.selectedRiver, false);

      }
      return;
    }
    showOverview(false);
    const view = riverIds.mapView(requestedHash);
    if (view) {
      // Shared views may lie outside this build's catalogue bounds.
      map.setMaxBounds(null);
      map.setView([view.lat, view.lon], view.zoom);
    }
    if (selection.status === "ambiguous") {
      state.referenceError =
        `Kennung ${selection.reference.value} gehört zu mehreren Gewässern: ${selection.qids.join(", ")}.`;
    } else if (selection.status === "missing") {
      state.referenceError =
        `Kennung ${selection.reference.value} ist im Gewässerkatalog nicht vorhanden.`;
    }
    if (state.referenceError) {
      setStatus(state.referenceError);
      renderOverview();
    }
  }

  function setRiverLegendOpen(open) {
    elements.riverLegend.hidden = !open;
    elements.legendButton.setAttribute("aria-expanded", String(open));
  }

  const hiddenLayers = new Set();

  function renderRiverLegend(svg) {
    const legend = elements.riverLegend;
    setRiverLegendOpen(false);
    legend.replaceChildren();
    elements.legendButton.hidden = true;
    if (!svg) return;

    function addGroup(title, entries) {
      if (!entries.length) return;
      const group = document.createElement("div");
      const heading = document.createElement("h3");
      heading.textContent = title;
      const list = document.createElement("ul");
      for (const [label, graphic] of entries) {
        const item = document.createElement("li");
        const text = document.createElement("span");
        text.textContent = label;
        if (graphic.type === "checkbox") {
          const control = document.createElement("label");
          control.append(graphic, text);
          item.append(control);
        } else {
          item.append(graphic, text);
        }
        list.append(item);
      }
      group.append(heading, list);
      legend.append(group);
    }

    if (globalThis.FLUSSDIAGRAMME_RENDERER) {
      const layers = [
        [".branch-layer", "Nebenläufe"],
        [".passage-layer", "Gewässerpassagen"],
        [".event-layer", "Ereignisse"],
        [".waterbody-diagram .waterway-link", "Anschlüsse"],
        [".flow-indicator", "Fließrichtungen"],
        ["text", "Beschriftungen"]
      ];
      const controls = [];
      for (const [selector, label] of layers) {
        const nodes = svg.querySelectorAll(selector);
        if (!nodes.length || (selector.endsWith("-layer") && !nodes[0].childElementCount)) continue;
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.checked = !hiddenLayers.has(selector);
        checkbox.setAttribute("aria-label", label);
        const apply = () => {
          if (checkbox.checked) hiddenLayers.delete(selector);
          else hiddenLayers.add(selector);
          for (const node of nodes) node.classList.toggle("diagram-filtered", !checkbox.checked);
        };
        checkbox.addEventListener("change", apply);
        apply();
        controls.push([label, checkbox]);
      }
      addGroup("Anzeige", controls);
    }

    const lines = [
      ["#main-stem-layer .main-stem", "Hauptlauf · Fließrichtung", "main"],
      [".branch-tributary, .source-branch, .transfer-destination > .branch", "Zufluss", "inflow"],
      [".branch-distributary, .transfer-source > .branch", "Abfluss", "outflow"],
    ].filter(([selector]) => svg.querySelector(selector)).map(([, label, kind]) => {
      const swatch = document.createElement("span");
      swatch.className = `legend-line legend-line-${kind}`;
      swatch.setAttribute("aria-hidden", "true");
      return [label, swatch];
    });
    addGroup("Linien", lines);

    const symbols = new Map();
    const namespace = "http://www.w3.org/2000/svg";
    for (const glyph of svg.querySelectorAll("g.event-symbol, g.fish-pass-symbol")) {
      if (glyph.closest("#legend, .debug")) continue;
      const title = glyph.querySelector(":scope > title");
      const previous = glyph.previousElementSibling;
      const label = (title || (previous?.localName === "title" ? previous : null))?.textContent.trim();
      const href = glyph.querySelector(":scope > use")?.getAttribute("href");
      if (!label || symbols.has(label) || !/^#rfp-symbol-[a-f0-9]{16}$/.test(href || "")) continue;
      if (!svg.querySelector(`defs > symbol${href}`)) continue;
      const sample = document.createElementNS(namespace, "svg");
      sample.setAttribute("viewBox", "-14 -14 28 28");
      sample.setAttribute("aria-hidden", "true");
      const group = document.createElementNS(namespace, "g");
      const kind = Array.from(glyph.classList).find(name => /^event-[a-z_]+$/.test(name) && name !== "event-symbol");
      group.setAttribute("class", kind ? `event-symbol ${kind}` : "event-symbol");
      const use = document.createElementNS(namespace, "use");
      for (const [name, value] of Object.entries({ href, x: "-14", y: "-14", width: "28", height: "28" })) {
        use.setAttribute(name, value);
      }
      group.append(use);
      sample.append(group);
      symbols.set(label, sample);
    }
    addGroup("Symbole", [...symbols].sort(([a], [b]) => a.localeCompare(b, "de")));
    elements.legendButton.hidden = !legend.childElementCount;
  }

  function diagramJumpTargets(river) {
    const targets = { data: elements.riverDataHeading };
    if (state.catchmentView) targets.catchment = elements.catchmentSection;
    if (river.entity_kind !== "waterbody") {
      const diagram = elements.diagram;
      targets.source = diagram.querySelector("#event-layer .event-source")
        || diagram.querySelector(".source-waterbody, .source-donor, #source-waterbody-shape");
      targets.mouth = diagram.querySelector("#event-layer .event-mouth")
        || diagram.querySelector(".mouth-receiver");
    }
    return targets;
  }

  function showRiverJumps(river) {
    const targets = diagramJumpTargets(river);
    for (const button of elements.riverJumps.querySelectorAll("button")) {
      button.hidden = !targets[button.dataset.jump];
      button.removeAttribute("aria-current");
    }
    elements.riverJumps.hidden = false;
  }

  function jumpWithinRiver(event) {
    const button = event.target.closest("button[data-jump]");
    if (!button || button.hidden || elements.riverJumps.hidden || !state.selectedRiver) return;
    const target = diagramJumpTargets(state.selectedRiver)[button.dataset.jump];
    if (!target) return;
    if (button.dataset.jump === "data" || button.dataset.jump === "catchment") {
      const section = target.closest("details");
      if (section) section.open = true;
    }
    if (!elements.legendButton.hidden && !elements.riverLegend.hidden) setRiverLegendOpen(false);

    const header = elements.riverJumps.closest(".river-header");
    const panel = header.closest(".side-panel");
    const panelScrolls = getComputedStyle(panel).overflowY === "auto";
    const panelTop = panelScrolls ? panel.getBoundingClientRect().top + panel.clientTop : 0;
    const offset = target.getBoundingClientRect().top - panelTop - header.offsetHeight - 12;
    (panelScrolls ? panel : window).scrollBy({ top: offset });
    elements.riverJumps.querySelector("[aria-current]")?.removeAttribute("aria-current");
    button.setAttribute("aria-current", "location");
  }

  async function selectRiver(qid, updateHistory, identity = null, fromOverviewList = false) {
    const entry = state.manifestByQid.get(qid);
    if (!entry) {
      setStatus(`Für ${qid} ist noch kein Diagramm verfügbar.`);
      return;
    }

    cancelDiagram?.();
    const requestId = ++state.requestId;
    if (fromOverviewList || state.mode === "overview") {
      state.overviewOrigin = fromOverviewList ? qid : null;
    }
    cancelTileLoads();
    state.referenceError = null;
    state.mode = "river";
    resetDiagramInteraction();
    clearCatchments();
    clearQaLayer();
    state.selectedRiverId = qid;
    state.selectedRiver = null;
    state.wikidataQaFindings = [];
    state.wikidataDibavodIds = null;
    state.wikidataIdvtIds = [];
    state.wikidataAreaMissing = false;
    state.wikidataOperators = [];
    state.selectedGeometry = null;
    state.selectedObject = null;
    clearSelectedImages();
    updateOsmMapLink();
    elements.errorView.hidden = true;
    elements.overviewView.hidden = true;
    elements.riverView.hidden = false;
    elements.overviewLoading.hidden = true;
    elements.riverLoading.hidden = false;
    elements.riverJumps.hidden = true;
    renderRiverLegend(null);
    elements.objectSection.hidden = true;
    elements.debugSection.hidden = true;
    elements.debugNameComparison.textContent = "Namensabgleich wird geladen …";
    elements.wikidataMetadata.replaceChildren();
    elements.riverName.textContent = entry.name;
    elements.diagram.replaceChildren();
    setStatus(`${entry.name} wird geladen …`);
    if (updateHistory) {
      setRiverHash(qid);
    }

    try {
      const [geometry, river, svgText, diagramError] = await loadDetail(entry, requestId);
      if (requestId !== state.requestId) {
        return;
      }

      state.selectedRiver = river;
      updateOsmMapLink();
      state.selectedGeometry = geometry;
      indexDiagramFeatures(geometry);
      if (state.overviewLayer) {
        state.overviewLayer.remove();
        state.overviewLayer = null;
      }
      if (state.selectedLayer) {
        state.selectedLayer.remove();
      }
      state.selectedLayer = L.geoJSON(geometry, {
        filter(feature) {
          return ["main_stem", "waterbody"].includes(feature.properties?.feature_type);
        },
        style: { color: "#064e71", weight: 8, opacity: 0.95 }
      }).addTo(map);
      if (state.selectedLayer.getBounds().isValid()) {
        const features = identity && state.diagramFeatureIndex.get(identity.key);
        const objectBounds = features?.length && L.geoJSON({ type: "FeatureCollection", features }).getBounds();
        const bounds = objectBounds?.isValid() ? objectBounds : state.selectedLayer.getBounds();
        refreshMapLayout(() => {
          if (requestId === state.requestId && state.mode === "river") {
            map.fitBounds(bounds, { padding: [34, 34], animate: false, maxZoom: identity ? 18 : 22 });
          }
        });
      }

      updateOsmMapLink();
      elements.diagram.hidden = !svgText && !diagramError;
      const svg = svgText ? sanitiseSvg(svgText) : null;
      elements.diagram.replaceChildren(...(svg ? [svg] : []));
      if (diagramError) elements.diagram.textContent = `Diagramm konnte nicht erzeugt werden: ${diagramError.message}`;
      renderRiverLegend(svg);
      elements.riverLoading.hidden = true;
      renderRiverMetadata(entry, river);
      showRiverJumps(river);
      if (state.debugMode) {
        elements.debugSection.hidden = false;
        renderDebugFindings(river);
      }
      loadWikidataMetadata(river, requestId);
      if (river.entity_kind !== "waterbody") loadCatchments(qid, requestId);
      setStatus(river.entity_kind === "waterbody"
        ? [entry.name, formatWaterArea(river.area_m2)].filter(Boolean).join(" · ")
        : `${entry.name} · ${metadataApi.formatCalculatedKilometres(river.main_length_km)}`);
    } catch (error) {
      if (requestId === state.requestId) {
        showError(error);
      }
    }
  }

  function showOverview(updateHistory) {
    cancelDiagram?.();
    const requestId = ++state.requestId;
    const origin = state.overviewOrigin;
    state.overviewOrigin = null;
    state.referenceError = null;
    state.mode = "overview";
    resetDiagramInteraction();
    clearCatchments();
    clearQaLayer();
    state.selectedRiver = null;
    state.wikidataQaFindings = [];
    state.wikidataDibavodIds = null;
    state.wikidataIdvtIds = [];
    state.wikidataAreaMissing = false;
    state.wikidataOperators = [];
    state.selectedGeometry = null;
    state.selectedObject = null;
    clearSelectedImages();
    updateOsmMapLink();
    elements.riverView.hidden = true;
    elements.riverLoading.hidden = true;
    elements.overviewLoading.hidden = true;
    elements.errorView.hidden = true;
    elements.overviewView.hidden = false;
    if (state.selectedLayer) {
      state.selectedLayer.remove();
      state.selectedLayer = null;
    }
    if (updateHistory) {
      clearRiverHash();
    }
    refreshMapLayout(() => {
      if (state.requestId !== requestId) return;
      renderOverview();
      if (!origin) return;
      const button = Array.from(elements.riverList.querySelectorAll("button[data-overview-river]"))
        .find(item => item.dataset.overviewRiver === origin);
      (button || elements.riverSearch).focus();
    });
    setStatus("Übersicht");
  }

  function showError(error) {
    state.mode = "error";
    resetDiagramInteraction();
    clearCatchments();
    clearQaLayer();
    state.selectedGeometry = null;
    state.selectedObject = null;
    clearSelectedImages();
    updateOsmMapLink();
    elements.overviewView.hidden = true;
    elements.riverView.hidden = true;
    elements.riverLoading.hidden = true;
    elements.overviewLoading.hidden = true;
    elements.errorView.hidden = false;
    elements.errorMessage.textContent = error.message;
    refreshMapLayout();
    setStatus("Fehler beim Laden der Daten");
  }

  async function initialise() {
    try {
      const index = await fetchJson(config.webIndexUrl);
      if (index.schema_version !== 1 || !Array.isArray(index.rivers) ||
          !Array.isArray(index.tiles) || !(index.tile_size > 0)) {
        throw new Error("Unbekanntes Web-Index-Format");
      }
      const rivers = riverIds.entriesFromWebIndex(index, Boolean(globalThis.FLUSSDIAGRAMME_RENDERER), globalThis.FLUSSDIAGRAMME_RENDERER?.compressed);
      state.manifest = { rivers };
      state.searchIndex = riverIds.buildSearchIndex(rivers);
      elements.riverSearch.disabled = false;
      state.catalogue = index;
      state.tileIndex = new Map(index.tiles.map(([x, y, filename]) => [`${x}_${y}`, filename]));
      state.manifestByQid = new Map(
        rivers.map((entry) => [entry.river_id || entry.wikidata_id, entry])
      );
      renderExampleRivers();
      elements.overviewLoading.hidden = true;

      const selection = hashSelection();
      const bounds = catalogueBounds(index.bbox);
      if (bounds) {
        map.setMaxBounds(bounds);
      }
      if (selection.status !== "found" && bounds && !riverIds.mapView(window.location.hash)) {
        map.fitBounds(bounds, { padding: [30, 30], maxZoom: config.initialZoom });
      }

      await selectFromHash();
    } catch (error) {
      showError(error);
    }
  }

  let searchTimer;
  elements.riverSearch.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(renderOverview, 150);
  });
  elements.riverSearch.addEventListener("search", renderOverview);

  map.on("moveend zoomend", () => {
    updateOsmMapLink();
    renderOverview();
  });
  locateButton.addEventListener("click", () => {
    if (!navigator.geolocation) { toolMessage("Standortermittlung wird nicht unterstützt."); return; }
    locateButton.disabled = true;
    toolMessage("Standort wird ermittelt …");
    navigator.geolocation.getCurrentPosition((position) => {
      locateButton.disabled = false;
      const { latitude, longitude } = position.coords;
      map.setMaxBounds(null);
      map.setView([latitude, longitude], 16);
      toolMessage("Standort angezeigt. Gewässer sind nur im geladenen Buildgebiet verfügbar.");
    }, (error) => {
      locateButton.disabled = false;
      toolMessage(error.code === 1 ? "Standortfreigabe verweigert." : "Standort konnte nicht ermittelt werden.");
    }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 });
  });
  function sharedViewUrl() {
    const url = new URL(window.location.href);
    const identity = selectedIdentity();
    const centre = map.getCenter();
    const entry = state.mode === "river" && state.selectedRiver;
    url.hash = identity ? `osm=${identity.type}/${identity.id}`
      : entry ? (entry.wikidata_id ? `wikidata=${entry.wikidata_id}`
        : `osm=${state.selectedRiverId?.startsWith("R") ? "relation" : "way"}/${state.selectedRiverId?.slice(1)}`)
      : riverIds.mapHash(map.getZoom(), centre.lat, centre.lng);
    return url.href;
  }
  mastodonShare.addEventListener("click", updateOsmMapLink);
  shareButton.addEventListener("click", async () => {
    const url = new URL(sharedViewUrl());
    shareInput.hidden = true;
    try {
      if (navigator.share) { await navigator.share({ url: url.href }); toolMessage("Link geteilt."); }
      else if (navigator.clipboard?.writeText) { await navigator.clipboard.writeText(url.href); toolMessage("Link kopiert."); }
      else throw new Error("copy unavailable");
    } catch (error) {
      if (error.name === "AbortError") return;
      shareInput.value = url.href;
      shareInput.hidden = false;
      shareInput.focus();
      shareInput.select();
      toolMessage("Link zum Kopieren auswählen.");
    }
  });
  elements.osmMapLink.addEventListener("click", updateOsmMapLink);
  updateOsmMapLink();
  elements.overviewButton.addEventListener("click", () => showOverview(true));
  elements.debugButton.addEventListener("click", () =>
    setDebugMode(!state.debugMode)
  );
  elements.riverJumps.addEventListener("click", jumpWithinRiver);
  elements.legendButton.addEventListener("click", () => setRiverLegendOpen(elements.riverLegend.hidden));
  elements.riverLegend.closest(".river-header").addEventListener("keydown", event => {
    if (event.key === "Escape" && !elements.riverLegend.hidden) {
      setRiverLegendOpen(false);
      elements.legendButton.focus();
    }
  });
  elements.diagram.addEventListener("click", diagramActivation);
  elements.diagram.addEventListener("pointerover", (event) => {
    const objectElement = diagramObjectFromTarget(event.target);
    if (objectElement !== state.hoveredDiagramObject) {
      state.hoveredDiagramObject = objectElement;
      updateDiagramHighlight();
    }
  });
  elements.diagram.addEventListener("pointerout", (event) => {
    const objectElement = diagramObjectFromTarget(event.relatedTarget);
    if (objectElement !== state.hoveredDiagramObject) {
      state.hoveredDiagramObject = objectElement;
      updateDiagramHighlight();
    }
  });
  elements.diagram.addEventListener("focusin", (event) => {
    const objectElement = diagramObjectFromTarget(event.target);
    if (objectElement !== state.focusedDiagramObject) {
      state.focusedDiagramObject = objectElement;
      updateDiagramHighlight();
    }
  });
  elements.diagram.addEventListener("focusout", (event) => {
    const objectElement = diagramObjectFromTarget(event.relatedTarget);
    if (objectElement !== state.focusedDiagramObject) {
      state.focusedDiagramObject = objectElement;
      updateDiagramHighlight();
    }
  });
  elements.diagram.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      diagramActivation(event);
    }
  });
  let navigatedHash = window.location.hash;
  function navigateHash() {
    if (navigatedHash === window.location.hash) return;
    navigatedHash = window.location.hash;
    selectFromHash();
  }
  window.addEventListener("hashchange", navigateHash);
  window.addEventListener("popstate", navigateHash);

  initialise();
}());
