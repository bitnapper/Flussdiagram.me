"""Passage detection and the projection of related linear infrastructure."""

import math

from shapely.geometry import LineString, Point, Polygon, box
from shapely.strtree import STRtree

from .areas import _relation_polygon

from .model import RiverEvent, RiverPassage
from .graph import GEOD
from .crossings import _intersection
from .structure_relations import structure_event_kind, event_kind_from_rules, WAY_EVENT_RULES
from .water_features import is_flowing_water_area, water_area_event_kind


def split_area_passages(passages):
    """Reuse proven polygon intersections for point-like area events."""
    waters, events = [], []
    for passage in passages:
        kind = water_area_event_kind(passage.kind)
        if kind is None:
            waters.append(passage)
            continue
        events.append(RiverEvent(None, (passage.downstream_km + passage.upstream_km) / 2,
            kind, passage.label or '', object_type=passage.object_type, osm_id=passage.osm_id,
            match_method=passage.match_method, matched_node_ids=list(passage.matched_node_ids),
            matched_km_range=[passage.downstream_km, passage.upstream_km]))
    return waters, events


def _way_point_event(tags):
    """Return infrastructure Ways that reduce to one main-stem event."""
    kind = event_kind_from_rules(tags, WAY_EVENT_RULES)
    return (kind, tags.get("name", "")) if kind else None


def _is_water_area(tags):
    is_area = tags.get("natural") == "water" or bool(tags.get("water"))
    return is_area and not is_flowing_water_area(tags)


def _main_hits(node_ids, main_index):
    return sorted(
        {node_id for node_id in node_ids if node_id in main_index},
        key=main_index.get,
    )


def _distance_squared(dataset, first_node_id, second_node_id):
    first = dataset.nodes[first_node_id]
    second = dataset.nodes[second_node_id]
    longitude_scale = math.cos(math.radians((first.lat + second.lat) / 2))
    return (
        ((first.lon - second.lon) * longitude_scale) ** 2
        + (first.lat - second.lat) ** 2
    )


def _passage_boundary_way_ids(dataset, passage):
    if passage.object_type == "way":
        return {passage.osm_id}
    relation = dataset.relations.get(passage.osm_id)
    if relation is None:
        return set()
    return {
        int(member["ref"])
        for member in relation.members
        if member.get("type") == "way" and member.get("ref") is not None
    }


def _dam_waterbody_boundary_match(dataset, way, passages, mouth_node_id=None):
    candidates = []
    for passage in passages:
        # Entering a receiving lake does not prove that its remote dam lies on
        # this watercourse. Direct intersections are handled before this fallback.
        if passage.downstream_node_id == mouth_node_id:
            continue
        boundary_way_ids = _passage_boundary_way_ids(dataset, passage)
        boundary_nodes = {
            node_id
            for way_id in boundary_way_ids
            if way_id in dataset.ways
            for node_id in dataset.ways[way_id].node_ids
        }
        shared_nodes = sorted(set(way.node_ids) & boundary_nodes)
        if not shared_nodes:
            continue
        downstream_distance = min(
            _distance_squared(dataset, node_id, passage.downstream_node_id)
            for node_id in shared_nodes
        )
        upstream_distance = min(
            _distance_squared(dataset, node_id, passage.upstream_node_id)
            for node_id in shared_nodes
        )
        if downstream_distance <= upstream_distance:
            boundary_km = passage.downstream_km
            boundary_distance = downstream_distance
        else:
            boundary_km = passage.upstream_km
            boundary_distance = upstream_distance
        candidates.append(
            (boundary_distance, passage, boundary_km, shared_nodes)
        )
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda item: (
            item[0],
            item[1].upstream_km - item[1].downstream_km,
            item[1].object_type,
            item[1].osm_id,
        ),
    )[1:]


