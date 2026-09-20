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
      return { status: "found", qid: matches[0].wikidata_id };
    }
    return {
      status: matches.length > 1 ? "ambiguous" : "missing",
      reference,
      qids: matches.map((entry) => entry.wikidata_id)
    };
  }

  function wikidataHash(qid) {
    return `wikidata=${encodeURIComponent(qid)}`;
  }

  const api = { parseHash, resolveHash, wikidataHash };
  root.RIVERFAHRPLAN_RIVER_IDS = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(globalThis);
