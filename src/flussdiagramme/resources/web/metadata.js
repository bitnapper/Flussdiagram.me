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
      .filter(([key, value]) => value && !/:source(?:$|:)/.test(key) && (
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
    const ranked = preferredStatements((entity.claims?.[property] || []).filter(statement => statement.rank !== "deprecated"));
    return usableStatements({claims:{[property]:ranked}}, property);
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
    return usableStatements(entity, property)
      .sort((a, b) => Number(b.rank === "preferred") - Number(a.rank === "preferred"))
      .flatMap((statement) => {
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

  function quantityResolution(amount) {
    const match = String(amount).match(/^[+-]?\d+(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/);
    return match ? 10 ** (Number(match[2] || 0) - (match[1]?.length || 0)) : 0;
  }

  function formatCalculatedKilometres(kilometres) {
    if (!Number.isFinite(kilometres) || kilometres < 0) {
      return "—";
    }
    const rounded = Math.ceil(Number((kilometres * 100).toPrecision(15))) / 100;
    return new Intl.NumberFormat("de", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    }).format(rounded) + " km";
  }

  function mergeMeasurements(entries, valueKey) {
    const selected = [];
    const ordered = entries.filter(entry => Number.isFinite(entry[valueKey]))
      .sort((a,b) => (a.resolution || 0)-(b.resolution || 0) || a[valueKey]-b[valueKey]);
    for (const entry of ordered) {
      const tolerance = Math.max(entry.resolution || 0, 1e-10) / 2;
      if (!selected.some(existing => (valueKey !== "amount" || existing.unitQid === entry.unitQid) && Math.abs(existing[valueKey]-entry[valueKey]) <= tolerance + 1e-10)) selected.push(entry);
    }
    selected.sort((a,b) => a[valueKey]-b[valueKey]);
    const unknown = entries.filter(entry => !Number.isFinite(entry[valueKey]));
    return [...selected, ...unknown.filter((entry,index) => unknown.findIndex(other =>
      other.amount === entry.amount && other.unitQid === entry.unitQid) === index)];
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
        resolution: quantityResolution(value.amount) * (factor === undefined ? 1 : factor),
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
        resolution: quantityResolution(value.amount) * (factor === undefined ? 1 : factor),
        ...(statement.id ? {statementId: statement.id} : {}),
        [valueKey]: factor === undefined ? null : amount * factor
      }];
    });
  }

  const elevationUnits = {Q11573: 1, Q828224: 1000, Q3710: .3048};

  function endpointElevations(entity, property) {
    const qualifiers = bestStatements(entity, property).flatMap(statement =>
      statement.qualifiers?.P2044 || []);
    return measurementClaims({claims: {P2044: qualifiers.map(mainsnak => ({mainsnak}))}},
      "P2044", elevationUnits, "metres").map(value => value.metres);
  }

  function riverElevations(river, facts = {}) {
    function endpoint(id, alternatives) {
      const records = (river.metadata?.osm_objects || []).filter(record =>
        record.object_type === "node" && record.osm_id === id);
      const osm = [...new Set(records.map(record =>
        parseOsmMeasurement(record.tags?.ele, "length")).filter(Number.isFinite))];
      if (osm.length === 1) return {metres: osm[0], source: "OSM"};
      if (osm.length > 1) return null;
      const wikidata = [...new Set(alternatives.filter(Number.isFinite))];
      return wikidata.length === 1 ? {metres: wikidata[0], source: "Wikidata"} : null;
    }
    const source = endpoint(river.source_node_id, facts.sourceElevations || []);
    const mouth = endpoint(river.mouth_node_id, facts.mouthElevations || []);
    const difference = source && mouth && source.metres >= mouth.metres
      ? source.metres - mouth.metres : null;
    const length = river.main_length_km;
    const gradient = difference !== null && Number.isFinite(length) && length > 0
      ? difference / length : null;
    return {source, mouth, difference, gradient};
  }

  function osmIdClaims(entity, property) {
    const valid = bestStatements(entity, property).filter(statement =>
      typeof statement.mainsnak.datavalue.value === "string" &&
      /^[1-9]\d*$/.test(statement.mainsnak.datavalue.value));
    return [...new Set(preferredStatements(valid).map(statement => statement.mainsnak.datavalue.value))];
  }

  function timeClaims(entity, property) {
    return bestStatements(entity, property).flatMap(statement => {
      const value = statement.mainsnak.datavalue.value;
      if (typeof value?.time !== "string") return [];
      const match = /^\+(\d+)-(\d{2})-(\d{2})T/.exec(value.time);
      const calendar = entityId(value.calendarmodel);
      const precision = Number(value.precision);
      const supported = match && calendar === "Q1985727" && [9, 10, 11].includes(precision);
      const iso = supported ? [String(Number(match[1])).padStart(4, "0"),
        ...(precision >= 10 ? [match[2]] : []), ...(precision >= 11 ? [match[3]] : [])].join("-") : null;
      return [{ time: value.time, precision, calendar, iso,
        label: iso || `${value.time} (Genauigkeit ${precision}, ${calendar || "Kalender unbekannt"})` }];
    });
  }

  function osmTagValues(records, keys) {
    return records.flatMap(record => keys.flatMap(key => {
      const value = record.tags?.[key];
      return typeof value === "string" && value.trim() ? [{ key, value: value.trim(), record }] : [];
    }));
  }

  function parseOsmMeasurement(value, kind) {
    const match = /^([+-]?\d+(?:\.\d+)?)\s*([a-zA-Z³0-9]*)$/.exec(String(value).trim());
    if (!match) return null;
    const units = kind === "volume" ? { "": 1, m3: 1, "m³": 1, km3: 1000000000, "km³": 1000000000, l: .001, L: .001 } :
      { "": 1, m: 1, km: 1000, ft: .3048, mi: 1609.344 };
    const factor = units[match[2]];
    const amount = factor === undefined ? NaN : Number(match[1]) * factor;
    return Number.isFinite(amount) && (kind !== "volume" || amount >= 0) ? amount : null;
  }

  function compareMeasurements(osmValues, wikidataValues) {
    if (!wikidataValues.length) return { status: "missing", label: "fehlt in Wikidata" };
    if (!osmValues.length) return { status: "unverified", label: "fehlt in OSM" };
    if (osmValues.some(v => !Number.isFinite(v))) return { status: "unsupported", label: "OSM-Einheit oder Wert nicht vergleichbar" };
    if (wikidataValues.some(v => !Number.isFinite(v))) return { status: "unsupported", label: "Wikidata-Einheit nicht vergleichbar" };
    const values = [...new Set(osmValues)];
    if (values.length !== 1) return { status: "unverified", label: "mehrere unterschiedliche OSM-Werte" };
    const matches = wikidataValues.filter(v => Math.abs(v-values[0]) <= Math.max(1e-8, Math.abs(values[0])*1e-8));
    return matches.length === wikidataValues.length ? {status:"exact", label:"stimmt überein"} :
      matches.length ? {status:"partial", label:"teilweise übereinstimmend"} : {status:"different", label:"abweichend"};
  }

  function waterbodyFactRows(records, facts, model = {}) {
    const rows = [];
    const row = (label, osm, wikidata, result, explanation = null) => rows.push({label, osm, wikidata, ...result, explanation});
    for (const [label, values, keys] of [["Inbetriebnahme (P729)", facts.serviceDates || [], ["start_date"]],
                                 ["Entstehung / Erbauung (P571)", facts.inceptionDates || [], ["start_date", "construction_date", "year_of_construction"]]]) {
      const dates = osmTagValues(records, keys);
      const dateValues = dates.map(v => v.value);
      const wdDates = values.map(v => v.iso);
      const comparable = dateValues.length && dateValues.every(v => /^\d{4}(?:-\d{2})?(?:-\d{2})?$/.test(v)) && wdDates.every(Boolean);
      const overlaps = comparable && dateValues.some(osm => wdDates.some(wd => osm.startsWith(wd) || wd.startsWith(osm)));
      const dateResult = !values.length ? "fehlt in Wikidata" : !dates.length ? "fehlt in OSM" :
        !comparable ? "Datumsformat, Kalender und Ereignisbezug prüfen" :
        overlaps ? "Datumswerte vereinbar – Ereignisbezug prüfen" : "Datumswerte abweichend – Ereignisbezug prüfen";
      row(label, dates, values.map(v => ({label:v.label})),
        {status:!values.length ? "missing" : comparable && !overlaps ? "different" : "unverified",labelResult:dateResult},
        "start_date kann Eröffnung oder Fertigstellung bedeuten; P729 und P571 beschreiben unterschiedliche Ereignisse. Kalender und Datumsgenauigkeit werden nicht gleichgesetzt.");
    }
    for (const [label, keys, values, kind, valueKey, unit] of [
      ["Höhe über Meer (P2044)", ["ele"], facts.elevations || [], "length", "metres", "m"],
      ["Länge (P2043)", ["length"], facts.lengths || [], "length", "kilometres", "km"],
      ["Volumen (P2234)", ["volume", "capacity"], facts.volumes || [], "volume", "cubicMetres", "m³"]
    ]) {
      const osm = osmTagValues(records, keys);
      const wd = values.map(v => v[valueKey] === null ? null : v[valueKey] * (valueKey === "kilometres" ? 1000 : 1));
      const osmMeasurements = osm.filter(v => v.key !== "capacity").map(v => parseOsmMeasurement(v.value, kind));
      const lengths = [...new Set(osmMeasurements)];
      if (valueKey === "kilometres" && lengths.length === 1 && lengths[0] > 0) {
        const comparison = compareLength(lengths[0] / 1000, values);
        row(label, [{kilometres: lengths[0] / 1000}], values, comparison,
          "Länge aus dem OSM-Tag length. Für den Vergleich wird der nächstliegende Wikidata-Wert herangezogen.");
        continue;
      }
      const result = compareMeasurements(osmMeasurements, wd);
      if (kind === "volume" && osm.length && osm.every(v => v.key === "capacity") && values.length) {
        result.label = "nur Kapazität vorhanden – Volumen nicht bestätigt";
      }
      row(label, osm, valueKey === "kilometres" ? values : values.map(v => ({label:v[valueKey] === null ? `${v.amount} ${v.unitQid || "unbekannte Einheit"}` :
        `${new Intl.NumberFormat("de", {maximumFractionDigits:6}).format(v[valueKey])} ${unit}`})),
        {status:result.status,labelResult:result.label},
        kind === "volume" ? "Verglichen wird volume; capacity bezeichnet eine Kapazität und wird nicht als gemessenes Wasservolumen übernommen." :
        valueKey === "metres" ? "OSM ele und Wikidata können unterschiedliche Wasserstände oder Höhenbezüge beschreiben." :
        "Länge aus length; weder Uferumfang noch Fluss-Hauptpfadlänge wird als Seelänge ausgegeben.");
    }
    if (facts.perimeters?.length || Number.isFinite(model.perimeter_m)) {
      const osm = Number.isFinite(model.perimeter_m) ? [model.perimeter_m] : [];
      const comparison = compareMeasurements(osm, (facts.perimeters || []).map(v => v.kilometres === null ? null : v.kilometres*1000));
      row("Umfang (P2547)", osm.map(v => ({label:formatCalculatedKilometres(v/1000)})),
        (facts.perimeters || []).map(v => ({label:v.kilometres === null ? `${v.amount} ${v.unitQid || "unbekannte Einheit"}` : `${new Intl.NumberFormat("de", {maximumFractionDigits:3}).format(v.kilometres)} km`})),
        {status:comparison.status,labelResult:comparison.label}, "Geodätisch berechnete gesamte Uferlinie einschließlich Inselufern; Kartierungsdetails und Wasserstand können den Umfang beeinflussen.");
    }
    if (facts.areas?.length || (Number.isFinite(model.area_m2) && model.area_m2 > 0)) {
      const osm = Number.isFinite(model.area_m2) && model.area_m2 > 0 ? [model.area_m2] : [];
      const values = facts.areas || [];
      const comparison = compareMeasurements(osm, values.map(v => v.squareMetres));
      const areaLabel = value => `${new Intl.NumberFormat("de", {maximumFractionDigits:2}).format(Math.ceil(Number((value / 10000).toPrecision(15))) / 100)} km²`;
      row("Wasserfläche", osm.map(value => ({label:areaLabel(value)})),
        mergeMeasurements(values, "squareMetres").map(value => ({label:Number.isFinite(value.squareMetres) ?
          areaLabel(value.squareMetres) : `${value.amount} ${value.unitQid || "unbekannte Einheit"}`})),
        {status:comparison.status,labelResult:comparison.label},
        "Berechnete OSM-Wasserfläche einschließlich Aussparung von Inseln. Der Abgleich verwendet ungerundete Werte; Wasserstand und Kartierungsdetails können Abweichungen verursachen.");
    }
    const heritage = facts.heritageDesignations || [];
    row("Schutzkategorie (P1435)", osmTagValues(records, ["heritage", "heritage:operator", "heritage:ref", "protection_title", "protect_class"]), heritage,
      {status:heritage.length ? "unverified" : "missing",labelResult:heritage.length ? "Schutzsystem und Kategorie prüfen" : "fehlt in Wikidata"},
      "P1435 bezeichnet einen Denkmal-/Schutzstatus. OSM heritage, protect_class und Schutzgebiet-Zugehörigkeit sind keine automatisch gleichwertigen Kategorien.");
    return rows;
  }

  function operatorFactRow(records, operators) {
    const operatorIds = osmTagValues(records, ["operator:wikidata"]).flatMap(v => v.value.split(";").map(q => q.trim()).filter(q => /^Q[1-9]\d*$/.test(q)));
    const operatorStatus = compareEntityIds(operatorIds, operators);
    const statusLabels = {exact:"stimmt überein",partial:"teilweise übereinstimmend",different:"abweichend",missing:"fehlt in Wikidata",unverified:"Betreiber nicht eindeutig über Wikidata-ID zuordenbar"};
    return {label: "Betreiber", osm: osmTagValues(records, ["operator", "operator:wikidata"]),
      wikidata: operators, status: operatorStatus, labelResult: statusLabels[operatorStatus]};
  }

  function osmRelationFactRow(records, facts) {
    const ids = facts.osmRelationIds || [];
    if (!ids.length && facts.osmWayIds?.length) return null;
    const osm = records.filter(record => record.object_type === "relation")
      .map(record => ({label: String(record.osm_id), objectType: "relation", objectId: String(record.osm_id)}));
    const matches = ids.filter(id => osm.some(o => o.objectId === id));
    return {label: "OSM-Relation", osm,
      wikidata: ids.map(id => ({label: id, objectType: "relation", objectId: id})),
      status:!ids.length ? "missing" : !osm.length ? "unverified" : matches.length === ids.length ? "exact" : matches.length ? "partial" : "different",
      labelResult:!ids.length ? "OSM-Verknüpfung fehlt in Wikidata" : !osm.length ? "OSM-Objekttyp im Build nicht vorhanden" : matches.length === ids.length ? "stimmt überein" : matches.length ? "teilweise übereinstimmend" : "anderes OSM-Objekt verlinkt"};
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

  function tributarySideCorrection(receiver, facts) {
    const bank = receiver?.bank;
    const receiverId = entityId(receiver?.wikidata_id);
    const mouths = facts?.mouths || [];
    const sides = facts?.tributarySides || [];
    if (!["left", "right"].includes(bank) || !receiverId ||
        mouths.length !== 1 || mouths[0].qid !== receiverId ||
        !sides.length || !sides.every(({side}) =>
          side === (bank === "left" ? "right" : "left"))) {
      return null;
    }
    return bank;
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

  function missingWaterwayStatements(entity) {
    return [
      ["P31", "Typ"],
      ["P17", "Staat"],
      ["P403", "Mündungsgewässer"]
    ].filter(([property]) => !(entity.claims?.[property] || []).some((statement) => {
      if (statement.rank === "deprecated") {
        return false;
      }
      const snak = statement.mainsnak;
      return snak?.snaktype === "novalue" || snak?.snaktype === "somevalue" ||
        Boolean(entityId(snak?.datavalue?.value));
    })).map(([property, label]) => ({ property, label }));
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
      missingWaterwayStatements: missingWaterwayStatements(entity),
      wikipedia,
      commons,
      facts: {
        lengths: quantityClaims(entity, "P2043"),
        serviceDates: timeClaims(entity, "P729"),
        inceptionDates: timeClaims(entity, "P571"),
        elevations: measurementClaims(entity, "P2044", elevationUnits, "metres"),
        sourceElevations: endpointElevations(entity, "P885"),
        mouthElevations: endpointElevations(entity, "P403"),
        discharges: bestStatements(entity, "P2225").flatMap(statement => {
          const qualified = (property, parse) => parse({
            claims: {[property]: (statement.qualifiers?.[property] || []).map(mainsnak => ({mainsnak}))}
          }, property);
          const dates = property => qualified(property, timeClaims).map(value => value.label);
          return measurementClaims({claims: {P2225: [statement]}}, "P2225",
            {Q794261: 1, Q5196162: .3048 ** 3, Q61996348: .001}, "cubicMetresPerSecond")
            .map(value => ({...value, places: qualified("P276", itemFacts),
              dates: dates("P585"), starts: dates("P580"), ends: dates("P582")}));
        }),
        operators: itemFacts(entity, "P137"),
        heritageDesignations: itemFacts(entity, "P1435"),
        osmRelationIds: osmIdClaims(entity, "P402"),
        osmWayIds: osmIdClaims(entity, "P10689"),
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
        otherImages: Object.keys(entity.claims || {})
          .filter(property => !["P18", "P5252", "P4291", "P4640"].includes(property))
          .flatMap(property => imageClaims({
            claims: { [property]: entity.claims[property].filter(statement =>
              statement.mainsnak?.datatype === "commonsMedia" &&
              /\.(?:jpe?g|png|gif|webp|svg|tiff?|bmp|avif)$/i.test(statement.mainsnak?.datavalue?.value || "")
            ) }
          }, languages, property)),
        panoramaImages: ["P4291", "P4640"].flatMap(property => imageClaims(entity, languages, property)),
        waterbodyIds: stringClaims(entity, "P3866"),
        idvtIds: stringClaims(entity, "P12163"),
        dibavodIds: stringClaims(entity, "P7227"),
        drainageCodes: stringClaims(entity, "P1183"),
        residenceTimes: bestStatements(entity, "P3020").flatMap(statement => {
          const value = statement.mainsnak.datavalue.value;
          const amount = Number(value?.amount);
          return Number.isFinite(amount) ? [{amount, unitQid:entityId(value.unit), resolution:quantityResolution(value.amount)}] : [];
        }),
        depths: measurementClaims(entity, "P4511", {Q11573:1,Q828224:1000,Q3710:.3048}, "metres"),
        perimeters: quantityClaims(entity, "P2547"),
        administrativeEntities: itemFacts(entity, "P131")
      }
    };
  }

  function relatedEntityIds(data) {
    return Array.from(new Set([
      ...(data.facts?.sources || []).map((item) => item.qid),
      ...(data.facts?.mouths || []).map((item) => item.qid),
      ...(data.facts?.discharges || []).flatMap(value => value.places.map(place => place.qid)),
      ...(data.facts?.administrativeEntities || []).map((item) => item.qid),
      ...(data.facts?.operators || []).map((item) => item.qid),
      ...(data.facts?.heritageDesignations || []).map((item) => item.qid)
    ])).slice(0, 50);
  }

  function operatorUrl(entity, qid, languages) {
    // Prefer browser languages, then English; no unrelated-language fallback.
    for (const language of Array.from(new Set([...(languages || []).flatMap(l => {
      const code = String(l).toLowerCase().replace(/_/g, "-");
      return /^[a-z][a-z0-9-]*$/.test(code) ? [code, code.split("-")[0]] : [];
    }), "en"]))) {
      const link = entity?.sitelinks?.[`${language}wiki`];
      if (typeof link?.title !== "string" || !link.title.trim()) continue;
      return `https://${language}.wikipedia.org/wiki/${encodeURIComponent(link.title.replace(/ /g, "_"))}`;
    }
    return `https://www.wikidata.org/wiki/${qid}`;
  }

  function applyRelatedEntities(data, payload, languages, operatorLanguages = languages) {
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
        discharges: (data.facts.discharges || []).map(value => ({...value, places: labelItems(value.places)})),
        administrativeEntities: labelItems(
          data.facts.administrativeEntities
        ),
        operators: labelItems(data.facts.operators || []).map(item => ({...item,
          url: operatorUrl(payload.entities?.[item.qid], item.qid, operatorLanguages)})),
        heritageDesignations: labelItems(data.facts.heritageDesignations || []),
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

  function commonsFilename(value) {
    if (typeof value !== "string") {
      return null;
    }
    let reference = value.trim();
    if (/^https?:\/\//i.test(reference)) {
      try {
        const url = new URL(reference);
        if (url.host === "commons.wikimedia.org") {
          reference = url.pathname === "/w/index.php"
            ? url.searchParams.get("title") || ""
            : decodeURIComponent(url.pathname.match(/^\/wiki\/(.+)$/)?.[1] || "");
          reference = reference.replace(/^Special:(?:FilePath|Redirect\/file)\//i, "File:");
        } else if (url.host === "upload.wikimedia.org") {
          const filename = url.pathname.match(
            /^\/wikipedia\/commons\/(?:thumb\/)?[a-f0-9]\/[a-f0-9]{2}\/([^/]+)(?:\/[^/]+)?$/
          )?.[1];
          reference = filename ? "File:" + decodeURIComponent(filename) : "";
        } else {
          return null;
        }
      } catch {
        return null;
      }
    }
    const filename = reference.match(/^(?:File|Image|Datei):(.+)$/i)?.[1]
      .replace(/_/g, " ").trim();
    return filename && !/[/\\#<>[\]{}|\p{Cc}]/u.test(filename) ? filename : null;
  }

  function osmImageCandidates(tagSets) {
    const files = new Map();
    for (const tags of tagSets) {
      for (const key of ["image", "wikimedia_commons"]) {
        const filename = commonsFilename(tags?.[key]);
        if (filename) {
          const normalised = normalisedFilename(filename);
          if (!files.has(normalised)) {
            files.set(normalised, filename);
          }
        }
      }
    }
    return [...files.values()];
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
        originalUrl: imageInfo.url || imageInfo.thumburl,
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

  function galleryCandidateGroups(facts, latitude, osmImages = [], date = new Date()) {
    const excluded = new Set((facts?.panoramaImages || []).map(image =>
      normalisedFilename(image.filename)));
    const seen = new Set(excluded);
    return [
      ...imageCandidateGroups(facts, latitude, date),
      facts?.winterImages || [],
      facts?.otherImages || [],
      osmImages
    ].map(group => group.map(imageCandidate).filter(image => {
      const key = normalisedFilename(image.filename);
      if (!key || seen.has(key)) return false;
      seen.add(key);
      return true;
    })).filter(group => group.length);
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
    const cache = new Map(), receivers = new Map();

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
              "labels|claims|info|sitelinks/urls"
            ));
            for (const mouth of data.facts.mouths) {
              const entity = payload.entities?.[mouth.qid];
              if (entity && !Object.hasOwn(entity, "missing") && !receivers.has(mouth.qid)) {
                receivers.set(mouth.qid, Promise.resolve(entity));
              }
            }
            return applyRelatedEntities(data, payload, languages, options.browserLanguages || languages);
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

    async function loadDrainage(qid, mouths, isCurrent = () => true) {
      const visited = new Set([qid]);
      const chain = [];
      let candidates = mouths;
      while (chain.length < 20 && candidates.length === 1 && isCurrent()) {
        const {qid: receiver, label} = candidates[0];
        if (!/^Q[1-9]\d*$/.test(receiver) || visited.has(receiver)) break;
        visited.add(receiver);
        const item = {qid: receiver, label, url: `https://www.wikidata.org/wiki/${receiver}`};
        chain.push(item);
        if (!receivers.has(receiver)) {
          const request = requestJson(requestUrl([receiver], "labels|claims|sitelinks/urls"))
            .then(payload => {
              const entity = payload.entities?.[receiver];
              if (!entity || Object.hasOwn(entity, "missing")) throw new Error("Unbekanntes Mündungsgewässer");
              return entity;
            })
            .catch(error => { receivers.delete(receiver); throw error; });
          receivers.set(receiver, request);
        }
        try {
          const entity = await receivers.get(receiver);
          item.label = preferredLabel(entity, languages, receiver);
          item.url = operatorUrl(entity, receiver, languages);
          candidates = itemFacts(entity, "P403");
        } catch {
          break;
        }
      }
      return chain;
    }

    return { load, loadDrainage, languages };
  }

  root.FLUSSDIAGRAMME_METADATA = {
    waterbodyFactRows,
    operatorFactRow,
    osmRelationFactRow,
    mergeMeasurements,
    riverElevations,
    formatCalculatedKilometres,
    parseOsmMeasurement,
    compareMeasurements,
    compareAdministrativeEntities,
    compareCounts,
    compareEntityIds,
    compareLength,
    compareNames,
    compareTributarySide,
    tributarySideCorrection,
    compareWaterbodyIds,
    choosePreferredImage,
    imageCandidateGroups,
    galleryCandidateGroups,
    createClient,
    createCommonsClient,
    normaliseCommonsImage,
    normaliseCommonsImages,
    normaliseEntity,
    osmImageCandidates,
    osmNames,
    osmWaterbodyIds,
    preferredLanguages
  };
}(typeof window === "undefined" ? globalThis : window));
