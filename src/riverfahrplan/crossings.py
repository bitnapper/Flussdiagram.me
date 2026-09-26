"""Project grade-separated OSM ways onto the river without joining its graph."""

import math

from .graph import GEOD
from .model import RiverEvent


def _intersection(a, b, c, d):
    lat = math.radians((a.lat + b.lat + c.lat + d.lat) / 4)
    scale = math.cos(lat)
    ax, ay = a.lon * scale, a.lat
    bx, by = b.lon * scale, b.lat
    cx, cy = c.lon * scale, c.lat
    dx, dy = d.lon * scale, d.lat
    rx, ry = bx - ax, by - ay
    sx, sy = dx - cx, dy - cy
    denominator = rx * sy - ry * sx
    if abs(denominator) < 1e-15:
        return None
    t = ((cx - ax) * sy - (cy - ay) * sx) / denominator
    u = ((cx - ax) * ry - (cy - ay) * rx) / denominator
    # Endpoints without a shared node are often topology errors; avoid making
    # them appear to be verified bridges.
    if 1e-7 < t < 1 - 1e-7 and 1e-7 < u < 1 - 1e-7:
        return t
    return None


def find_crossings(dataset, path, distances, main_way_ids):
    """Locate bridge and aqueduct crossings at interpolated river kilometres."""
    events = []
    main_segments = [(a, b) for a, b in zip(path, path[1:])
                     if a in dataset.nodes and b in dataset.nodes]
    for way in dataset.ways.values():
        tunnel = way.tags.get("tunnel", "").strip().lower()
        if (
            way.osm_id in main_way_ids
            or not way.tags.get("bridge")
            or way.tags.get("bridge") == "no"
            or tunnel == "culvert"
        ):
            continue
        kind = "aqueduct" if way.tags.get("waterway") or way.tags.get("bridge") == "aqueduct" else "bridge"
        if kind == "bridge" and not any(key in way.tags for key in ("highway", "railway")):
            continue
        candidates = []
        for a_id, b_id in main_segments:
            a, b = dataset.nodes[a_id], dataset.nodes[b_id]
            for c_id, d_id in zip(way.node_ids, way.node_ids[1:]):
                if {a_id, b_id} & {c_id, d_id}:
                    continue
                c, d = dataset.nodes.get(c_id), dataset.nodes.get(d_id)
                if c is None or d is None:
                    continue
                fraction = _intersection(a, b, c, d)
                if fraction is not None:
                    km = (distances[a_id] + fraction * abs(GEOD.inv(a.lon, a.lat, b.lon, b.lat)[2])) / 1000
                    candidates.append(km)
        # One event per physical crossing; duplicate vertices at a bend should
        # not create repeated event IDs in the SVG.
        for km in sorted(set(round(km, 5) for km in candidates))[:1]:
            events.append(RiverEvent(
                node_id=None, km=km, kind=kind, label=way.tags.get("name", ""),
                object_type="way", osm_id=way.osm_id,
                match_method="geometric_intersection",
            ))
    return events