def project_way_events_python(dataset, path, distances, node_events, passages):
    """Reduce a linear/area-shaped dam or weir to one main-stem event."""
    main_index = {node_id: index for index, node_id in enumerate(path)}
    projected = []
    for way in dataset.ways.values():
        semantic = _way_point_event(way.tags)
        if semantic is None:
            continue
        kind, label = semantic
        hits = _main_hits(way.node_ids, main_index)
        if not hits:
            boundary_match = (
                _dam_waterbody_boundary_match(dataset, way, passages, path[0] if path else None)
                if kind == "dam"
                else None
            )
            if boundary_match is None:
                continue
            passage, boundary_km, boundary_nodes = boundary_match
            projected.append(
                RiverEvent(
                    node_id=None,
                    km=boundary_km,
                    kind=kind,
                    label=label,
                    object_type="way",
                    osm_id=way.osm_id,
                    match_method="waterbody_boundary",
                    matched_node_ids=boundary_nodes,
                    matched_km_range=[boundary_km, boundary_km],
                    boundary_object_type=passage.object_type,
                    boundary_osm_id=passage.osm_id,
                )
            )
            continue
        if any(
            node_id in node_events and node_events[node_id].kind == kind
            for node_id in hits
        ):
            continue
        km_values = [distances[node_id] / 1000 for node_id in hits]
        downstream_km = min(km_values)
        upstream_km = max(km_values)
        projected.append(
            RiverEvent(
                node_id=None,
                km=(downstream_km + upstream_km) / 2,
                kind=kind,
                label=label,
                object_type="way",
                osm_id=way.osm_id,
                match_method="shared_main_nodes",
                matched_node_ids=hits,
                matched_km_range=[downstream_km, upstream_km],
            )
        )
    relation_events = project_structure_relation_events_python(
        dataset, path, distances, node_events
    )
    if relation_events:
        represented_way_ids = {
            int(member["ref"])
            for event in relation_events
            for member in dataset.relations[event.osm_id].members
            if member.get("type") == "way" and member.get("ref") is not None
        }
        projected = [
            event for event in projected if event.osm_id not in represented_way_ids
        ]
    return [*projected, *relation_events]


def project_structure_relation_events_python(dataset, path, distances, node_events):
    """Collapse all members of a water-control structure into one crossing."""
    main_index = {node_id: index for index, node_id in enumerate(path)}
    main_segments = [
        (a_id, b_id, dataset.nodes[a_id], dataset.nodes[b_id])
        for a_id, b_id in zip(path, path[1:])
        if a_id in dataset.nodes and b_id in dataset.nodes
    ]
    projected = []
    for relation in dataset.relations.values():
        kind = structure_event_kind(relation.tags)
        if kind is None:
            continue
        member_ways = [
            dataset.ways[int(member["ref"])]
            for member in relation.members
            if member.get("type") == "way"
            and member.get("ref") is not None
            and int(member["ref"]) in dataset.ways
        ]
        hits = _main_hits(
            [
                node_id
                for way in member_ways
                for node_id in way.node_ids
            ] + [
                int(member["ref"])
                for member in relation.members
                if member.get("type") == "node" and member.get("ref") is not None
            ],
            main_index,
        )
        # An already mapped main-path node describes the same structure.
        if any(
            node_id in node_events and node_events[node_id].kind == kind
            for node_id in hits
        ):
            continue
        km_values = [distances[node_id] / 1000 for node_id in hits]
        for way in member_ways:
            for c_id, d_id in zip(way.node_ids, way.node_ids[1:]):
                c, d = dataset.nodes.get(c_id), dataset.nodes.get(d_id)
                if c is None or d is None:
                    continue
                for a_id, b_id, a, b in main_segments:
                    if (
                        max(a.lon, b.lon) < min(c.lon, d.lon)
                        or min(a.lon, b.lon) > max(c.lon, d.lon)
                        or max(a.lat, b.lat) < min(c.lat, d.lat)
                        or min(a.lat, b.lat) > max(c.lat, d.lat)
                    ):
                        continue
                    if {a_id, b_id} & {c_id, d_id}:
                        continue
                    fraction = _intersection(a, b, c, d)
                    if fraction is not None:
                        length_m = abs(GEOD.inv(a.lon, a.lat, b.lon, b.lat)[2])
                        km_values.append((distances[a_id] + fraction * length_m) / 1000)
        if not km_values:
            continue
        lower, upper = min(km_values), max(km_values)
        projected.append(RiverEvent(
            node_id=None,
            km=(lower + upper) / 2,
            kind=kind,
            label=relation.tags.get("name", ""),
            object_type="relation",
            osm_id=relation.osm_id,
            match_method="shared_main_nodes" if hits else "geometric_intersection",
            matched_node_ids=hits,
            matched_km_range=[lower, upper],
        ))
    return projected


