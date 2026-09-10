import math

import networkx as nx

from .graph import (
    choose_mouth,
    distances_from_mouth,
    is_flowing_waterway,
    main_component,
    main_path,
)
from .model import (
    MouthReceiver,
    RiverBranch,
    RiverEvent,
    RiverModel,
    RiverPassage,
    SourceBranch,
)


EVENT_TAGS = {
    ("waterway", "weir"): "weir",
    ("waterway", "dam"): "dam",
    ("waterway", "waterfall"): "waterfall",
    ("waterway", "rapids"): "rapids",
    ("waterway", "lock_gate"): "lock_gate",
    ("waterway", "sluice_gate"): "sluice_gate",
    ("waterway", "floodgate"): "floodgate",
    ("waterway", "fish_pass"): "fish_pass",
    ("barrier", "weir"): "weir",
    ("barrier", "dam"): "dam",
    ("natural", "spring"): "spring",
}


def classify_branch(node_ids, main_nodes, main_index):
    """Classify a connected waterway using the OSM way direction deliberately.

    For waterways in OSM, the node order is expected to follow the direction of
    water flow. We therefore intentionally use that order as source data rather
    than trying to repair apparently implausible results in the renderer:

    * the main-river junction is the LAST node of the way -> tributary, because
      the way flows towards the main river;
    * the junction is the FIRST node of the way -> distributary, because the
      way flows away from the main river;
    * a way touching the main stem at two or more nodes -> side stream between
      the first and last main-stem connection.

    If an OSM waterway is mapped in the wrong direction, the resulting diagram
    should expose that data error so that it can be fixed in OSM. This is a
    deliberate diagnostic property of the application, not something to hide
    with geometric or plausibility heuristics.

    A junction in the middle of a single way is ambiguous/incomplete input.
    The existing node-count fallback is retained for now, but should likewise
    be treated as a visible indication that the source topology deserves review.
    """
    hits = list(dict.fromkeys(node for node in node_ids if node in main_nodes))
    if not hits:
        return None

    if len(hits) >= 2:
        hits.sort(key=main_index.get)
        return "side_stream", hits[0], hits[-1]

    junction = hits[0]
    index = node_ids.index(junction)
    if index == len(node_ids) - 1:
        return "tributary", junction, None
    if index == 0:
        return "distributary", junction, None
    kind = "distributary" if len(node_ids) - index - 1 >= index else "tributary"
    return kind, junction, None


def tagged_event(tags):
    """Return a semantic event kind and only an actual OSM name as label."""
    name = tags.get("name", "")
    for (key, value), kind in EVENT_TAGS.items():
        if tags.get(key) == value:
            return kind, name
    if "ford" in tags:
        return "ford", name
    if name:
        return "named_point", name
    return None


def _way_point_event(tags):
    """Return infrastructure Ways that reduce to one main-stem event."""
    name = tags.get("name", "")
    for key in ("waterway", "barrier"):
        if tags.get(key) in {"dam", "weir"}:
            return tags[key], name
    return None


def _is_water_area(tags):
    is_area = tags.get("natural") == "water" or bool(tags.get("water"))
    is_river_area = (
        tags.get("water") == "river" or tags.get("waterway") == "riverbank"
    )
    return is_area and not is_river_area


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


def _dam_waterbody_boundary_match(dataset, way, passages):
    candidates = []
    for passage in passages:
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


def _projected_way_events(dataset, path, distances, node_events, passages):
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
                _dam_waterbody_boundary_match(dataset, way, passages)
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


