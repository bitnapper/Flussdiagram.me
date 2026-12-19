(function (root) {
  "use strict";

  function objectIdentity(record) {
    if (!record) return null;
    const candidates = [
      [record.object_type, record.osm_id],
      ["node", record.node_id],
      ["way", record.way_id],
      ["relation", record.relation_id]
    ];
    for (const [type, value] of candidates) {
      const id = Number(value);
      if (["node", "way", "relation"].includes(type) &&
          Number.isSafeInteger(id) && id > 0) {
        return { type, id };
      }
    }
    return null;
  }

  function mapUrl(zoom, lat, lon, record) {
    const object = objectIdentity(record);
    const path = object ? `${object.type}/${object.id}` : "";
    return `https://www.openstreetmap.org/${path}#map=${Math.round(zoom)}/${lat.toFixed(5)}/${lon.toFixed(5)}`;
  }

  const api = { objectIdentity, mapUrl };
  root.FLUSSDIAGRAMME_OSM_MAP_LINK = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(globalThis);
