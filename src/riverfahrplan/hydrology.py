import math
import time

import networkx as nx

from .feature_specs import (
    classify_network_node_feature,
    classify_point_feature,
)
from .graph import (
    GEOD,
    choose_mouth,
    is_flowing_waterway,
    main_component,
    main_path,
)
from .crossings import find_crossings
from .model import (
    MouthReceiver,
    RiverBranch,
    RiverEvent,
    RiverModel,
    RiverSource,
)
from .passages import (
    WaterAreaCandidates,
    find_passages,
    project_way_events,
    snap_dams_to_passage_boundaries,
)
from .side_networks import (
    branch_side,
    directed_side_stream_connections,
    find_side_networks,
)
from .sources import (
    describe_source, find_mouth_waterbody, find_source_formation, find_source_waterbody,
)
from .terminal_connections import returning_waterway_context
from .transfers import find_transfers
from .water_features import (
    water_kind, waterway_relation_for_ways, waterway_relation_index,
)


MIN_UNDERGROUND_KM = 0.15


def terminal_diversion_donor(branches, source_node_id, mouth_node_id,
                             mouth_receiver, river_name):
    """Identify a donor conflated with a full-length side network.

    A separately named waterway that runs between *both* terminal nodes and
    includes the already identified mouth receiver must not become a parallel
    branch along the whole diagram.  Only an unambiguous directed match is
    promoted; intermediate contacts remain ordinary side networks.
    """
    if (mouth_receiver is None or mouth_receiver.object_type != "way"
            or not mouth_receiver.name or source_node_id == mouth_node_id):
        return None
    matches = []
    for branch in branches:
        if (branch.kind != "side_stream" or branch.relation_id is None
                or not branch.label or branch.label in {river_name, mouth_receiver.name}
                or branch.junction_node_id != mouth_node_id
                or branch.rejoin_node_id != source_node_id
                or mouth_receiver.osm_id not in branch.way_ids
                or not branch.path_node_ids
                or {branch.path_node_ids[0], branch.path_node_ids[-1]}
                   != {source_node_id, mouth_node_id}):
            continue
        roles = {(item.get("node_id"), item.get("role"))
                 for item in branch.connections}
        if ((source_node_id, "outlet") in roles
                and (mouth_node_id, "inlet") in roles):
            matches.append(branch)
    return matches[0] if len(matches) == 1 else None


def _is_underground(tags):
    tunnel = tags.get("tunnel", "").strip().lower()
    if tunnel == "culvert":
        return False
    return (
        (bool(tunnel) and tunnel not in {"no", "false", "0"})
        or tags.get("covered") == "yes"
        or tags.get("location") == "underground"
    )


def _main_underground_sections(dataset, result, path, distances):
    """Group adjacent underground main-path edges; omit short culverts."""
    runs = []
    start = None
    for a, b in zip(path, path[1:]):
        edge = result.graph[a][b]
        underground = any(
            way_id in result.main_way_ids
            and _is_underground(dataset.ways[way_id].tags)
            for way_id in edge["way_ids"]
        )
        if underground and start is None:
            start = a
        if not underground and start is not None:
            if (distances[a] - distances[start]) / 1000 >= MIN_UNDERGROUND_KM:
                runs.append([distances[start] / 1000, distances[a] / 1000])
            start = None
    if start is not None and (distances[path[-1]] - distances[start]) / 1000 >= MIN_UNDERGROUND_KM:
        runs.append([distances[start] / 1000, distances[path[-1]] / 1000])
    return runs


def _long_underground_way(dataset, way):
    if not _is_underground(way.tags):
        return False
    nodes = [dataset.nodes[node] for node in way.node_ids if node in dataset.nodes]
    length = sum(abs(GEOD.inv(a.lon, a.lat, b.lon, b.lat)[2]) for a, b in zip(nodes, nodes[1:]))
    return length / 1000 >= MIN_UNDERGROUND_KM


