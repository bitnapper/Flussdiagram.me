(function (root) {
  "use strict";

  const nameKeys = [
    "name",
    "official_name",
    "alt_name",
    "old_name",
    "short_name",
    "loc_name"
  ];

  function preferredLanguages(browserLanguages, documentLanguage) {
    const result = [];
    const add = (language) => {
      const normalised = String(language || "").trim().toLowerCase().replace("_", "-");
      if (!normalised) {
        return;
      }
      if (!result.includes(normalised)) {
        result.push(normalised);
      }
      const base = normalised.split("-", 1)[0];
      if (base && !result.includes(base)) {
        result.push(base);
      }
    };
    (browserLanguages || []).forEach(add);
    add(documentLanguage);
    add("de");
    add("en");
    return result;
  }

  function splitNames(value) {
    return String(value || "")
      .split(";")
      .map((name) => name.trim())
      .filter(Boolean);
  }

  function osmNames(records) {
    return (records || []).flatMap((record) => Object.entries(record.tags || {})
      .filter(([key, value]) => value && (
        nameKeys.includes(key) || key.startsWith("name:")
      ))
      .flatMap(([key, value]) => splitNames(value).map((name) => ({
        value: name,
        key,
        record
      }))));
  }

  function wikidataNames(entity, languages) {
    const result = [];
    (languages || []).forEach((language) => {
      const label = entity.labels?.[language]?.value;
      if (label) {
        result.push({ value: label, kind: "label", language });
      }
      (entity.aliases?.[language] || []).forEach((alias) => {
        if (alias.value) {
          result.push({ value: alias.value, kind: "alias", language });
        }
      });
    });
    return result;
  }

  function foldedName(value) {
    return String(value || "")
      .normalize("NFKC")
      .trim()
      .toLocaleLowerCase("und")
      .replace(/\s+/g, " ");
  }

  function comparisonKey(value) {
    return foldedName(value).replace(/[\s\-_‐‑‒–—―.·'’]+/g, "");
  }

  function uniqueEntries(entries, source) {
    const seen = new Set();
    return entries.filter((entry) => {
      const origin = source === "osm"
        ? `${entry.key}/${entry.record.object_type}/${entry.record.osm_id}`
        : `${entry.kind}/${entry.language}`;
      const key = `${entry.value}/${origin}`;
      if (seen.has(key)) {
        return false;
      }
      seen.add(key);
      return true;
    });
  }

  function compareNames(osmEntries, wikidataEntries) {
    const groups = new Map();
    const add = (source, entry) => {
      const key = comparisonKey(entry.value);
      if (!key) {
        return;
      }
      const group = groups.get(key) || { osm: [], wikidata: [] };
      group[source].push(entry);
      groups.set(key, group);
    };
    (osmEntries || []).forEach((entry) => add("osm", entry));
    (wikidataEntries || []).forEach((entry) => add("wikidata", entry));

    return Array.from(groups.values()).map((group) => {
      group.osm = uniqueEntries(group.osm, "osm");
      group.wikidata = uniqueEntries(group.wikidata, "wikidata");
      if (!group.osm.length) {
        return { ...group, status: "wikidata_only" };
      }
      if (!group.wikidata.length) {
        return { ...group, status: "osm_only" };
      }
      const osmExact = new Set(group.osm.map((entry) => foldedName(entry.value)));
      const exact = group.wikidata.some((entry) => osmExact.has(foldedName(entry.value)));
      return { ...group, status: exact ? "exact" : "variant" };
    });
  }

  function sitelinkUrl(sitelink, host) {
    if (!sitelink) {
      return null;
    }
    if (sitelink.url) {
      return sitelink.url;
    }
    return `https://${host}/wiki/${encodeURIComponent(sitelink.title.replace(/ /g, "_"))}`;
  }

  function stringClaim(entity, property) {
    for (const statement of entity.claims?.[property] || []) {
      if (statement.rank === "deprecated") {
        continue;
      }
      const value = statement.mainsnak?.datavalue?.value;
      if (typeof value === "string" && value) {
        return value;
      }
    }
    return null;
  }

  function normaliseEntity(payload, qid, languages) {
    if (payload.error) {
      throw new Error(`Wikidata-Fehler: ${payload.error.code || "unbekannt"}`);
    }
    const entity = payload.entities?.[qid];
    if (!entity || Object.prototype.hasOwnProperty.call(entity, "missing")) {
      throw new Error(`Wikidata-Objekt ${qid} wurde nicht gefunden.`);
    }
    const wikipedia = (languages || []).flatMap((language) => {
      const sitelink = entity.sitelinks?.[`${language}wiki`];
      const url = sitelinkUrl(sitelink, `${language}.wikipedia.org`);
      return url ? [{ language, title: sitelink.title, url }] : [];
    });
    const commonsSitelink = entity.sitelinks?.commonswiki;
    const commonsCategory = stringClaim(entity, "P373");
    const commons = sitelinkUrl(commonsSitelink, "commons.wikimedia.org") ||
      (commonsCategory
        ? `https://commons.wikimedia.org/wiki/Category:${encodeURIComponent(commonsCategory.replace(/ /g, "_"))}`
        : null);
    return {
      qid,
      revision: entity.lastrevid || null,
      names: wikidataNames(entity, languages),
      wikipedia,
      commons
    };
  }

  function createClient(options) {
    const endpoint = options.endpoint;
    const languages = options.languages;
    const fetchImpl = options.fetchImpl || root.fetch.bind(root);
    const cache = new Map();

    function load(qid) {
      if (!/^Q[1-9]\d*$/.test(qid)) {
        return Promise.reject(new Error(`Ungültige Wikidata-ID: ${qid}`));
      }
      if (cache.has(qid)) {
        return cache.get(qid);
      }
      const url = new URL(endpoint);
      url.search = new URLSearchParams({
        action: "wbgetentities",
        ids: qid,
        props: "labels|aliases|claims|info|sitelinks/urls",
        languages: languages.join("|"),
        format: "json",
        origin: "*"
      });
      const request = fetchImpl(url, {
        credentials: "omit",
        referrerPolicy: "no-referrer",
        headers: { Accept: "application/json" }
      })
        .then((response) => {
          if (!response.ok) {
            throw new Error(`${response.status} ${response.statusText}`);
          }
          return response.json();
        })
        .then((payload) => normaliseEntity(payload, qid, languages))
        .catch((error) => {
          if (cache.get(qid) === request) {
            cache.delete(qid);
          }
          throw error;
        });
      cache.set(qid, request);
      return request;
    }

    return { load, languages };
  }

  root.RIVERFAHRPLAN_METADATA = {
    compareNames,
    createClient,
    normaliseEntity,
    osmNames,
    preferredLanguages
  };
}(typeof window === "undefined" ? globalThis : window));