def _point_in_closed_way(dataset, node_id, way):
    if (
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


def _water_area_main_hits(dataset, path, main_index, outer_ways, inner_ways=()):
    boundary_hits = {
        node_id
        for way in (*outer_ways, *inner_ways)
        for node_id in way.node_ids
        if node_id in main_index
    }
    contained_hits = {
        node_id
        for node_id in path
        if any(
            _point_in_closed_way(dataset, node_id, way)
            for way in outer_ways
        )
        and not any(
            _point_in_closed_way(dataset, node_id, way)
            for way in inner_ways
        )
    }
    hits = sorted(boundary_hits | contained_hits, key=main_index.get)
    return hits, bool(contained_hits - boundary_hits)


def _find_passages(dataset, path, distances, source_waterbody):
    """Find water areas containing the stem and matched linear features."""
    main_index = {node_id: index for index, node_id in enumerate(path)}
    source_identity = (
        (source_waterbody.object_type, source_waterbody.osm_id)
        if source_waterbody is not None
        else None
    )
    passages = []
    relation_member_way_ids = set()

    for relation in dataset.relations.values():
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
        relation_member_way_ids.update(member_way_ids)
        if passage is not None and ("relation", relation.osm_id) != source_identity:
            passages.append(passage)

    for way in dataset.ways.values():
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


def _snap_dams_to_passage_boundaries(events, passages):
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


def _directed_side_stream_connections(node_ids, main_nodes, distances):
    """Describe the first and last main-stem hit in OSM flow direction."""
    directed_hits = list(dict.fromkeys(node for node in node_ids if node in main_nodes))
    if len(directed_hits) < 2:
        return []
    outlet, inlet = directed_hits[0], directed_hits[-1]
    connections = [
        {"node_id": outlet, "km": distances[outlet] / 1000, "role": "outlet"},
        {"node_id": inlet, "km": distances[inlet] / 1000, "role": "inlet"},
    ]
    connections.sort(key=lambda item: (item["km"], item["role"]))
    return connections


def _branch_outer_node(node_ids, junction, main_nodes):
    try:
        index = node_ids.index(junction)
    except ValueError:
        return None
    candidates = []
    if index > 0:
        candidates.append(node_ids[index - 1])
    if index + 1 < len(node_ids):
        candidates.append(node_ids[index + 1])
    return next((node for node in candidates if node not in main_nodes), None)


def _branch_side(dataset, path, junction, node_ids, main_nodes):
    """Return left/right relative to the local main-stem direction upstream."""
    outer = _branch_outer_node(node_ids, junction, main_nodes)
    if outer is None or outer not in dataset.nodes:
        return None

    index = path.index(junction)
    if len(path) < 2:
        return None
    if index == 0:
        a_id, b_id = path[0], path[1]
    elif index == len(path) - 1:
        a_id, b_id = path[-2], path[-1]
    else:
        a_id, b_id = path[index - 1], path[index + 1]

    a = dataset.nodes[a_id]
    b = dataset.nodes[b_id]
    j = dataset.nodes[junction]
    o = dataset.nodes[outer]
    scale = math.cos(math.radians(j.lat))
    tangent_x = (b.lon - a.lon) * scale
    tangent_y = b.lat - a.lat
    branch_x = (o.lon - j.lon) * scale
    branch_y = o.lat - j.lat
    cross = tangent_x * branch_y - tangent_y * branch_x
    if abs(cross) < 1e-15:
        return None
    return "left" if cross > 0 else "right"


def _receiver_kind(tags):
    if tags.get("natural") == "coastline":
        return "sea"
    if tags.get("natural") == "water":
        return tags.get("water") or "water"
    if tags.get("water"):
        return tags.get("water")
    if tags.get("waterway"):
        return tags.get("waterway")
    return None


def _receiver_bank(dataset, mouth, target_upstream, way):
    """Return the target river's orographic bank on a linear receiving waterway.

    OSM waterway node order is used as the receiving flow direction. Looking
    downstream, a positive cross product places the target river on the left
    bank, a negative one on the right bank.
    """
    try:
        index = way.node_ids.index(mouth)
    except ValueError:
        return None
    if index + 1 >= len(way.node_ids):
        return None
    downstream_id = way.node_ids[index + 1]
    if downstream_id not in dataset.nodes or target_upstream not in dataset.nodes:
        return None

    m = dataset.nodes[mouth]
    d = dataset.nodes[downstream_id]
    u = dataset.nodes[target_upstream]
    scale = math.cos(math.radians(m.lat))
    flow_x = (d.lon - m.lon) * scale
    flow_y = d.lat - m.lat
    target_x = (u.lon - m.lon) * scale
    target_y = u.lat - m.lat
    cross = flow_x * target_y - flow_y * target_x
    if abs(cross) < 1e-15:
        return None
    return "left" if cross > 0 else "right"


def _find_mouth_receiver(dataset, result, path):
    """Find the OSM object that receives the target river at its mouth.

    Linear waterways are preferred when they continue downstream from the mouth
    node, because their OSM way direction also lets us determine the orographic
    bank. Tagged water areas/coastlines are used as non-directional receivers.
    Multipolygon water relations are considered when one of their member ways
    contains the mouth node.
    """
    mouth = path[0]
    target_upstream = path[1] if len(path) > 1 else None
    candidates = []

    for way in dataset.ways.values():
        if way.osm_id in result.main_way_ids or mouth not in way.node_ids:
            continue
        relation = _waterway_relation_for_ways(dataset, {way.osm_id})
        relation_tags = relation.tags if relation else {}
        kind = _receiver_kind(way.tags) or _receiver_kind(relation_tags)
        if not kind:
            continue
        index = way.node_ids.index(mouth)
        is_linear = is_flowing_waterway(way.tags)
        continues_downstream = is_linear and index + 1 < len(way.node_ids)
        is_area = way.tags.get("natural") == "water" or bool(way.tags.get("water"))
        is_coastline = way.tags.get("natural") == "coastline"
        if not (continues_downstream or is_area or is_coastline):
            continue
        name = way.tags.get("name") or relation_tags.get("name")
        priority = 0 if continues_downstream else 1
        candidates.append(
            (
                priority,
                0 if name else 1,
                MouthReceiver(
                    object_type="way",
                    osm_id=way.osm_id,
                    name=name,
                    kind=kind,
                    bank=(
                        _receiver_bank(dataset, mouth, target_upstream, way)
                        if continues_downstream and target_upstream is not None
                        else None
                    ),
                    wikidata_id=(
                        relation_tags.get("wikidata")
                        or way.tags.get("wikidata")
                    ),
                ),
            )
        )

    if candidates:
        candidates.sort(key=lambda item: (item[0], item[1], item[2].osm_id))
        return candidates[0][2]

    for relation in dataset.relations.values():
        tags = relation.tags
        if tags.get("natural") != "water" and not tags.get("water"):
            continue
        member_way_ids = [
            member.get("ref")
            for member in relation.members
            if member.get("type") == "way"
        ]
        if any(
            way_id in dataset.ways and mouth in dataset.ways[way_id].node_ids
            for way_id in member_way_ids
        ):
            return MouthReceiver(
                object_type="relation",
                osm_id=relation.osm_id,
                name=tags.get("name"),
                kind=_receiver_kind(tags),
                bank=None,
                wikidata_id=tags.get("wikidata"),
            )
    return None


def _find_source_waterbody(dataset, result, path):
    """Find a mapped water area directly touching the main stem's source.

    Only actual water areas are considered. Linear waterways, dams and other
    objects that merely share the source node must not replace the source with
    a guessed upstream waterway. If a water multipolygon touches the source,
    its relation is used instead of a separately tagged member Way.
    """
    source = path[-1]
    candidates = []
    relation_member_way_ids = set()

    def is_source_waterbody(tags):
        is_water_area = tags.get("natural") == "water" or bool(tags.get("water"))
        is_river_area = (
            tags.get("water") == "river" or tags.get("waterway") == "riverbank"
        )
        return is_water_area and not is_river_area

    for relation in dataset.relations.values():
        tags = relation.tags
        if tags.get("type") != "multipolygon" or not is_source_waterbody(tags):
            continue
        member_way_ids = {
            int(member["ref"])
            for member in relation.members
            if member.get("type") == "way" and member.get("ref") is not None
        }
        if not any(
            way_id in dataset.ways and source in dataset.ways[way_id].node_ids
            for way_id in member_way_ids
        ):
            continue
        relation_member_way_ids.update(member_way_ids)
        candidates.append(
            (
                tags,
                MouthReceiver(
                    object_type="relation",
                    osm_id=relation.osm_id,
                    name=tags.get("name"),
                    kind=_receiver_kind(tags),
                    bank=None,
                    wikidata_id=tags.get("wikidata"),
                ),
            )
        )

    for way in dataset.ways.values():
        if (
            way.osm_id in result.main_way_ids
            or way.osm_id in relation_member_way_ids
            or source not in way.node_ids
            or len(way.node_ids) < 4
            or way.node_ids[0] != way.node_ids[-1]
        ):
            continue
        tags = way.tags
        if not is_source_waterbody(tags):
            continue
        candidates.append(
            (
                tags,
                MouthReceiver(
                    object_type="way",
                    osm_id=way.osm_id,
                    name=tags.get("name"),
                    kind=_receiver_kind(tags),
                    bank=None,
                    wikidata_id=tags.get("wikidata"),
                ),
            )
        )

    candidates.sort(
        key=lambda item: (
            0 if item[1].name else 1,
            0 if item[0].get("wikidata") else 1,
            0 if item[1].object_type == "relation" else 1,
            item[1].osm_id,
        )
    )
    return (
        candidates[0][1] if candidates else None,
        [candidate for _tags, candidate in candidates],
    )


def _non_main_waterway_graph(dataset, result):
    """Return fetched non-main waterways in their mapped OSM flow direction."""
    graph = nx.DiGraph()
    for way in dataset.ways.values():
        if way.osm_id in result.main_way_ids or not is_flowing_waterway(way.tags):
            continue
        for a, b in zip(way.node_ids, way.node_ids[1:]):
            if not result.graph.has_edge(a, b):
                continue
            length_m = result.graph[a][b]["length_m"]
            if graph.has_edge(a, b):
                graph[a][b]["way_ids"].add(way.osm_id)
                graph[a][b]["length_m"] = min(
                    graph[a][b]["length_m"],
                    length_m,
                )
            else:
                graph.add_edge(
                    a,
                    b,
                    length_m=length_m,
                    way_ids={way.osm_id},
                )
    return graph


def _waterway_relation_for_ways(dataset, way_ids):
    """Find the best waterway relation containing one of the given Ways."""
    candidates = []
    way_wikidata = {
        dataset.ways[way_id].tags.get("wikidata")
        for way_id in way_ids
        if way_id in dataset.ways and dataset.ways[way_id].tags.get("wikidata")
    }
    for relation in dataset.relations.values():
        if relation.tags.get("type") != "waterway" and "waterway" not in relation.tags:
            continue
        member_ids = {
            int(member["ref"])
            for member in relation.members
            if member.get("type") == "way" and member.get("ref") is not None
        }
        overlap = way_ids.intersection(member_ids)
        if not overlap:
            continue
        candidates.append(
            (
                0 if relation.tags.get("wikidata") in way_wikidata else 1,
                0 if relation.tags.get("wikidata") else 1,
                -len(overlap),
                0 if relation.tags.get("name") else 1,
                relation.osm_id,
                relation,
            )
        )
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[:5])
    return candidates[0][5]


