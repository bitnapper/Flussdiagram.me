(function (root) {
  "use strict";

  const objectPrefixes = {
    node: "n",
    way: "w",
    relation: "r"
  };

  function validObject(record) {
    const objectType = record?.object_type;
    const objectId = Number(record?.osm_id);
    if (!Object.hasOwn(objectPrefixes, objectType) ||
        !Number.isSafeInteger(objectId) || objectId <= 0) {
      return null;
    }
    return { objectType, objectId };
  }

  function webEditUrl(record, position = null) {
    const object = validObject(record);
    if (!object) return null;
    const params = new URLSearchParams({
      [object.objectType]: String(object.objectId)
    });
    // Supply a view explicitly so the website/editor cannot restore an old map.
    const lat = position?.lat;
    const lon = position?.lon;
    if (Number.isFinite(lat) && Number.isFinite(lon) &&
        lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180) {
      const zoom = Number.isFinite(position.zoom)
        ? Math.min(19, Math.max(13, Math.round(position.zoom))) : 18;
      params.set("lat", lat.toFixed(6));
      params.set("lon", lon.toFixed(6));
      params.set("zoom", String(zoom));
      return `https://www.openstreetmap.org/edit?${params}#map=${zoom}/${lat.toFixed(6)}/${lon.toFixed(6)}`;
    }
    return `https://www.openstreetmap.org/edit?${params}`;
  }

  function josmRemoteUrl(records, { relationMembers = false } = {}) {
    const objects = (Array.isArray(records) ? records : [records])
      .map(validObject)
      .filter(Boolean);
    if (!objects.length) return null;
    const ids = new Set(objects.map(({ objectType, objectId }) =>
      `${objectPrefixes[objectType]}${objectId}`));
    const params = new URLSearchParams({ objects: [...ids].join(",") });
    if (objects.some(({ objectType }) => objectType === "relation")) {
      params.set("relation_members", String(relationMembers));
    }
    return `http://127.0.0.1:8111/load_object?${params}`;
  }

  const api = { validObject, webEditUrl, josmRemoteUrl };
  root.FLUSSDIAGRAMME_OSM_EDITOR = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(globalThis);