def _passage_from_hits(
    object_type,
    osm_id,
    tags,
    hits,
    distances,
    kind=None,
    match_method="shared_main_nodes",
):
    if len(hits) < 2:
        return None
    by_km = sorted(hits, key=lambda node_id: distances[node_id])
    downstream_node_id = by_km[0]
    upstream_node_id = by_km[-1]
    downstream_km = distances[downstream_node_id] / 1000
    upstream_km = distances[upstream_node_id] / 1000
    if upstream_km <= downstream_km:
        return None
    return RiverPassage(
        object_type=object_type,
        osm_id=osm_id,
        kind=kind or tags.get("water") or "water",
        label=tags.get("name"),
        downstream_node_id=downstream_node_id,
        upstream_node_id=upstream_node_id,
        downstream_km=downstream_km,
        upstream_km=upstream_km,
        match_method=match_method,
        matched_node_ids=by_km,
    )


class _MainPathSpatialIndex:
    """Lazy, per-watercourse candidate indexes; exact tests stay unchanged."""

    def __init__(self, dataset, path):
        self.dataset = dataset
        self.path = path
        self._points = None
        self._segments = None

    def nodes_in(self, bounds):
        if self._points is None:
            self._node_ids = [node_id for node_id in self.path if node_id in self.dataset.nodes]
            self._points = STRtree([
                Point(self.dataset.nodes[node_id].lon, self.dataset.nodes[node_id].lat)
                for node_id in self._node_ids
            ])
        return [self._node_ids[int(position)]
                for position in sorted(self._points.query(box(*bounds)))]

    def segments_in(self, bounds):
        if self._segments is None:
            self._segment_ids = [(a, b) for a, b in zip(self.path, self.path[1:])
                                 if a in self.dataset.nodes and b in self.dataset.nodes]
            self._segments = STRtree([
                LineString([(self.dataset.nodes[a].lon, self.dataset.nodes[a].lat),
                            (self.dataset.nodes[b].lon, self.dataset.nodes[b].lat)])
                for a, b in self._segment_ids
            ])
        return [self._segment_ids[int(position)]
                for position in sorted(self._segments.query(box(*bounds)))]


