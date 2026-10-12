"""Strict native GEOS polygon passage boundary; Python remains the default."""
import ctypes.util
import math
import os
from pathlib import Path

import shapely

from .graph_rust import _run
from .model import RiverPassage


def geos_runtime(library=None):
    """Resolve the installed reference runtime, never construct a Python geometry."""
    if os.name != "posix":
        raise ValueError("native GEOS polygon proof currently requires POSIX")
    if library is not None:
        return os.fspath(library), shapely.geos_capi_version_string
    package = Path(shapely.__file__).resolve().parent
    candidates = [p for directory in (package.parent / "shapely.libs", package / ".dylibs")
                  for p in directory.glob("libgeos_c*") if p.is_file()]
    if len(candidates) == 1:
        return str(candidates[0]), shapely.geos_capi_version_string
    if candidates:
        raise ValueError("ambiguous bundled GEOS C runtime")
    system = ctypes.util.find_library("geos_c")
    if not system:
        raise ValueError("GEOS C runtime not found; use the explicit Python backend")
    return system, shapely.geos_capi_version_string


def polygon_passage(dataset, path, distances, object_type, obj, spatial_index=None, *,
                    backend="python", rust_command=None, geos_library=None):
    from . import passages
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown polygon passages backend: {backend}")
    if object_type not in {"way", "relation"}:
        raise ValueError("invalid polygon object type")

    def reference():
        if object_type == "relation":
            polygon = passages._relation_polygon(dataset, obj)
        else:
            if (len(obj.node_ids) < 4 or obj.node_ids[0] != obj.node_ids[-1]
                    or any(n not in dataset.nodes for n in obj.node_ids)):
                return None
            polygon = passages.Polygon([(dataset.nodes[n].lon, dataset.nodes[n].lat) for n in obj.node_ids])
        return passages._passage_from_polygon(dataset, path, distances, object_type,
                                              obj.osm_id, obj.tags, polygon, spatial_index)

    if backend == "python":
        return reference()
    library, version = geos_runtime(geos_library)
    target = {"object_type": object_type, "osm_id": obj.osm_id, "tags": obj.tags,
              "node_ids": obj.node_ids if object_type == "way" else [],
              "members": [{"object_type": m.get("type"),
                           "reference": (int(m["ref"]) if m.get("ref") is not None else None),
                           "role": m.get("role")}
                          for m in obj.members] if object_type == "relation" else []}
    request = {"schema_version": 18, "geos_library": library, "geos_version": version,
               "nodes": [{"id": n.osm_id, "lon": n.lon, "lat": n.lat} for n in dataset.nodes.values()],
               "ways": [{"id": w.osm_id, "nodes": w.node_ids} for w in dataset.ways.values()],
               "path": [{"id": n, "distance_m": distances[n]} for n in path], "target": target}
    fields = {"object_type", "osm_id", "kind", "label", "downstream_node_id", "upstream_node_id",
              "downstream_km", "upstream_km", "match_method", "matched_node_ids"}
    downstream = {a for a, b in zip(path, path[1:]) if a in dataset.nodes and b in dataset.nodes}
    upstream = {b for a, b in zip(path, path[1:]) if a in dataset.nodes and b in dataset.nodes}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "geos_version", "passage"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["geos_version"]) is not str or value["geos_version"] != version):
            raise ValueError("invalid polygon passage schema or runtime version")
        p = value["passage"]
        if p is None:
            return None
        if (type(p) is not dict or set(p) != fields
                or type(p["object_type"]) is not str or p["object_type"] != object_type
                or type(p["osm_id"]) is not int or p["osm_id"] != obj.osm_id
                or type(p["kind"]) is not str or p["kind"] != (obj.tags.get("water") or "water")
                or p["label"] != obj.tags.get("name")
                or (p["label"] is not None and type(p["label"]) is not str)
                or type(p["downstream_node_id"]) is not int or p["downstream_node_id"] not in downstream
                or type(p["upstream_node_id"]) is not int or p["upstream_node_id"] not in upstream
                or any(type(p[k]) not in (int, float) or not math.isfinite(p[k])
                       for k in ("downstream_km", "upstream_km"))
                or p["downstream_km"] > p["upstream_km"]
                or p["match_method"] != "polygon_intersection"
                or type(p["matched_node_ids"]) is not list
                or any(type(n) is not int or n not in dataset.nodes for n in p["matched_node_ids"])):
            raise ValueError("invalid polygon passage identity, range or provenance")
        remaining = iter(path)
        if any(not any(candidate == node for candidate in remaining) for node in p["matched_node_ids"]):
            raise ValueError("invalid polygon passage matched-node order")
        return RiverPassage(**p)

    actual = _run(rust_command, "--polygon-passages", request, 300, decoder=decode)
    if backend == "compare":
        expected = reference()
        if actual != expected:
            raise ValueError("Rust/Python polygon passages mismatch: geometry, range or provenance")
        return expected
    return actual
