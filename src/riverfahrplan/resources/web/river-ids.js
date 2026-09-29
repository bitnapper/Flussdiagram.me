(function (root) {
  "use strict";

  function parseHash(hash) {
    const params = new URLSearchParams(String(hash).replace(/^#/, ""));
    for (const key of ["wikidata", "osm", "lawa", "river"]) {
      if (params.has(key)) {
        return { kind: key === "river" ? "wikidata" : key, value: params.get(key) };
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

  function entriesFromWebIndex(index) {
    return index.rivers.map(([qid, name, relations, ways, lawa, directory]) => ({
      wikidata_id: qid.startsWith("Q") ? qid : null,
      ...(qid.startsWith("Q") ? {} : { river_id: qid }),
      name, osm_relation_ids: relations, osm_way_ids: ways, lawa_ids: lawa,
      artifacts: {
        geojson: `${directory || `rivers/${qid}`}/${qid}.geojson`,
        river_json: `${directory || `rivers/${qid}`}/river.json`,
        svg: `${directory || `rivers/${qid}`}/${qid}.svg`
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

  const api = {
    parseHash,
    resolveHash,
    entriesFromWebIndex,
    optionEnabled,
    hashWithoutRiver,
    wikidataHash,
    osmHash
  };
  root.RIVERFAHRPLAN_RIVER_IDS = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(globalThis);