def _passage_from_polygon(dataset, path, distances, object_type, osm_id, tags,
                          polygon, spatial_index=None):
    """Detect a water area crossed between river vertices without shared nodes."""
    if polygon is None or polygon.is_empty or not polygon.is_valid:
        return None
    min_lon, min_lat, max_lon, max_lat = polygon.bounds
    segments = []
    candidates = (spatial_index.segments_in(polygon.bounds) if spatial_index
                  else zip(path, path[1:]))
    for downstream_id, upstream_id in candidates:
        if downstream_id not in dataset.nodes or upstream_id not in dataset.nodes:
            continue
        downstream = dataset.nodes[downstream_id]
        upstream = dataset.nodes[upstream_id]
        if (max(downstream.lon, upstream.lon) < min_lon
                or min(downstream.lon, upstream.lon) > max_lon
                or max(downstream.lat, upstream.lat) < min_lat
                or min(downstream.lat, upstream.lat) > max_lat):
            continue
        line = LineString([(downstream.lon, downstream.lat),
                           (upstream.lon, upstream.lat)])
        if not line.length:
            continue
        interior = line.intersection(polygon).difference(polygon.boundary)
        pieces = ([interior] if interior.geom_type == "LineString" else
                  list(interior.geoms) if hasattr(interior, "geoms") else [])
        for piece in pieces:
            if piece.geom_type != "LineString" or piece.length <= 0:
                continue
            fractions = [line.project(Point(endpoint)) / line.length
                         for endpoint in (piece.coords[0], piece.coords[-1])]
            start_km, end_km = sorted(
                (distances[downstream_id] + fraction *
                 (distances[upstream_id] - distances[downstream_id])) / 1000
                for fraction in fractions
            )
            segments.append((start_km, end_km, downstream_id, upstream_id))
    if not segments:
        return None
    start = min(segments, key=lambda item: item[0])
    end = max(segments, key=lambda item: item[1])
    return RiverPassage(
        object_type=object_type, osm_id=osm_id,
        kind=tags.get("water") or "water", label=tags.get("name"),
        downstream_node_id=start[2], upstream_node_id=end[3],
        downstream_km=start[0], upstream_km=end[1],
        match_method="polygon_intersection",
        matched_node_ids=[node_id for node_id in (
                              spatial_index.nodes_in(polygon.bounds) if spatial_index else path)
                          if node_id in dataset.nodes
                          and min_lon <= dataset.nodes[node_id].lon <= max_lon
                          and min_lat <= dataset.nodes[node_id].lat <= max_lat
                          and polygon.covers(Point(
                              dataset.nodes[node_id].lon, dataset.nodes[node_id].lat))],
    )


def _point_in_closed_way(dataset, node_id, way, *, validated=False):
    if not validated and (
        len(way.node_ids) < 4
        or way.node_ids[0] != way.node_ids[-1]
        or node_id not in dataset.nodes
        or any(item not in dataset.nodes for item in way.node_ids)
    ):
        return False
    point = dataset.nodes[node_id]
    inside = False
    for first_id, second_id in zip(way.node_ids, way.node_ids[1:]):
        first = dataset.nodes[first_id]
        second = dataset.nodes[second_id]
        crosses_latitude = (first.lat > point.lat) != (second.lat > point.lat)
        if not crosses_latitude:
            continue
        crossing_lon = (
            (second.lon - first.lon)
            * (point.lat - first.lat)
            / (second.lat - first.lat)
            + first.lon
        )
        if point.lon < crossing_lon:
            inside = not inside
    return inside


def _closed_way_bounds(dataset, way):
    """Return a closed boundary's bounds, or None when containment is impossible."""
    if (len(way.node_ids) < 4 or way.node_ids[0] != way.node_ids[-1]
            or any(node_id not in dataset.nodes for node_id in way.node_ids)):
        return None
    nodes = [dataset.nodes[node_id] for node_id in way.node_ids]
    return (min(node.lon for node in nodes), min(node.lat for node in nodes),
            max(node.lon for node in nodes), max(node.lat for node in nodes))


def _bounds_contain(bounds, node):
    return (bounds[0] <= node.lon <= bounds[2]
            and bounds[1] <= node.lat <= bounds[3])


def _water_area_main_hits(dataset, path, main_index, outer_ways, inner_ways=(),
                          spatial_index=None):
    boundary_hits = {
        node_id
        for way in (*outer_ways, *inner_ways)
        for node_id in way.node_ids
        if node_id in main_index
    }
    outer_bounds = [(way, bounds) for way in outer_ways
                    if (bounds := _closed_way_bounds(dataset, way)) is not None]
    inner_bounds = [(way, bounds) for way in inner_ways
                    if (bounds := _closed_way_bounds(dataset, way)) is not None]
    candidates = path
    if spatial_index is not None:
        candidates = {node_id for _, bounds in outer_bounds
                      for node_id in spatial_index.nodes_in(bounds)}
    contained_hits = {
        node_id
        for node_id in candidates
        if node_id in dataset.nodes
        if any(
            _bounds_contain(bounds, dataset.nodes[node_id])
            and _point_in_closed_way(dataset, node_id, way, validated=True)
            for way, bounds in outer_bounds
        )
        and not any(
            _bounds_contain(bounds, dataset.nodes[node_id])
            and _point_in_closed_way(dataset, node_id, way, validated=True)
            for way, bounds in inner_bounds
        )
    }
    hits = sorted(boundary_hits | contained_hits, key=main_index.get)
    return hits, bool(contained_hits - boundary_hits)