def _long_underground_relation_section(dataset, relation):
    """Return whether a waterway relation contains a long tunnel run.

    Direct tributaries are rendered as a short schematic stub at their mouth.
    The Way touching the receiving river may itself be short or exposed while
    an upstream member of the same waterway relation carries the actual long
    tunnel. Inspect connected main-stream members instead of treating the
    mouth Way as the complete tributary.
    """
    if relation is None:
        return False
    graph = nx.Graph()
    for member in relation.members:
        if (
            member.get("type") != "way"
            or (member.get("role") or "")
            in {"side_stream", "anabranch", "tributary"}
        ):
            continue
        way = dataset.ways.get(int(member["ref"]))
        if way is None or not _is_underground(way.tags):
            continue
        for a_id, b_id in zip(way.node_ids, way.node_ids[1:]):
            a = dataset.nodes.get(a_id)
            b = dataset.nodes.get(b_id)
            if a is None or b is None or a_id == b_id:
                continue
            length = abs(GEOD.inv(a.lon, a.lat, b.lon, b.lat)[2])
            if graph.has_edge(a_id, b_id):
                graph[a_id][b_id]["length_m"] = min(
                    graph[a_id][b_id]["length_m"], length
                )
            else:
                graph.add_edge(a_id, b_id, length_m=length)
    return any(
        sum(
            data["length_m"]
            for _, _, data in graph.subgraph(nodes).edges(data=True)
        )
        / 1000
        >= MIN_UNDERGROUND_KM
        for nodes in nx.connected_components(graph)
    )


def _branch_is_underground(dataset, way, relation):
    return _long_underground_way(
        dataset, way
    ) or _long_underground_relation_section(dataset, relation)


def _side_underground_sections(dataset, result, branch):
    """Return long mapped underground runs on a multiway side path.

    Positions are projected onto the parallel side spine. The physical
    threshold is evaluated on the original OSM geometry before projection.
    """
    nodes = branch.path_node_ids
    if len(nodes) < 2 or not branch.path_length_km:
        return [], False
    ports = {item["role"]: item["km"] for item in branch.connections
             if item["node_id"] in (nodes[0], nodes[-1])}
    if "outlet" not in ports or "inlet" not in ports:
        return [], False
    total_m = branch.path_length_km * 1000
    walked = 0.0
    start = None
    runs = []
    for a, b in zip(nodes, nodes[1:]):
        edge = result.graph[a][b]
        underground = any(
            way_id in branch.way_ids and _is_underground(dataset.ways[way_id].tags)
            for way_id in edge["way_ids"]
        )
        if underground and start is None:
            start = walked
        if not underground and start is not None:
            if walked - start >= MIN_UNDERGROUND_KM * 1000:
                runs.append((start, walked))
            start = None
        walked += edge["length_m"]
    if start is not None and walked - start >= MIN_UNDERGROUND_KM * 1000:
        runs.append((start, walked))
    full = len(runs) == 1 and runs[0][0] == 0 and abs(runs[0][1] - total_m) < 1
    def project(distance_m):
        return ports["outlet"] + (ports["inlet"] - ports["outlet"]) * distance_m / total_m
    return [[project(a), project(b)] for a, b in runs], full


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
    kind = classify_point_feature(tags)
    if kind is not None:
        # ``disused=yes`` describes the operating state, not the physical
        # existence of the mapped structure. Keep these visible.
        return kind, name
    return None


