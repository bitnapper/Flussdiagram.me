"""Directed recognition of side networks connected to a main river."""

import math

import networkx as nx

from .graph import is_flowing_waterway
from .model import RiverBranch
from .water_features import waterway_relation_for_ways


def directed_side_stream_connections(node_ids, main_nodes, distances):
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


def branch_side(dataset, path, junction, node_ids, main_nodes):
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


def find_side_networks(dataset, result, path, distances, river_name):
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
        relation = waterway_relation_for_ways(dataset, outlet_way_ids)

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
                side=branch_side(dataset, path, junction, side_path, main_nodes),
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