class WaterAreaCandidates:
    """Prepare cheap area envelopes once for repeated side-route checks.

    Exact polygon, hole and intersection checks remain in find_passages.
    Missing geometry is kept conservatively; relation members stay suppressed
    even when their enclosing relation is outside the queried route.
    """

    def __init__(self, dataset):
        self.dataset = dataset
        self.member_way_ids = set()
        self.relations = []
        self.ways = []
        for relation in dataset.relations.values():
            if relation.tags.get("type") != "multipolygon" or not _is_water_area(relation.tags):
                continue
            ids = {int(m["ref"]) for m in relation.members
                   if m.get("type") == "way" and m.get("ref") is not None}
            self.member_way_ids.update(ids)
            nodes = [n for wid in ids if wid in dataset.ways
                     for n in dataset.ways[wid].node_ids]
            self.relations.append((relation, self._bounds(nodes)))
        for way in dataset.ways.values():
            if way.tags.get("waterway") == "rapids" or (
                way.osm_id not in self.member_way_ids
                and len(way.node_ids) >= 4 and way.node_ids[0] == way.node_ids[-1]
                and _is_water_area(way.tags)
            ):
                self.ways.append((way, self._bounds(way.node_ids)))

    def _bounds(self, node_ids):
        nodes = [self.dataset.nodes[n] for n in node_ids if n in self.dataset.nodes]
        if not nodes:
            return None
        return (min(n.lon for n in nodes), min(n.lat for n in nodes),
                max(n.lon for n in nodes), max(n.lat for n in nodes))

    def for_path(self, path):
        bounds = self._bounds(path)

        def overlaps(other):
            return bounds is None or other is None or (
                other[0] <= bounds[2] and other[2] >= bounds[0]
                and other[1] <= bounds[3] and other[3] >= bounds[1]
            )

        return ([obj for obj, bbox in self.relations if overlaps(bbox)],
                [obj for obj, bbox in self.ways if overlaps(bbox)],
                self.member_way_ids)