def _project_network_node_features(dataset, result, path, distances, assigned_nodes):
    """Project tagged nodes associated with target-relation Ways onto its path.

    The normal mapping is Relation -> member Way -> referenced feature Node.
    Direct node relation members remain supported as an alternative mapping.
    Nodes already on the selected main path were assigned before this function
    and are deliberately skipped.
    """
    events = []
    seen = set(assigned_nodes)
    segments = [
        (a_id, b_id)
        for a_id, b_id in zip(path, path[1:])
        if a_id in dataset.nodes and b_id in dataset.nodes
    ]
    if not segments:
        return events

    for relation in dataset.relations.values():
        member_way_ids = {
            int(member["ref"])
            for member in relation.members
            if member.get("type") == "way" and member.get("ref") is not None
        }
        if not member_way_ids.intersection(result.main_way_ids):
            continue
        way_node_ids = {
            node_id
            for way_id in member_way_ids
            if way_id in dataset.ways
            for node_id in dataset.ways[way_id].node_ids
        }
        direct_node_ids = {
            int(member["ref"])
            for member in relation.members
            if member.get("type") == "node" and member.get("ref") is not None
        }
        for node_id in sorted(way_node_ids | direct_node_ids):
            if node_id in seen or node_id not in dataset.nodes:
                continue
            node = dataset.nodes[node_id]
            semantic = tagged_event(node.tags)
            if classify_network_node_feature(node.tags) is None:
                continue

            best = None
            for a_id, b_id in segments:
                a = dataset.nodes[a_id]
                b = dataset.nodes[b_id]
                latitude = math.radians((a.lat + b.lat + node.lat) / 3)
                scale = math.cos(latitude)
                ax, ay = a.lon * scale, a.lat
                bx, by = b.lon * scale, b.lat
                px, py = node.lon * scale, node.lat
                dx, dy = bx - ax, by - ay
                length_squared = dx * dx + dy * dy
                if not length_squared:
                    fraction = 0.0
                else:
                    fraction = max(
                        0.0,
                        min(
                            1.0,
                            ((px - ax) * dx + (py - ay) * dy) / length_squared,
                        ),
                    )
                projected_x = ax + fraction * dx
                projected_y = ay + fraction * dy
                offset_squared = (
                    (px - projected_x) ** 2 + (py - projected_y) ** 2
                )
                candidate = (offset_squared, a_id, b_id, fraction)
                if best is None or candidate < best:
                    best = candidate

            _offset, a_id, b_id, fraction = best
            segment_length = result.graph[a_id][b_id]["length_m"]
            events.append(
                RiverEvent(
                    node_id=node_id,
                    km=(distances[a_id] + fraction * segment_length) / 1000,
                    kind=semantic[0],
                    label=semantic[1],
                    object_type="node",
                    osm_id=node_id,
                    match_method=(
                        "network_node_projection"
                        if node_id in way_node_ids
                        else "relation_node_projection"
                    ),
                )
            )
            seen.add(node_id)
    return events