def _path_way_ids(graph, node_ids):
    way_ids = set()
    for a, b in zip(node_ids, node_ids[1:]):
        way_ids.update(graph[a][b]["way_ids"])
    return way_ids


def _path_length_m(graph, node_ids):
    return sum(graph[a][b]["length_m"] for a, b in zip(node_ids, node_ids[1:]))


def _directed_side_paths(graph, main_nodes):
    """Return downstream paths from main-river outlets to later main inlets."""
    interior_nodes = set(graph).difference(main_nodes)
    interior = graph.subgraph(interior_nodes)
    outlets = []
    inlets = []
    direct_paths = []

    for a, b in graph.edges:
        if a in main_nodes and b in main_nodes:
            direct_paths.append([a, b])
        elif a in main_nodes:
            outlets.append((a, b))
        elif b in main_nodes:
            inlets.append((a, b))

    candidates = []
    for node_ids in direct_paths:
        candidates.append(
            {
                "nodes": node_ids,
                "outlet": node_ids[0],
                "inlet": node_ids[-1],
                "length_m": _path_length_m(graph, node_ids),
            }
        )
    for outlet, first_inner in outlets:
        for last_inner, inlet in inlets:
            try:
                if first_inner == last_inner:
                    middle = [first_inner]
                else:
                    middle = nx.shortest_path(
                        interior,
                        first_inner,
                        last_inner,
                        weight="length_m",
                    )
            except (nx.NetworkXNoPath, nx.NodeNotFound):
                continue
            node_ids = [outlet, *middle, inlet]
            candidates.append(
                {
                    "nodes": node_ids,
                    "outlet": outlet,
                    "inlet": inlet,
                    "length_m": _path_length_m(graph, node_ids),
                }
            )

    shortest_by_ports = {}
    for candidate in candidates:
        ports = (candidate["outlet"], candidate["inlet"])
        previous = shortest_by_ports.get(ports)
        if previous is None or candidate["length_m"] < previous["length_m"]:
            shortest_by_ports[ports] = candidate
    return list(shortest_by_ports.values())