def find_passages_python(dataset, path, distances, source_waterbody, *, candidates=None,
                         polygons_backend="python", rust_command=None):
    """Find water areas containing the stem and matched linear features."""
    main_index = {node_id: index for index, node_id in enumerate(path)}
    source_identity = (
        (source_waterbody.object_type, source_waterbody.osm_id)
        if source_waterbody is not None
        else None
    )
    passages = []
    spatial_index = _MainPathSpatialIndex(dataset, path)
    relations, ways, members = (candidates if candidates is not None else
                                (dataset.relations.values(), dataset.ways.values(), ()))
    relation_member_way_ids = set(members)

    for relation in relations:
        if relation.tags.get("type") != "multipolygon" or not _is_water_area(
            relation.tags
        ):
            continue
        member_way_ids = {
            int(member["ref"])
            for member in relation.members
            if member.get("type") == "way" and member.get("ref") is not None
        }
        outer_ways = tuple(
            dataset.ways[int(member["ref"])]
            for member in relation.members
            if member.get("type") == "way"
            and member.get("ref") is not None
            and member.get("role") != "inner"
            and int(member["ref"]) in dataset.ways
        )
        inner_ways = tuple(
            dataset.ways[int(member["ref"])]
            for member in relation.members
            if member.get("type") == "way"
            and member.get("ref") is not None
            and member.get("role") == "inner"
            and int(member["ref"]) in dataset.ways
        )
        hits, used_containment = _water_area_main_hits(
            dataset,
            path,
            main_index,
            outer_ways,
            inner_ways,
            spatial_index,
        )
        passage = _passage_from_hits(
            "relation",
            relation.osm_id,
            relation.tags,
            hits,
            distances,
            match_method=(
                "contained_main_nodes" if used_containment else "shared_main_nodes"
            ),
        )
        if passage is None:
            from .passage_polygons import polygon_passage
            passage = polygon_passage(dataset, path, distances, "relation", relation, spatial_index,
                                      backend=polygons_backend, rust_command=rust_command)
        relation_member_way_ids.update(member_way_ids)
        if passage is not None and ("relation", relation.osm_id) != source_identity:
            passages.append(passage)

    for way in ways:
        tags = way.tags
        is_rapids = tags.get("waterway") == "rapids"
        is_area = (
            way.osm_id not in relation_member_way_ids
            and len(way.node_ids) >= 4
            and way.node_ids[0] == way.node_ids[-1]
            and _is_water_area(tags)
        )
        if not is_rapids and not is_area:
            continue
        hits, used_containment = _water_area_main_hits(
            dataset,
            path,
            main_index,
            (way,),
            spatial_index=spatial_index,
        ) if is_area else (_main_hits(way.node_ids, main_index), False)
        passage = _passage_from_hits(
            "way",
            way.osm_id,
            tags,
            hits,
            distances,
            kind="rapids" if is_rapids else None,
            match_method=(
                "contained_main_nodes" if used_containment else "shared_main_nodes"
            ),
        )
        if passage is None and is_area:
            if all(node_id in dataset.nodes for node_id in way.node_ids):
                from .passage_polygons import polygon_passage
                passage = polygon_passage(dataset, path, distances, "way", way, spatial_index,
                                          backend=polygons_backend, rust_command=rust_command)
        if passage is not None and ("way", way.osm_id) != source_identity:
            passages.append(passage)

    return sorted(
        passages,
        key=lambda passage: (
            passage.downstream_km,
            -passage.upstream_km,
            passage.object_type,
            passage.osm_id,
        ),
    )


def find_passages(dataset, path, distances, source_waterbody, *, candidates=None,
                  backend="python", polygons_backend="python", rust_command=None):
    from .passage_nodes import find_passages as find_native
    return find_native(dataset, path, distances, source_waterbody, candidates=candidates,
                       backend=backend, polygons_backend=polygons_backend, rust_command=rust_command)


def snap_dams_to_passage_boundaries_python(events, passages):
    """Place a dam on the downstream boundary of the waterbody it closes.

    A dam Way may intersect the main stem at more than one nearby Node. Its
    midpoint is a useful fallback, but creates a separate diagram position
    when one of those Nodes is already the downstream boundary of a passage.
    The shared boundary Node is the stronger topological match.
    """
    passages_by_downstream_node = {}
    for passage in passages:
        passages_by_downstream_node.setdefault(
            passage.downstream_node_id,
            [],
        ).append(passage)

    for event in events:
        if event.kind != "dam":
            continue
        candidates = [
            passage
            for node_id in event.matched_node_ids
            for passage in passages_by_downstream_node.get(node_id, [])
        ]
        if not candidates:
            continue
        passage = min(
            candidates,
            key=lambda item: (
                item.upstream_km - item.downstream_km,
                item.object_type,
                item.osm_id,
            ),
        )
        event.km = passage.downstream_km
        event.match_method = "passage_downstream_boundary"
        event.boundary_object_type = passage.object_type
        event.boundary_osm_id = passage.osm_id


def snap_dams_to_passage_boundaries(events, passages, *, backend="python", rust_command=None):
    from .dam_boundaries import snap_dams
    return snap_dams(events, passages, backend=backend, rust_command=rust_command)


def project_way_events(dataset, path, distances, node_events, passages, *, backend="python", rust_command=None):
    from .structure_events import project_events
    return project_events(dataset, path, distances, node_events, passages,
                          backend=backend, rust_command=rust_command)
