(function (root) {
  "use strict";

  function parseHash(hash) {
    const params = new URLSearchParams(String(hash).replace(/^#/, ""));
    for (const key of ["wikidata", "osm", "lawa", "river"]) {
      if (params.has(key)) {
        const value = params.get(key);
        if (key === "river" && /^[RW][1-9]\d*$/.test(value)) {
          return { kind: "osm", value: `${value.startsWith("R") ? "relation" : "way"}/${value.slice(1)}` };
        }
        return { kind: key === "river" ? "wikidata" : key, value };
      }
    }
    return null;
  }

  function resolveHash(hash, entries) {
    const reference = parseHash(hash);
    if (!reference) return { status: "overview" };

    let matches = [];
    if (reference.kind === "wikidata") {
      matches = entries.filter((entry) => entry.wikidata_id === reference.value);
    } else if (reference.kind === "osm") {
      const match = /^(relation|way)\/([1-9]\d*)$/.exec(reference.value);
      if (match && Number.isSafeInteger(Number(match[2]))) {
        const key = match[1] === "relation" ? "osm_relation_ids" : "osm_way_ids";
        matches = entries.filter((entry) => (entry[key] || []).some((id) =>
          String(id) === match[2]
        ));
      }
    } else if (reference.kind === "lawa") {
      matches = entries.filter((entry) => (entry.lawa_ids || []).includes(reference.value));
    }

    if (matches.length === 1) {
      return { status: "found", qid: matches[0].river_id || matches[0].wikidata_id };
    }
    return {
      status: matches.length > 1 ? "ambiguous" : "missing",
      reference,
      qids: matches.map((entry) => entry.river_id || entry.wikidata_id)
    };
  }

  function waterbodyForObject(entries, dataset) {
    const matches = entries.filter(entry => entry.entity_kind === "waterbody" &&
      [["osm_relation_ids", dataset.osmRelationId], ["osm_way_ids", dataset.osmWayId]]
        .some(([key, id]) => id && (entry[key] || []).some(value => String(value) === String(id))));
    return matches.length === 1 ? matches[0] : null;
  }

  function entriesFromWebIndex(index, bundled = false, compressed = false) {
    return index.rivers.map(([qid, name, relations, ways, lawa, directory, kind, connectedRiverIds, diagramAvailable, receiver, mouthWayId, searchNames]) => ({
      wikidata_id: qid.startsWith("Q") ? qid : null,
      ...(qid.startsWith("Q") ? {} : { river_id: qid }),
      ...(kind ? { entity_kind: kind, connected_river_ids: connectedRiverIds || [],
        diagram_available: diagramAvailable === true, detail_available: true } : {}),
      name, osm_relation_ids: relations, osm_way_ids: ways, lawa_ids: lawa,
      ...(receiver ? { mouth_receiver_name: receiver } : {}),
      ...(mouthWayId ? { mouth_way_id: mouthWayId } : {}),
      ...(Array.isArray(searchNames) ? { search_names: searchNames } : {}),
      artifacts: {
        river_json: `${directory || `rivers/${qid}`}/${kind === "waterbody" ? "waterbody.json" : "river.json"}${compressed ? ".gz" : ""}`,
        ...(bundled ? { browser_diagram: true } : {
          geojson: `${directory || `rivers/${qid}`}/${qid}.geojson`,
          ...(kind === "waterbody" && diagramAvailable !== true ? {} : { svg: `${directory || `rivers/${qid}`}/${qid}.svg` })
        })
      }
    }));
  }

  function optionEnabled(search, hash, key) {
    const enabled = (params) => {
      const value = params.get(key);
      return value !== null && ["true", "yes"].includes(value.trim().toLowerCase());
    };
    return enabled(new URLSearchParams(String(search).replace(/^\?/, ""))) ||
      enabled(new URLSearchParams(String(hash).replace(/^#/, "")));
  }

  function hashWithoutRiver(hash) {
    const input = new URLSearchParams(String(hash).replace(/^#/, ""));
    const result = new URLSearchParams();
    input.forEach((value, key) => {
      if (!["wikidata", "osm", "lawa", "river"].includes(key)) {
        result.append(key, value);
      }
    });
    return result.toString();
  }

  function wikidataHash(qid, currentHash = "") {
    const result = new URLSearchParams({ wikidata: qid });
    const remaining = new URLSearchParams(hashWithoutRiver(currentHash));
    remaining.forEach((value, key) => result.append(key, value));
    return result.toString();
  }

  function osmHash(osmId, currentHash = "", objectType = "relation") {
    const result = new URLSearchParams({ osm: `${objectType}/${osmId}` });
    const remaining = new URLSearchParams(hashWithoutRiver(currentHash));
    remaining.forEach((value, key) => result.append(key, value));
    return result.toString();
  }

  function mapView(hash) {
    const value = new URLSearchParams(String(hash).replace(/^#/, "")).get("map");
    if (!value || !/^\d+(?:\.\d+)?\/-?\d+(?:\.\d+)?\/-?\d+(?:\.\d+)?$/.test(value)) return null;
    const [zoom, lat, lon] = value.split("/").map(Number);
    return zoom <= 22 && lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180
      ? { zoom, lat, lon } : null;
  }

  function mapHash(zoom, lat, lon) {
    return `map=${zoom}/${lat.toFixed(6)}/${lon.toFixed(6)}`;
  }

  function objectReference(hash) {
    const ref = parseHash(hash);
    const match = ref?.kind === "osm" && /^(node|way|relation)\/([1-9]\d*)$/.exec(ref.value);
    return match && Number.isSafeInteger(Number(match[2]))
      ? { type: match[1], id: Number(match[2]), key: ref.value } : null;
  }

  function searchText(value) {
    return String(value || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "")
      .toLocaleLowerCase("de").replace(/ß/g, "ss").trim().replace(/\s+/g, " ");
  }

  function buildSearchIndex(entries) {
    return entries.slice().sort((a, b) => a.name.localeCompare(b.name, "de"))
      .map((entry) => ({
        entry,
        name: searchText(entry.name),
        aliases: (entry.search_names || []).map(searchText),
        text: searchText([entry.name, entry.wikidata_id, ...(entry.lawa_ids || [])].filter(Boolean).join(" ")),
        receiver: searchText(entry.mouth_receiver_name)
      }));
  }

  function searchIndex(index, query) {
    const normalized = searchText(query);
    const words = normalized.split(" ").filter(Boolean);
    const exactNames = [];
    const exactAliases = [];
    const partial = [];
    const matches = (text, receiver) => words.every((word) => text.includes(word)) ||
      (words.length > 1 && receiver && words.some((word) => text.includes(word)) &&
        words.every((word) => text.includes(word) || receiver.includes(word)));
    for (const { entry, name, aliases, text, receiver } of index) {
      if (name === normalized) {
        exactNames.push(entry);
      } else if (aliases.includes(normalized)) {
        exactAliases.push(entry);
      } else if (matches(text, receiver) || aliases.some((alias) => matches(alias, receiver))) {
        partial.push(entry);
      }
    }
    return exactNames.concat(exactAliases, partial);
  }

  const api = {
    mapView, mapHash, objectReference, buildSearchIndex, searchIndex, waterbodyForObject,
    parseHash,
    resolveHash,
    entriesFromWebIndex,
    optionEnabled,
    hashWithoutRiver,
    wikidataHash,
    osmHash
  };
  root.FLUSSDIAGRAMME_RIVER_IDS = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(globalThis);