def attach_side_features(dataset, result, branches, main_nodes, main_events,
                         relation_index=None, main_passages=()):
    """Place directly connected tributaries and mapped events on side spines.

    The main-stem km is only a layout coordinate here. Physical distances on
    the side path are kept separately, so they are never presented as main km.
    """
    side_way_ids = {
        way_id for branch in branches if branch.kind == "side_stream"
        for way_id in branch.way_ids
    }
    assigned_ways = set()
    assigned_events = {
        (event.object_type, event.osm_id if event.osm_id is not None else event.node_id)
        for event in main_events
    }
    assigned_events.update((p.object_type, p.osm_id) for p in main_passages)
    water_candidates = None
    for parent in branches:
        if parent.kind != "side_stream" or len(parent.path_node_ids) < 3:
            continue
        path = parent.path_node_ids
        side_nodes = set(path[1:-1])
        side_nodes.update(node for route in parent.side_paths
                          for node in route["node_ids"][1:-1])
        if not side_nodes:
            continue
        distances = {path[0]: 0.0}
        for a, b in zip(path, path[1:]):
            distances[b] = distances[a] + result.graph[a][b]["length_m"]
        total = distances[path[-1]]
        for route in parent.side_paths:
            nodes = route["node_ids"]
            length = sum(result.graph[a][b]["length_m"]
                         for a, b in zip(nodes, nodes[1:]))
            if not length:
                continue
            start = route["start_distance_km"] * 1000
            span = (route["end_distance_km"] - route["start_distance_km"]) * 1000
            walked = 0.0
            for a, b in zip(nodes, nodes[1:]):
                walked += result.graph[a][b]["length_m"]
                distances.setdefault(b, start + span * walked / length)
        ports = {item["role"]: item["km"] for item in parent.connections
                 if item["node_id"] in (path[0], path[-1])}
        if not total or "outlet" not in ports or "inlet" not in ports:
            continue

        def project(side_km):
            return ports["outlet"] + side_km * 1000 / total * (
                ports["inlet"] - ports["outlet"]
            )

        def route_index(node_id):
            return next((index for index, route in enumerate(parent.side_paths)
                         if node_id in route["node_ids"][1:-1]), None)

        # Water surfaces on a proven side route stay on that route. Reuse
        # the exact polygon/inner-ring checks; never divert the main path.
        if water_candidates is None:
            water_candidates = WaterAreaCandidates(dataset)
        for index, route_nodes in enumerate([path, *(r["node_ids"] for r in parent.side_paths)]):
            route_distances = {route_nodes[0]: 0.0}
            for a, b in zip(route_nodes, route_nodes[1:]):
                route_distances[b] = route_distances[a] + result.graph[a][b]["length_m"]
            route_total = route_distances[route_nodes[-1]]
            from_mouth = {n: route_total - d for n, d in route_distances.items()}
            for passage in find_passages(
                dataset, list(reversed(route_nodes)), from_mouth, None,
                candidates=water_candidates.for_path(route_nodes),
            ):
                identity = (passage.object_type, passage.osm_id)
                if (identity in assigned_events or passage.kind not in {"lake", "pond", "reservoir", "basin", "water"}
                        or passage.upstream_km <= passage.downstream_km):
                    continue
                # Convert true route distances into the existing side-spine
                # coordinate; keep physical distance separate from main km.
                low = route_total / 1000 - passage.upstream_km
                high = route_total / 1000 - passage.downstream_km
                middle = (low + high) / 2
                if index:
                    route = parent.side_paths[index - 1]
                    start = route["start_distance_km"]
                    span = route["end_distance_km"] - start
                    side_km = start + middle * 1000 / route_total * span
                else:
                    side_km = middle
                parent.side_events.append(RiverEvent(
                    node_id=None, km=project(side_km), kind="waterbody",
                    label=passage.label or passage.kind,
                    object_type=passage.object_type, osm_id=passage.osm_id,
                    match_method=passage.match_method,
                    matched_node_ids=passage.matched_node_ids,
                    matched_km_range=[low, high],
                    side_distance_km=side_km,
                    side_route_index=index - 1 if index else None,
                ))
                assigned_events.add(identity)

        node_events = {}
        for node_id in side_nodes:
            if ("node", node_id) in assigned_events:
                continue
            event = tagged_event(dataset.nodes[node_id].tags)
            if event:
                side_km = distances[node_id] / 1000
                node_events[node_id] = RiverEvent(
                    node_id=node_id, km=project(side_km), kind=event[0],
                    label=event[1], osm_id=node_id, side_distance_km=side_km,
                    side_route_index=route_index(node_id),
                )
                assigned_events.add(("node", node_id))
        parent.side_events.extend(node_events.values())
        projected = []
        for route_nodes in [path, *(route["node_ids"] for route in parent.side_paths)]:
            projected.extend(project_way_events(
                dataset, route_nodes, distances, node_events, [],
            ))
            projected.extend(find_crossings(
                dataset, route_nodes, distances, set(parent.way_ids),
            ))
        for event in projected:
            identity = (event.object_type, event.osm_id)
            if identity in assigned_events or (
                event.matched_node_ids and not side_nodes.intersection(event.matched_node_ids)
            ):
                continue
            event.side_distance_km = event.km
            event.side_route_index = next((
                route_index(node_id) for node_id in event.matched_node_ids
                if route_index(node_id) is not None
            ), None)
            event.km = project(event.side_distance_km)
            parent.side_events.append(event)
            assigned_events.add(identity)

        for way in dataset.ways.values():
            if (way.osm_id in result.main_way_ids or
                    way.osm_id in side_way_ids or way.osm_id in assigned_ways or
                    not is_flowing_waterway(way.tags) or
                    main_nodes.intersection(way.node_ids)):
                continue
            hits = side_nodes.intersection(way.node_ids)
            if len(hits) != 1 or way.node_ids[-1] not in hits:
                continue
            junction = way.node_ids[-1]
            relation = waterway_relation_for_ways(dataset, {way.osm_id}, relation_index)
            if relation and relation.osm_id == parent.relation_id:
                relation = None
            label = way.tags.get("name") or (
                relation.tags.get("name") if relation else None
            )
            side_km = distances[junction] / 1000
            parent.side_tributaries.append(RiverBranch(
                way_id=way.osm_id, kind="tributary", label=label,
                junction_node_id=junction, junction_km=project(side_km),
                junction_lon=dataset.nodes[junction].lon,
                junction_lat=dataset.nodes[junction].lat,
                side_distance_km=side_km, way_ids=[way.osm_id],
                side_route_index=route_index(junction),
                relation_id=relation.osm_id if relation else None,
                wikidata_id=(relation.tags.get("wikidata") if relation else None)
                or way.tags.get("wikidata"),
                river_id=(relation.tags.get("wikidata") or way.tags.get("wikidata") or f"R{relation.osm_id}") if relation else way.tags.get("wikidata"),
                waterway_type=way.tags.get("waterway"),
                path_node_ids=list(way.node_ids),
                name_source="way" if way.tags.get("name") else (
                    "relation" if label else None
                ),
                underground=_branch_is_underground(dataset, way, relation),
            ))
            assigned_ways.add(way.osm_id)
        parent.side_events.sort(key=lambda event: event.km)
        parent.side_tributaries.sort(key=lambda child: child.junction_km)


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