def _group_overlapping_paths(candidates):
    """Group branches of the same directed side network by shared nodes."""
    groups = []
    for candidate in candidates:
        candidate_nodes = set(candidate["nodes"])
        matches = [
            index
            for index, group in enumerate(groups)
            if candidate_nodes.intersection(group["nodes"])
        ]
        if not matches:
            groups.append({"paths": [candidate], "nodes": candidate_nodes})
            continue
        target = matches[0]
        groups[target]["paths"].append(candidate)
        groups[target]["nodes"].update(candidate_nodes)
        for index in reversed(matches[1:]):
            groups[target]["paths"].extend(groups[index]["paths"])
            groups[target]["nodes"].update(groups[index]["nodes"])
            del groups[index]
    return groups


def _multiway_side_streams(dataset, result, path, distances, river_name):
    """Build directed side networks from main-river outlets to main inlets.

    Purely undirected connections are deliberately ignored. A tributary such
    as the Sieber may be topologically connected to an upstream ditch system,
    but it is not a side stream unless the mapped Way directions form one
    continuous downstream route from and back to the main river.
    """
    graph = _non_main_waterway_graph(dataset, result)
    main_nodes = set(path)
    main_index = {node: index for index, node in enumerate(path)}
    branches = []
    consumed_way_ids = set()
    candidates = _directed_side_paths(graph, main_nodes)

    for group in _group_overlapping_paths(candidates):
        paths = group["paths"]
        way_ids = set()
        for candidate in paths:
            way_ids.update(_path_way_ids(graph, candidate["nodes"]))
        consumed_way_ids.update(way_ids)
        outlet_way_ids = set()
        for candidate in paths:
            nodes = candidate["nodes"]
            outlet_way_ids.update(graph[nodes[0]][nodes[1]]["way_ids"])
        relation = _waterway_relation_for_ways(dataset, outlet_way_ids)

        outlet_identity = any(
            dataset.ways[way_id].tags.get("wikidata")
            or dataset.ways[way_id].tags.get("name")
            for way_id in outlet_way_ids
        )
        if relation is None and not outlet_identity and len(way_ids) > 1:
            # Do not turn an arbitrary directed route through a large fetched
            # network into one anonymous side channel. The individual main
            # contacts remain available to the normal tributary/distributary
            # classification below.
            continue

        ordered_ways = [dataset.ways[way_id] for way_id in sorted(way_ids)]
        relation_name = relation.tags.get("name") if relation else None
        way_name = next(
            (
                dataset.ways[way_id].tags.get("name")
                for way_id in sorted(outlet_way_ids)
                if dataset.ways[way_id].tags.get("name")
            ),
            None,
        )
        raw_name = relation_name or way_name
        label = raw_name if raw_name and raw_name != river_name else None
        name_source = "relation" if relation_name else ("way" if way_name else None)
        waterway_type = next(
            (
                way.tags.get("waterway")
                for way in ordered_ways
                if way.tags.get("waterway") == "fish_pass"
            ),
            None,
        ) or (relation.tags.get("waterway") if relation else None) or next(
            (way.tags.get("waterway") for way in ordered_ways if way.tags.get("waterway")),
            None,
        )
        ref = (relation.tags.get("ref") if relation else None) or next(
            (way.tags.get("ref") for way in ordered_ways if way.tags.get("ref")),
            None,
        )
        branch_wikidata_id = (
            relation.tags.get("wikidata") if relation else None
        ) or next(
            (
                way.tags.get("wikidata")
                for way in ordered_ways
                if way.tags.get("wikidata")
            ),
            None,
        )

        connections = []
        for role in ("outlet", "inlet"):
            for node_id in sorted(
                {candidate[role] for candidate in paths},
                key=main_index.get,
            ):
                connections.append(
                    {
                        "node_id": node_id,
                        "km": distances[node_id] / 1000,
                        "role": role,
                    }
                )
        connections.sort(key=lambda item: (item["km"], item["role"]))
        junction = connections[0]["node_id"]
        rejoin = connections[-1]["node_id"]
        representative_path = max(paths, key=lambda item: item["length_m"])
        side_path = next(
            (
                candidate["nodes"]
                for candidate in paths
                if junction in candidate["nodes"]
            ),
            representative_path["nodes"],
        )

        branches.append(
            RiverBranch(
                way_id=min(outlet_way_ids or way_ids),
                way_ids=sorted(way_ids),
                relation_id=relation.osm_id if relation else None,
                wikidata_id=branch_wikidata_id,
                kind="side_stream",
                label=label,
                junction_node_id=junction,
                junction_km=distances[junction] / 1000,
                side=_branch_side(dataset, path, junction, side_path, main_nodes),
                rejoin_node_id=rejoin,
                rejoin_km=distances[rejoin] / 1000,
                waterway_type=waterway_type,
                ref=ref,
                path_node_ids=representative_path["nodes"],
                path_length_km=representative_path["length_m"] / 1000,
                connections=connections,
                name_source=name_source,
            )
        )

    return branches, consumed_way_ids, []


