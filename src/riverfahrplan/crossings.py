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


def find_crossings_python(dataset, path, distances, main_way_ids):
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


def find_crossings(dataset, path, distances, main_way_ids, *, backend="python", rust_command=None):
    """Select a crossing implementation; Python remains the production default."""
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown crossings backend: {backend}")
    if backend == "python":
        return find_crossings_python(dataset, path, distances, main_way_ids)
    from .graph_rust import _run

    segments = [{"nodes": [a, b], "start_distance_m": distances[a],
                 "length_m": abs(GEOD.inv(dataset.nodes[a].lon, dataset.nodes[a].lat,
                                           dataset.nodes[b].lon, dataset.nodes[b].lat)[2])}
                for a, b in zip(path, path[1:]) if a in dataset.nodes and b in dataset.nodes]
    request = {"schema_version": 14, "main_way_ids": list(main_way_ids), "segments": segments,
               "nodes": [{"id": n.osm_id, "lon": n.lon, "lat": n.lat} for n in dataset.nodes.values()],
               "ways": [{"id": w.osm_id, "nodes": w.node_ids, "tags": w.tags,
                         "tunnel_normalized": w.tags.get("tunnel", "").strip().lower()}
                        for w in dataset.ways.values()]}
    positions = {w.osm_id: i for i, w in enumerate(dataset.ways.values())}

    def decode(value):
        if (type(value) is not dict or set(value) != {"schema_version", "events"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["events"]) is not list):
            raise ValueError("invalid crossings schema")
        events, previous = [], -1
        for item in value["events"]:
            if (type(item) is not dict or set(item) != {"osm_id", "km", "kind", "label"}
                    or type(item["osm_id"]) is not int or item["osm_id"] not in positions
                    or positions[item["osm_id"]] <= previous or item["osm_id"] in main_way_ids
                    or type(item["km"]) not in (float, int) or not math.isfinite(item["km"])
                    or item["km"] != round(item["km"], 5)
                    or type(item["kind"]) is not str or item["kind"] not in {"bridge", "aqueduct"}
                    or type(item["label"]) is not str
                    or item["label"] != dataset.ways[item["osm_id"]].tags.get("name", "")):
                raise ValueError("invalid crossing event or order")
            events.append(RiverEvent(None, float(item["km"]), item["kind"], item["label"],
                                     object_type="way", osm_id=item["osm_id"],
                                     match_method="geometric_intersection"))
            previous = positions[item["osm_id"]]
        return events

    actual = _run(rust_command, "--crossings", request, 300, decoder=decode)
    if backend == "compare":
        expected = find_crossings_python(dataset, path, distances, main_way_ids)
        if actual != expected:
            raise ValueError("Rust/Python crossings mismatch: events, order or kilometres")
        return expected
    return actual