def _find_mouth_receiver(dataset, result, path, relation_index=None):
    """Find the OSM object that receives the target river at its mouth.

    A containing standing-water area takes precedence. Otherwise linear
    waterways are preferred when they continue downstream from the mouth
    node, because their OSM way direction also lets us determine the orographic
    bank. Tagged water areas/coastlines are used as non-directional receivers.
    Multipolygon water relations are considered when one of their member ways
    contains the mouth node.
    """
    mouth = path[0]
    waterbody = find_mouth_waterbody(dataset, mouth)
    if waterbody is not None:
        return waterbody
    target_upstream = path[1] if len(path) > 1 else None
    candidates = []

    for way in dataset.ways.values():
        if way.osm_id in result.main_way_ids or mouth not in way.node_ids:
            continue
        relation = waterway_relation_for_ways(dataset, {way.osm_id}, relation_index)
        relation_tags = relation.tags if relation else {}
        kind = water_kind(way.tags) or water_kind(relation_tags)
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
        # A receiver beginning here is a continuation only when no other
        # external flowing Way reaches this port. A confluence stays lateral.
        external_ways = {
            other.osm_id for other in dataset.ways.values()
            if other.osm_id not in result.main_way_ids
            and mouth in other.node_ids
            and is_flowing_waterway(other.tags, is_main=True)
        } if continues_downstream and index == 0 else set()
        continuation = (continues_downstream and index == 0
                        and external_ways == {way.osm_id})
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
                    connection_kind="continuation" if continuation else None,
                    river_id=(relation_tags.get("wikidata") or way.tags.get("wikidata")
                              or f"R{relation.osm_id}") if relation else way.tags.get("wikidata"),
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
                kind=water_kind(tags),
                bank=None,
                wikidata_id=tags.get("wikidata"),
            )
    return None


def _find_source_continuation(dataset, result, path, relation_index, way_river_ids):
    """Recognise exactly one incoming external waterway ending at the source."""
    source = path[-1]
    external = [way for way in dataset.ways.values()
                if way.osm_id not in result.main_way_ids and source in way.node_ids
                and is_flowing_waterway(way.tags, is_main=True)]
    if len(external) != 1:
        return None
    way = external[0]
    if len(way.node_ids) < 2 or way.node_ids[-1] != source or way.node_ids.count(source) != 1:
        return None
    relation = waterway_relation_for_ways(dataset, {way.osm_id}, relation_index)
    tags = relation.tags if relation else {}
    qid = tags.get("wikidata") or way.tags.get("wikidata")
    return MouthReceiver(
        object_type="way", osm_id=way.osm_id,
        name=way.tags.get("name") or tags.get("name"),
        kind=water_kind(way.tags) or water_kind(tags), wikidata_id=qid,
        river_id=qid or (f"R{relation.osm_id}" if relation else
                         (way_river_ids or {}).get(way.osm_id)),
        connection_kind="continuation",
    )


