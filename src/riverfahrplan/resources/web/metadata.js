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
  const lengthUnitsInKilometres = {
    Q11573: 0.001,
    Q828224: 1
  };
  const areaUnitsInSquareMetres = {
    Q25343: 1,
    Q35852: 10000,
    Q712226: 1000000
  };
  const volumeUnitsInCubicMetres = {
    Q25517: 1,
    Q4243638: 1000000000
  };
  const tributarySideByQid = {
    Q27834806: "left",
    Q25303601: "right"
  };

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

  function osmWaterbodyIds(records) {
    return (records || []).flatMap((record) => {
      if (
        !["relation", "way"].includes(record.object_type) ||
        !record.roles?.includes("main")
      ) {
        return [];
      }
      return splitNames(record.tags?.["ref:fgkz"]).map((value) => ({
        value,
        key: "ref:fgkz",
        record
      }));
    });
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

  function differingNames(osmEntries, wikidataEntries) {
    const result = { osm: [], wikidata: [] };
    const seen = { osm: new Set(), wikidata: new Set() };
    compareNames(osmEntries, wikidataEntries)
      .filter((group) => group.status !== "exact")
      .forEach((group) => {
        ["osm", "wikidata"].forEach((source) => {
          group[source].forEach((entry) => {
            const key = foldedName(entry.value);
            if (!seen[source].has(key)) {
              seen[source].add(key);
              result[source].push(entry.value);
            }
          });
        });
      });
    return result;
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

  function usableStatements(entity, property) {
    return (entity.claims?.[property] || []).filter((statement) =>
      statement.rank !== "deprecated" &&
      statement.mainsnak?.snaktype !== "novalue" &&
      statement.mainsnak?.snaktype !== "somevalue" &&
      statement.mainsnak?.datavalue
    );
  }

  function preferredStatements(statements) {
    const preferred = statements.filter((statement) => statement.rank === "preferred");
    return preferred.length ? preferred : statements;
  }

  function bestStatements(entity, property) {
    return preferredStatements(usableStatements(entity, property));
  }

  function entityId(value) {
    if (typeof value === "string") {
      const match = value.match(/(?:^|\/)(Q[1-9]\d*)$/);
      return match ? match[1] : null;
    }
    const id = value?.id;
    return /^Q[1-9]\d*$/.test(id || "") ? id : null;
  }

  function stringClaims(entity, property) {
    return bestStatements(entity, property).flatMap((statement) => {
      const value = statement.mainsnak.datavalue.value;
      if (typeof value === "string" && value) {
        return [value];
      }
      return [];
    });
  }

  function stringClaim(entity, property) {
    return stringClaims(entity, property)[0] || null;
  }

  function preferredMonolingualQualifier(statement, property, languages) {
    const values = (statement.qualifiers?.[property] || []).flatMap((qualifier) => {
      if (
        qualifier.snaktype === "novalue" ||
        qualifier.snaktype === "somevalue" ||
        !qualifier.datavalue
      ) {
        return [];
      }
      const value = qualifier.datavalue.value;
      return typeof value?.text === "string" && value.text
        ? [{ text: value.text, language: String(value.language || "").toLowerCase() }]
        : [];
    });
    for (const language of languages || []) {
      const match = values.find((value) => value.language === language);
      if (match) {
        return match.text;
      }
    }
    return values[0]?.text || null;
  }

  function imageClaims(entity, languages, property = "P18") {
    return bestStatements(entity, property).slice(0, 50).flatMap((statement) => {
      const filename = statement.mainsnak.datavalue.value;
      if (typeof filename !== "string" || !filename) {
        return [];
      }
      return [{
        filename,
        caption: preferredMonolingualQualifier(statement, "P2096", languages)
      }];
    });
  }

  function itemClaims(entity, property) {
    return bestStatements(entity, property).flatMap((statement) => {
      const qid = entityId(statement.mainsnak.datavalue.value);
      return qid ? [qid] : [];
    });
  }

  function itemFacts(entity, property) {
    return Array.from(new Set(itemClaims(entity, property))).map((qid) => ({
      qid,
      label: qid
    }));
  }

  function tributarySideQualifiers(statements) {
    return statements.flatMap((statement) =>
      (statement.qualifiers?.P3871 || []).flatMap((qualifier) => {
        if (
          qualifier.snaktype === "novalue" ||
          qualifier.snaktype === "somevalue" ||
          !qualifier.datavalue
        ) {
          return [];
        }
        const qid = entityId(qualifier.datavalue.value);
        return qid ? [{
          qid,
          side: tributarySideByQid[qid] || null
        }] : [];
      })
    );
  }

  function uniqueTributarySides(entries) {
    return Array.from(new Map(
      entries.map((entry) => [`${entry.qid}/${entry.side || ""}`, entry])
    ).values());
  }

  function tributarySideClaims(entity) {
    const direct = Array.from(new Set(itemClaims(entity, "P3871")))
      .map((qid) => ({
        qid,
        side: tributarySideByQid[qid] || null
      }));
    const mouthQualifiers = tributarySideQualifiers(
      bestStatements(entity, "P403")
    );
    return uniqueTributarySides([...direct, ...mouthQualifiers]);
  }

  function tributarySideClaimsFromReceiver(entity, tributaryQid) {
    const statements = usableStatements(entity, "P974").filter((statement) =>
      entityId(statement.mainsnak.datavalue.value) === tributaryQid
    );
    return tributarySideQualifiers(preferredStatements(statements));
  }

  function quantityClaims(entity, property) {
    return bestStatements(entity, property).flatMap((statement) => {
      const value = statement.mainsnak.datavalue.value;
      const amount = Number(value?.amount);
      if (!Number.isFinite(amount)) {
        return [];
      }
      const unitQid = entityId(value.unit);
      const factor = lengthUnitsInKilometres[unitQid];
      return [{
        amount,
        unitQid,
        kilometres: factor === undefined ? null : amount * factor
      }];
    });
  }

  function measurementClaims(entity, property, units, valueKey) {
    return bestStatements(entity, property).flatMap((statement) => {
      const value = statement.mainsnak.datavalue.value;
      const amount = Number(value?.amount);
      if (!Number.isFinite(amount)) {
        return [];
      }
      const unitQid = entityId(value.unit);
      const factor = units[unitQid];
      return [{
        amount,
        unitQid,
        [valueKey]: factor === undefined ? null : amount * factor
      }];
    });
  }

  function compareLength(osmKilometres, wikidataLengths) {
    if (!wikidataLengths?.length) {
      return { status: "missing", differencePercent: null };
    }
    if (!Number.isFinite(osmKilometres) || osmKilometres <= 0) {
      return { status: "unverified", differencePercent: null };
    }
    const comparable = wikidataLengths.filter((entry) =>
      Number.isFinite(entry.kilometres) && entry.kilometres >= 0
    );
    if (!comparable.length) {
      return { status: "unsupported", differencePercent: null };
    }
    const closest = comparable.reduce((current, entry) =>
      Math.abs(entry.kilometres - osmKilometres) <
        Math.abs(current.kilometres - osmKilometres)
        ? entry
        : current
    );
    const differencePercent = Math.abs(closest.kilometres - osmKilometres) /
      osmKilometres * 100;
    return {
      status: differencePercent <= 5 ? "close" : "different",
      differencePercent,
      wikidataKilometres: closest.kilometres
    };
  }

  function compareCounts(modelCount, wikidataItems) {
    if (!Array.isArray(wikidataItems) || !wikidataItems.length) {
      return "missing";
    }
    if (!Number.isInteger(modelCount) || modelCount < 0) {
      return "unverified";
    }
    return modelCount === wikidataItems.length ? "exact" : "different";
  }

  function compareWaterbodyIds(osmEntries, wikidataIds) {
    const osm = new Set((osmEntries || []).map((entry) => entry.value));
    const wikidata = new Set((wikidataIds || []).filter(Boolean));
    if (!wikidata.size) {
      return "missing";
    }
    if (!osm.size) {
      return "unverified";
    }
    const matching = Array.from(osm).filter((value) => wikidata.has(value)).length;
    if (!matching) {
      return "different";
    }
    return matching === osm.size && matching === wikidata.size
      ? "exact"
      : "partial";
  }

  function compareTributarySide(modelSide, wikidataSides) {
    if (!["left", "right"].includes(modelSide)) {
      return "unverified";
    }
    if (!wikidataSides?.length) {
      return "missing";
    }
    const supported = Array.from(new Set(
      wikidataSides
        .map((entry) => entry.side)
        .filter((side) => ["left", "right"].includes(side))
    ));
    if (!supported.length) {
      return "unsupported";
    }
    if (!supported.includes(modelSide)) {
      return "different";
    }
    return supported.length === 1 && supported.length === wikidataSides.length
      ? "exact"
      : "partial";
  }

  function compareEntityIds(modelIds, wikidataItems) {
    const model = new Set((modelIds || []).filter((qid) => /^Q[1-9]\d*$/.test(qid)));
    const wikidata = new Set((wikidataItems || []).map((item) => item.qid));
    if (!wikidata.size) {
      return "missing";
    }
    if (!model.size) {
      return "unverified";
    }
    const matching = Array.from(model).filter((qid) => wikidata.has(qid)).length;
    if (!matching) {
      return "different";
    }
    if (matching === model.size && matching === wikidata.size) {
      return "exact";
    }
    return "partial";
  }

  function compareAdministrativeEntities(osmAreas, wikidataItems) {
    const wikidataQids = Array.from(new Set(
      (wikidataItems || [])
        .map((item) => item.qid)
        .filter((qid) => /^Q[1-9]\d*$/.test(qid || ""))
    ));
    if (!wikidataQids.length) {
      return { status: "missing", matchedQids: [], unmatchedQids: [] };
    }
    const osmQids = new Set(
      (osmAreas || [])
        .filter((area) => area.category === "administrative")
        .map((area) => area.wikidata_id)
        .filter((qid) => /^Q[1-9]\d*$/.test(qid || ""))
    );
    if (!osmQids.size) {
      return {
        status: "unverified",
        matchedQids: [],
        unmatchedQids: wikidataQids
      };
    }
    const matchedQids = wikidataQids.filter((qid) => osmQids.has(qid));
    const unmatchedQids = wikidataQids.filter((qid) => !osmQids.has(qid));
    return {
      status: matchedQids.length === wikidataQids.length
        ? "exact"
        : matchedQids.length ? "partial" : "unverified",
      matchedQids,
      unmatchedQids
    };
  }

  function preferredLabel(entity, languages, fallback) {
    for (const language of languages || []) {
      const label = entity?.labels?.[language]?.value;
      if (label) {
        return label;
      }
    }
    const anyLabel = Object.values(entity?.labels || {}).find((label) => label.value);
    return anyLabel?.value || fallback;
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
      commons,
      facts: {
        lengths: quantityClaims(entity, "P2043"),
        sources: itemFacts(entity, "P885"),
        mouths: itemFacts(entity, "P403"),
        tributarySides: tributarySideClaims(entity),
        tributaries: itemFacts(entity, "P974"),
        throughWaterbodies: itemFacts(entity, "P469"),
        watershedAreas: measurementClaims(
          entity,
          "P2053",
          areaUnitsInSquareMetres,
          "squareMetres"
        ),
        areas: measurementClaims(
          entity,
          "P2046",
          areaUnitsInSquareMetres,
          "squareMetres"
        ),
        volumes: measurementClaims(
          entity,
          "P2234",
          volumeUnitsInCubicMetres,
          "cubicMetres"
        ),
        images: imageClaims(entity, languages),
        winterImages: imageClaims(entity, languages, "P5252"),
        waterbodyIds: stringClaims(entity, "P3866"),
        administrativeEntities: itemFacts(entity, "P131")
      }
    };
  }

  function relatedEntityIds(data) {
    return Array.from(new Set([
      ...(data.facts?.sources || []).map((item) => item.qid),
      ...(data.facts?.mouths || []).map((item) => item.qid),
      ...(data.facts?.administrativeEntities || []).map((item) => item.qid)
    ])).slice(0, 50);
  }

  function applyRelatedEntities(data, payload, languages) {
    const labels = new Map();
    Object.entries(payload.entities || {}).forEach(([qid, entity]) => {
      if (!Object.prototype.hasOwnProperty.call(entity, "missing")) {
        labels.set(qid, preferredLabel(entity, languages, qid));
      }
    });
    const labelItems = (items) => items.map((item) => ({
      ...item,
      label: labels.get(item.qid) || item.qid
    }));
    const receiverSides = (data.facts?.mouths || []).flatMap((mouth) => {
      const receiver = payload.entities?.[mouth.qid];
      if (!receiver || Object.prototype.hasOwnProperty.call(receiver, "missing")) {
        return [];
      }
      return tributarySideClaimsFromReceiver(receiver, data.qid);
    });
    const tributarySides = uniqueTributarySides([
      ...(data.facts?.tributarySides || []),
      ...receiverSides
    ]);
    return {
      ...data,
      facts: {
        ...data.facts,
        sources: labelItems(data.facts.sources),
        mouths: labelItems(data.facts.mouths),
        administrativeEntities: labelItems(
          data.facts.administrativeEntities
        ),
        tributarySides
      }
    };
  }

  function normalisedFilename(value) {
    return String(value || "")
      .replace(/^File:/i, "")
      .replace(/_/g, " ")
      .trim()
      .toLocaleLowerCase("und");
  }

  function imageCandidate(value) {
    if (typeof value === "string") {
      return { filename: value, caption: null };
    }
    return {
      filename: String(value?.filename || "").trim(),
      caption: value?.caption || null
    };
  }

  function normaliseCommonsImages(payload, candidates) {
    if (payload.error) {
      throw new Error(`Commons-Fehler: ${payload.error.code || "unbekannt"}`);
    }
    const requested = (candidates || []).map(imageCandidate);
    const byFilename = new Map(requested.map((candidate) => [
      normalisedFilename(candidate.filename), candidate
    ]));
    const available = new Map();
    Object.values(payload.query?.pages || {}).forEach((page) => {
      const imageInfo = page?.imageinfo?.[0];
      if (!imageInfo?.thumburl || !imageInfo?.descriptionurl) {
        return;
      }
      const candidate = byFilename.get(normalisedFilename(page.title)) ||
        (requested.length === 1 ? requested[0] : null);
      if (!candidate) {
        return;
      }
      const metadata = imageInfo.extmetadata || {};
      const value = (key) => metadata[key]?.value || null;
      const dimension = (raw) => {
        const number = Number(raw);
        return Number.isFinite(number) && number > 0 ? number : null;
      };
      available.set(normalisedFilename(candidate.filename), {
        filename: candidate.filename,
        caption: candidate.caption,
        width: dimension(imageInfo.width),
        height: dimension(imageInfo.height),
        thumbUrl: imageInfo.thumburl,
        descriptionUrl: imageInfo.descriptionurl,
        artistHtml: value("Artist"),
        creditHtml: value("Credit"),
        licenseName: value("LicenseShortName"),
        licenseUrl: value("LicenseUrl")
      });
    });
    return requested.flatMap((candidate) => {
      const image = available.get(normalisedFilename(candidate.filename));
      return image ? [image] : [];
    });
  }

  function normaliseCommonsImage(payload, filename) {
    const images = normaliseCommonsImages(payload, [filename]);
    if (!images.length) {
      throw new Error(`Commons-Datei ${filename} wurde nicht gefunden.`);
    }
    return images[0];
  }

  function imageCandidateGroups(facts, latitude, date = new Date()) {
    const month = date.getMonth();
    const winter = Number.isFinite(latitude) && Math.abs(latitude) >= 23.44 &&
      (latitude >= 0 ? [11, 0, 1] : [5, 6, 7]).includes(month);
    return [winter ? facts?.winterImages : null, facts?.images]
      .filter((images) => images?.length);
  }

  function choosePreferredImage(images) {
    if (!images?.length) {
      return null;
    }
    return images.find((image) =>
      image.width !== null && image.height !== null && image.width >= image.height
    ) || images[0];
  }

  function createCommonsClient(options) {
    const endpoint = options.endpoint;
    const language = options.language || "de";
    const fetchImpl = options.fetchImpl || root.fetch.bind(root);
    const cache = new Map();

    function requestImages(candidates) {
      const url = new URL(endpoint);
      url.search = new URLSearchParams({
        action: "query",
        prop: "imageinfo",
        titles: candidates.map((candidate) => `File:${candidate.filename}`).join("|"),
        iiprop: "url|size|extmetadata",
        iiurlwidth: "720",
        iiextmetadatalanguage: language,
        iiextmetadatafilter: "Artist|Credit|LicenseShortName|LicenseUrl",
        format: "json",
        origin: "*"
      });
      return fetchImpl(url, {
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
        .then((payload) => normaliseCommonsImages(payload, candidates));
    }

    function loadMany(values) {
      const candidates = (values || [])
        .map(imageCandidate)
        .filter((candidate) => candidate.filename)
        .slice(0, 50);
      if (!candidates.length) {
        return Promise.resolve([]);
      }
      const key = candidates.map((candidate) =>
        `${candidate.filename}\u0000${candidate.caption || ""}`
      ).join("\u0001");
      if (cache.has(key)) {
        return cache.get(key);
      }
      const request = requestImages(candidates).catch((error) => {
        if (cache.get(key) === request) {
          cache.delete(key);
        }
        throw error;
      });
      cache.set(key, request);
      return request;
    }

    function load(filename) {
      const normalisedFilename = String(filename || "").trim();
      if (!normalisedFilename) {
        return Promise.reject(new Error("Ungültiger Commons-Dateiname."));
      }
      if (cache.has(normalisedFilename)) {
        return cache.get(normalisedFilename);
      }
      const request = requestImages([imageCandidate(normalisedFilename)])
        .then((images) => {
          if (!images.length) {
            throw new Error(`Commons-Datei ${normalisedFilename} wurde nicht gefunden.`);
          }
          return images[0];
        })
        .catch((error) => {
          if (cache.get(normalisedFilename) === request) {
            cache.delete(normalisedFilename);
          }
          throw error;
        });
      cache.set(normalisedFilename, request);
      return request;
    }

    return { load, loadMany };
  }

  function createClient(options) {
    const endpoint = options.endpoint;
    const languages = options.languages;
    const fetchImpl = options.fetchImpl || root.fetch.bind(root);
    const cache = new Map();

    function requestUrl(ids, props) {
      const url = new URL(endpoint);
      url.search = new URLSearchParams({
        action: "wbgetentities",
        ids: ids.join("|"),
        props,
        languages: languages.join("|"),
        format: "json",
        origin: "*"
      });
      return url;
    }

    function requestJson(url) {
      return fetchImpl(url, {
        credentials: "omit",
        referrerPolicy: "no-referrer",
        headers: { Accept: "application/json" }
      }).then((response) => {
        if (!response.ok) {
          throw new Error(`${response.status} ${response.statusText}`);
        }
        return response.json();
      });
    }

    function load(qid) {
      if (!/^Q[1-9]\d*$/.test(qid)) {
        return Promise.reject(new Error(`Ungültige Wikidata-ID: ${qid}`));
      }
      if (cache.has(qid)) {
        return cache.get(qid);
      }
      const request = requestJson(requestUrl(
        [qid],
        "labels|aliases|claims|info|sitelinks/urls"
      ))
        .then((payload) => normaliseEntity(payload, qid, languages))
        .then(async (data) => {
          const relatedIds = relatedEntityIds(data);
          if (!relatedIds.length) {
            return data;
          }
          try {
            const payload = await requestJson(requestUrl(
              relatedIds,
              "labels|claims|info"
            ));
            return applyRelatedEntities(data, payload, languages);
          } catch (error) {
            return data;
          }
        })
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
    compareAdministrativeEntities,
    compareCounts,
    compareEntityIds,
    compareLength,
    compareNames,
    compareTributarySide,
    compareWaterbodyIds,
    choosePreferredImage,
    imageCandidateGroups,
    createClient,
    createCommonsClient,
    differingNames,
    normaliseCommonsImage,
    normaliseCommonsImages,
    normaliseEntity,
    osmNames,
    osmWaterbodyIds,
    preferredLanguages
  };
}(typeof window === "undefined" ? globalThis : window));
