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
    if (!(objectType in objectPrefixes) ||
        !Number.isSafeInteger(objectId) || objectId <= 0) {
      return null;
    }
    return { objectType, objectId };
  }

  function webEditUrl(record) {
    const object = validObject(record);
    if (!object) return null;
    const params = new URLSearchParams({
      [object.objectType]: String(object.objectId)
    });
    return `https://www.openstreetmap.org/edit?${params}`;
  }

  function josmRemoteUrl(record) {
    const object = validObject(record);
    if (!object) return null;
    const params = new URLSearchParams({
      objects: `${objectPrefixes[object.objectType]}${object.objectId}`
    });
    if (object.objectType === "relation") {
      params.set("relation_members", "true");
    }
    return `http://127.0.0.1:8111/load_object?${params}`;
  }

  const api = { validObject, webEditUrl, josmRemoteUrl };
  root.RIVERFAHRPLAN_OSM_EDITOR = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(globalThis);