def build_river_model(dataset, result, wikidata_id, stage_timings=None,
                      way_river_ids=None):
    stage_started = time.perf_counter()

    def mark(stage):
        nonlocal stage_started
        if stage_timings is not None:
            stage_timings[stage] = round(time.perf_counter() - stage_started, 3)
        stage_started = time.perf_counter()

    relation_index = waterway_relation_index(dataset)
    mark("relation_index_seconds")
    main = main_component(result)
    mouth = choose_mouth(main, result.directed_votes)
    path = main_path(main, mouth)
    terminal_context, terminal_diagnostics = returning_waterway_context(
        dataset, result, main, path, relation_index
    )
    parent_way_ids = terminal_context.get("all_parent_way_ids", terminal_context["way_ids"]) if terminal_context else set()
    if terminal_context and path[0] != terminal_context["mouth_node_id"]:
        path.reverse()
        mouth = path[0]
    # Positions on the stem must follow the selected main path. Shorter side
    # routes must not change event order, passage boundaries or river length.
    distances = {mouth: 0.0}
    for downstream, upstream in zip(path, path[1:]):
        distances[upstream] = (distances[downstream]
                               + main[downstream][upstream]["length_m"])
    main_nodes = set(path)
    main_index = {node: index for index, node in enumerate(path)}

    name = wikidata_id
    for relation in dataset.relations.values():
        if relation.tags.get("wikidata") == wikidata_id or f"R{relation.osm_id}" == wikidata_id:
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
    mark("main_path_seconds")

    waterbody_started = time.perf_counter()
    mouth_receiver = _find_mouth_receiver(dataset, result, path, relation_index)
    if terminal_context:
        parent = dataset.relations[terminal_context["relation_id"]]
        receiving_way = next((dataset.ways[wid] for wid in sorted(parent_way_ids)
                              if wid in dataset.ways and path[0] in dataset.ways[wid].node_ids
                              and dataset.ways[wid].node_ids.index(path[0]) + 1 < len(dataset.ways[wid].node_ids)), None)
        mouth_receiver = MouthReceiver(
            object_type="relation", osm_id=parent.osm_id,
            name=parent.tags.get("name"), kind=parent.tags.get("waterway"),
            bank=_receiver_bank(dataset, path[0], path[1], receiving_way) if receiving_way else None,
            wikidata_id=parent.tags.get("wikidata"),
        )
    mark("mouth_receiver_seconds")
    source_waterbody, source_waterbody_candidates = find_source_waterbody(
        dataset,
        result,
        path,
    )
    mark("source_waterbody_seconds")
    passages = find_passages(dataset, path, distances, source_waterbody)
    mark("passages_seconds")
    if stage_timings is not None:
        stage_timings["waterbodies_and_passages_seconds"] = round(
            time.perf_counter() - waterbody_started, 3
        )
    projected_events = _project_network_node_features(
        dataset,
        result,
        path,
        distances,
        events,
    )
    projected_events.extend(project_way_events(
        dataset,
        path,
        distances,
        events,
        passages,
    ))
    projected_events.extend(find_crossings(dataset, path, distances, result.main_way_ids))
    snap_dams_to_passage_boundaries(projected_events, passages)
    mark("events_and_crossings_seconds")
    transfer_branches, transfer_way_ids = find_transfers(
        dataset, result, path, distances, name
    )
    branches, side_stream_way_ids, unresolved_side_stream_components = (
        find_side_networks(
            dataset,
            result,
            path,
            distances,
            name,
            excluded_way_ids=transfer_way_ids | parent_way_ids,
            relation_index=relation_index,
        )
    )
    branches.extend(transfer_branches)
    uncertain_parents = {d["relation_id"] for d in terminal_diagnostics if "relation_id" in d}
    uncertain_parents.update(rid for d in terminal_diagnostics for rid in d.get("relation_ids", []))
    # Do not publish an uncertain parent as a proven full-length side stream.
    # Intermediate contacts and genuinely separate branches stay untouched.
    branches = [b for b in branches if not (
        b.kind == "side_stream" and b.relation_id in uncertain_parents
        and {b.junction_node_id, b.rejoin_node_id} == {path[0], path[-1]}
        and {c.get("node_id") for c in b.connections} <= {path[0], path[-1]}
    )]
    mark("side_networks_seconds")
    for branch in branches:
        branch.underground_sections, branch.underground = (
            _side_underground_sections(dataset, result, branch)
        )
    suppressed_mouth_way_ids = []
    incomplete_side_paths = []
    for way in dataset.ways.values():
        if (
            way.osm_id in result.main_way_ids
            or way.osm_id in parent_way_ids
            or way.osm_id in side_stream_way_ids
            or way.osm_id in transfer_way_ids
            or not is_flowing_waterway(way.tags)
        ):
            continue
        # build_graph ignores zero-length self segments. Use the same ordered
        # route here, without changing OSM data or removing non-adjacent visits.
        node_ids = [node for index, node in enumerate(way.node_ids)
                    if index == 0 or node != way.node_ids[index - 1]]
        classification = classify_branch(node_ids, main_nodes, main_index)
        if not classification:
            continue
        kind, junction, rejoin = classification
        missing_segments = [
            [a, b] for a, b in zip(node_ids, node_ids[1:])
            if not result.graph.has_edge(a, b)
            or way.osm_id not in result.graph[a][b]["way_ids"]
        ] if kind == "side_stream" else []
        incomplete_side_path = bool(missing_segments)
        if incomplete_side_path:
            incomplete_side_paths.append({
                "way_id": way.osm_id, "missing_segments": missing_segments,
                "node_ids": sorted(set(node_ids) - set(dataset.nodes)),
            })
            # A missing segment is not a proven connection between ports.
            # Keep the known contact visible, without a fabricated rejoin.
            kind, rejoin = "waterway_contact", None
        if junction not in distances:
            continue

        if junction == mouth and rejoin is None:
            suppressed_mouth_way_ids.append(way.osm_id)
            continue

        relation = waterway_relation_for_ways(dataset, {way.osm_id}, relation_index)
        way_name = way.tags.get("name")
        relation_name = relation.tags.get("name") if relation else None
        raw_name = way_name or relation_name
        label = raw_name if raw_name and not (kind == "side_stream" and raw_name == name) else None
        name_source = "way" if way_name else ("relation" if relation_name else None)
        qa_flags = []
        if incomplete_side_path:
            qa_flags.append("incomplete_side_stream_path")
        if relation_name and not way_name:
            qa_flags.append("name_from_relation_missing_way_name")
        main_hits = [node_id for node_id in node_ids if node_id in main_nodes]
        if (
            len(set(main_hits)) == 1
            and node_ids.index(main_hits[0]) not in {0, len(node_ids) - 1}
        ):
            qa_flags.append("junction_in_way_interior")
        side = branch_side(dataset, path, junction, node_ids, main_nodes)
        # A single interior contact can be a through-running waterway, not
        # an outlet inferred from the number of mapped nodes on either side.
        if len(set(main_hits)) == 1 and junction not in {path[0], path[-1]}:
            contact_index = node_ids.index(junction)
            if 0 < contact_index < len(node_ids) - 1:
                incoming_side = branch_side(
                    dataset, path, junction,
                    list(reversed(node_ids[:contact_index + 1])), main_nodes,
                )
                outgoing_side = branch_side(
                    dataset, path, junction, node_ids[contact_index:], main_nodes,
                )
                if incoming_side and outgoing_side and incoming_side != outgoing_side:
                    kind = "waterway_contact"
                    side = incoming_side
                    qa_flags = [flag for flag in qa_flags
                                if flag != "junction_in_way_interior"]
        rejoin_km = distances[rejoin] / 1000 if rejoin in distances else None
        connections = []
        if kind == "side_stream":
            connections = directed_side_stream_connections(
                node_ids,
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
                junction_lon=dataset.nodes[junction].lon,
                junction_lat=dataset.nodes[junction].lat,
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
                river_id=(relation.tags.get("wikidata") or way.tags.get("wikidata") or f"R{relation.osm_id}") if relation else way.tags.get("wikidata"),
                path_node_ids=node_ids,
                connections=connections,
                name_source=name_source,
                qa_flags=qa_flags,
                underground=_branch_is_underground(dataset, way, relation),
            )
        )

    mark("branch_classification_seconds")
    attach_side_features(
        dataset, result, branches, main_nodes, [*events.values(), *projected_events],
        relation_index=relation_index, main_passages=passages,
    )
    mark("side_features_seconds")

    source_branches = []
    source_formation_candidates = []
    source_formation_rejected_reason = None
    if source_waterbody is None and not terminal_context:
        (
            source_branches,
            consumed_source_branch_way_ids,
            source_formation_candidates,
            source_formation_rejected_reason,
        ) = find_source_formation(dataset, path, name, wikidata_id, branches)
        if source_branches:
            branches = [
                branch
                for branch in branches
                if branch.way_id not in consumed_source_branch_way_ids
            ]
            events[path[-1]].kind = "formation"

    source_donor = None
    if terminal_context and source_waterbody is None:
        parent = dataset.relations[terminal_context["relation_id"]]
        source_donor = MouthReceiver(
            object_type="relation", osm_id=parent.osm_id,
            name=parent.tags.get("name"), kind=parent.tags.get("waterway"),
            bank=None, wikidata_id=parent.tags.get("wikidata"),
            flow_direction=branch_side(dataset, path, path[-1], terminal_context["route"], main_nodes),
        )
    if source_waterbody is None and not source_branches and not terminal_context:
        donor_branch = terminal_diversion_donor(
            branches, path[-1], path[0], mouth_receiver, name
        )
        if donor_branch is not None:
            source_donor = MouthReceiver(
                object_type="relation", osm_id=donor_branch.relation_id,
                name=donor_branch.label,
                kind=donor_branch.waterway_type or "river", bank=None,
                wikidata_id=donor_branch.wikidata_id,
                flow_direction=(donor_branch.side
                                if donor_branch.side in {"left", "right"} else None),
            )
            branches = [branch for branch in branches if branch is not donor_branch]

    if source_waterbody is None and not source_branches and source_donor is None:
        source_donor = _find_source_continuation(
            dataset, result, path, relation_index, way_river_ids)

    source_kind = (
        ("continuation" if source_donor.connection_kind == "continuation" else "diversion")
        if source_donor is not None
        else
        "waterbody"
        if source_waterbody is not None
        else "confluence"
        if source_branches
        else "point"
    )
    source = describe_source(dataset, path, source_waterbody, source_branches)
    if source_donor is not None:
        source = RiverSource(
            kind=source_kind, object_type=source_donor.object_type,
            osm_id=source_donor.osm_id, name=source_donor.name,
            wikidata_id=source_donor.wikidata_id,
        )

    if way_river_ids:
        if (mouth_receiver and mouth_receiver.object_type == "way"
                and not (mouth_receiver.river_id or mouth_receiver.wikidata_id)):
            mouth_receiver.river_id = way_river_ids.get(mouth_receiver.osm_id)
        for branch in branches:
            if branch.river_id or branch.wikidata_id or branch.relation_id is not None:
                continue
            identities = {
                way_river_ids.get(way_id)
                for way_id in (branch.way_ids or [branch.way_id])
            }
            if len(identities) == 1 and None not in identities:
                branch.river_id = identities.pop()

    model = RiverModel(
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
        source_donor=source_donor,
        source_kind=source_kind,
        source_branches=source_branches,
        passages=passages,
        source=source,
        metadata={
            "main_way_count": len(result.main_way_ids),
            "terminal_parent_connection": ({k:v for k,v in terminal_context.items() if k not in {"way_ids", "all_parent_way_ids", "route"}}
                                           if terminal_context else None),
            "terminal_connection_diagnostics": terminal_diagnostics,
            "underground_main_sections": _main_underground_sections(dataset, result, path, distances),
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
    if incomplete_side_paths:
        model.metadata["incomplete_side_stream_paths"] = incomplete_side_paths
    mark("source_and_finalize_seconds")
    return model