def _find_source_formation(dataset, path, river_name, wikidata_id, branches):
    """Recognize equally ranked named headwaters at the main stem's start.

    A formation requires at least two directed tributaries ending at the source
    node. Relation identity groups fragmented Ways. Any candidate carrying the
    target river's own name or Wikidata identity makes the situation an
    incomplete main-stem continuation instead of a confluence.
    """
    source = path[-1]
    incoming = [
        branch
        for branch in branches
        if branch.kind == "tributary"
        and branch.junction_node_id == source
        and branch.rejoin_node_id is None
    ]
    groups = {}
    target_continuation = False

    for branch in incoming:
        relation = (
            dataset.relations.get(branch.relation_id)
            if branch.relation_id is not None
            else None
        )
        relation_tags = relation.tags if relation else {}
        way_ids = set(branch.way_ids or [branch.way_id])
        way_wikidata = next(
            (
                dataset.ways[way_id].tags.get("wikidata")
                for way_id in sorted(way_ids)
                if way_id in dataset.ways
                and dataset.ways[way_id].tags.get("wikidata")
            ),
            None,
        )
        branch_wikidata = relation_tags.get("wikidata") or way_wikidata
        branch_name = branch.label
        if branch_wikidata == wikidata_id or (
            branch_name and branch_name.casefold() == river_name.casefold()
        ):
            target_continuation = True
            continue
        if not branch_name:
            continue

        identity = (
            ("relation", branch.relation_id)
            if branch.relation_id is not None
            else ("name", branch_name.casefold())
        )
        group = groups.setdefault(
            identity,
            {
                "name": branch_name,
                "way_id": branch.way_id,
                "way_ids": set(),
                "relation_id": branch.relation_id,
                "wikidata_id": branch_wikidata,
                "destination": relation_tags.get("destination"),
                "waterway_type": (
                    relation_tags.get("waterway") or branch.waterway_type
                ),
                "side": branch.side,
                "branch_way_ids": set(),
            },
        )
        group["way_ids"].update(way_ids)
        group["branch_way_ids"].add(branch.way_id)

    candidate_rows = [
        {
            "name": group["name"],
            "way_ids": sorted(group["way_ids"]),
            "relation_id": group["relation_id"],
            "wikidata_id": group["wikidata_id"],
            "destination": group["destination"],
        }
        for group in groups.values()
    ]
    distinct_names = {group["name"].casefold() for group in groups.values()}
    if target_continuation or len(groups) < 2 or len(distinct_names) < 2:
        reason = "target_continuation" if target_continuation else None
        return [], set(), candidate_rows, reason

    ordered_groups = sorted(
        groups.values(),
        key=lambda group: (
            {"left": 0, "right": 2}.get(group["side"], 1),
            group["name"].casefold(),
            group["way_id"],
        ),
    )
    source_branches = [
        SourceBranch(
            name=group["name"],
            way_id=group["way_id"],
            way_ids=sorted(group["way_ids"]),
            relation_id=group["relation_id"],
            wikidata_id=group["wikidata_id"],
            destination=group["destination"],
            waterway_type=group["waterway_type"],
            side=group["side"],
        )
        for group in ordered_groups
    ]
    consumed_branch_way_ids = set().union(
        *(group["branch_way_ids"] for group in ordered_groups)
    )
    return source_branches, consumed_branch_way_ids, candidate_rows, None


def build_river_model(dataset, result, wikidata_id):
    main = main_component(result)
    mouth = choose_mouth(main, result.directed_votes)
    path = main_path(main, mouth)
    distances = distances_from_mouth(result.graph, mouth)
    main_nodes = set(path)
    main_index = {node: index for index, node in enumerate(path)}

    name = wikidata_id
    for relation in dataset.relations.values():
        if relation.tags.get("wikidata") == wikidata_id:
            name = relation.tags.get("name", name)
            break
    if name == wikidata_id:
        for way_id in result.main_way_ids:
            way = dataset.ways.get(way_id)
            if way and way.tags.get("name"):
                name = way.tags["name"]
                break

    events = {}

    def add(node, kind, label=""):
        if node not in distances:
            return
        km = distances[node] / 1000
        if node in events:
            if label and label not in events[node].label:
                events[node].label = " · ".join(part for part in (events[node].label, label) if part)
        else:
            events[node] = RiverEvent(node, km, kind, label, osm_id=node)

    add(path[0], "mouth")
    add(path[-1], "source")
    for node in path:
        event = tagged_event(dataset.nodes[node].tags)
        if event:
            add(node, *event)

    mouth_receiver = _find_mouth_receiver(dataset, result, path)
    source_waterbody, source_waterbody_candidates = _find_source_waterbody(
        dataset,
        result,
        path,
    )
    passages = _find_passages(dataset, path, distances, source_waterbody)
    projected_events = _projected_way_events(
        dataset,
        path,
        distances,
        events,
        passages,
    )
    _snap_dams_to_passage_boundaries(projected_events, passages)
    branches, side_stream_way_ids, unresolved_side_stream_components = (
        _multiway_side_streams(dataset, result, path, distances, name)
    )
    suppressed_mouth_way_ids = []
    for way in dataset.ways.values():
        if (
            way.osm_id in result.main_way_ids
            or way.osm_id in side_stream_way_ids
            or not is_flowing_waterway(way.tags)
        ):
            continue
        classification = classify_branch(way.node_ids, main_nodes, main_index)
        if not classification:
            continue
        kind, junction, rejoin = classification
        if junction not in distances:
            continue

        if junction == mouth and rejoin is None:
            suppressed_mouth_way_ids.append(way.osm_id)
            continue

        relation = _waterway_relation_for_ways(dataset, {way.osm_id})
        way_name = way.tags.get("name")
        relation_name = relation.tags.get("name") if relation else None
        raw_name = way_name or relation_name
        label = raw_name if raw_name and not (kind == "side_stream" and raw_name == name) else None
        name_source = "way" if way_name else ("relation" if relation_name else None)
        qa_flags = []
        if relation_name and not way_name:
            qa_flags.append("name_from_relation_missing_way_name")
        main_hits = [node_id for node_id in way.node_ids if node_id in main_nodes]
        if (
            len(set(main_hits)) == 1
            and way.node_ids.index(main_hits[0]) not in {0, len(way.node_ids) - 1}
        ):
            qa_flags.append("junction_in_way_interior")
        side = _branch_side(dataset, path, junction, way.node_ids, main_nodes)
        rejoin_km = distances[rejoin] / 1000 if rejoin in distances else None
        connections = []
        if kind == "side_stream":
            connections = _directed_side_stream_connections(
                way.node_ids,
                main_nodes,
                distances,
            )
        branches.append(
            RiverBranch(
                way_id=way.osm_id,
                kind=kind,
                label=label,
                junction_node_id=junction,
                junction_km=distances[junction] / 1000,
                side=side,
                rejoin_node_id=rejoin,
                rejoin_km=rejoin_km,
                waterway_type=way.tags.get("waterway"),
                ref=way.tags.get("ref"),
                way_ids=[way.osm_id],
                relation_id=relation.osm_id if relation else None,
                wikidata_id=(
                    relation.tags.get("wikidata") if relation else None
                )
                or way.tags.get("wikidata"),
                path_node_ids=list(way.node_ids),
                connections=connections,
                name_source=name_source,
                qa_flags=qa_flags,
            )
        )

    source_branches = []
    source_formation_candidates = []
    source_formation_rejected_reason = None
    if source_waterbody is None:
        (
            source_branches,
            consumed_source_branch_way_ids,
            source_formation_candidates,
            source_formation_rejected_reason,
        ) = _find_source_formation(dataset, path, name, wikidata_id, branches)
        if source_branches:
            branches = [
                branch
                for branch in branches
                if branch.way_id not in consumed_source_branch_way_ids
            ]
            events[path[-1]].kind = "formation"

    source_kind = (
        "waterbody"
        if source_waterbody is not None
        else "confluence"
        if source_branches
        else "point"
    )

    return RiverModel(
        wikidata_id=wikidata_id,
        name=name,
        mouth_node_id=path[0],
        source_node_id=path[-1],
        main_length_km=distances[path[-1]] / 1000,
        main_path=path,
        events=sorted(
            [*events.values(), *projected_events],
            key=lambda event: (event.km, event.object_type, event.osm_id or 0),
        ),
        branches=sorted(branches, key=lambda branch: branch.junction_km),
        mouth_receiver=mouth_receiver,
        source_waterbody=source_waterbody,
        source_kind=source_kind,
        source_branches=source_branches,
        passages=passages,
        metadata={
            "main_way_count": len(result.main_way_ids),
            "node_count": result.graph.number_of_nodes(),
            "edge_count": result.graph.number_of_edges(),
            "suppressed_mouth_way_ids": suppressed_mouth_way_ids,
            "unresolved_side_stream_components": unresolved_side_stream_components,
            "source_waterbody_candidates": [
                {
                    "object_type": candidate.object_type,
                    "osm_id": candidate.osm_id,
                    "name": candidate.name,
                    "kind": candidate.kind,
                }
                for candidate in source_waterbody_candidates
            ],
            "source_formation_candidates": source_formation_candidates,
            "source_formation_rejected_reason": source_formation_rejected_reason,
        },
    )
