"""Directed recognition of side networks connected to a main river."""

import math

import networkx as nx

from .graph import is_flowing_waterway
from .model import RiverBranch
from .water_features import waterway_relation_for_ways, waterway_relation_index
from .terminal_connections import orient_proven_returning_canals


def directed_side_stream_connections_python(node_ids, main_nodes, distances):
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


def branch_side_python(dataset, path, junction, node_ids, main_nodes):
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


def directed_side_stream_connections(node_ids, main_nodes, distances, *, backend="python", rust_command=None):
    from .branch_topology import select
    return select("connections", node_ids, main_nodes, distances=distances, backend=backend,
                  rust_command=rust_command,
                  reference=lambda: directed_side_stream_connections_python(node_ids, main_nodes, distances))


def branch_side(dataset, path, junction, node_ids, main_nodes, *, backend="python", rust_command=None):
    from .branch_topology import select
    return select("side", node_ids, main_nodes, dataset=dataset, path=path, junction=junction,
                  backend=backend, rust_command=rust_command,
                  reference=lambda: branch_side_python(dataset, path, junction, node_ids, main_nodes))


def _non_main_waterway_graph_python(dataset, result, excluded_way_ids=()):
    """Return fetched non-main waterways in their mapped OSM flow direction."""
    graph = nx.DiGraph()
    for way in dataset.ways.values():
        if (
            way.osm_id in result.main_way_ids
            or way.osm_id in excluded_way_ids
            or not is_flowing_waterway(way.tags)
        ):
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


def _non_main_waterway_graph(dataset, result, excluded_way_ids=(), *, backend="python", rust_command=None):
    from .side_paths_rust import graph
    return graph(dataset, result, excluded_way_ids, backend=backend, rust_command=rust_command,
                 reference=lambda: _non_main_waterway_graph_python(dataset, result, excluded_way_ids))


def _directed_side_paths(graph, main_nodes, *, backend="python", rust_command=None):
    from .side_paths_rust import paths
    return paths(graph, main_nodes, backend=backend, rust_command=rust_command,
                 reference=lambda: _directed_side_paths_python(graph, main_nodes))


def _path_way_ids(graph, node_ids):
    way_ids = set()
    for a, b in zip(node_ids, node_ids[1:]):
        way_ids.update(graph[a][b]["way_ids"])
    return way_ids


def _path_length_m(graph, node_ids):
    return sum(graph[a][b]["length_m"] for a, b in zip(node_ids, node_ids[1:]))


def _directed_side_paths_python(graph, main_nodes):
    """Return downstream paths from main-river outlets to later main inlets."""
    alternative_limit = 16
    diagnostics = []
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
    # A second route between the same ports is part of the side network too.
    # Restrict the search to small acyclic interiors; mapped cycles and very
    # large fetched networks must not cause unbounded simple-path enumeration.
    for (outlet, inlet), primary in list(shortest_by_ports.items()):
        starts = [b for a, b in outlets if a == outlet]
        ends = [a for a, b in inlets if b == inlet]
        relevant = set()
        for start in starts:
            if start in interior:
                relevant.update(nx.descendants(interior, start) | {start})
        reachable = set()
        reverse = interior.reverse(copy=False)
        for end in ends:
            if end in interior:
                reachable.update(nx.descendants(reverse, end) | {end})
        inner = interior.subgraph(relevant & reachable)
        diagnostic = {
            "outlet_node_id": outlet,
            "inlet_node_id": inlet,
            "node_count": len(inner),
            "node_ids": sorted({outlet, inlet, *inner.nodes}),
            "way_ids": sorted(set().union(*(
                graph[a][b]["way_ids"]
                for a, b in graph.subgraph({outlet, inlet, *inner.nodes}).edges
            ))),
        }
        if len(inner) > 80:
            diagnostics.append({**diagnostic, "reason": "too_large", "limit": 80})
            continue
        if not nx.is_directed_acyclic_graph(inner):
            diagnostics.append({**diagnostic, "reason": "cycle"})
            continue
        alternatives = []
        truncated = False
        for start in starts:
            for end in ends:
                if start not in inner or end not in inner:
                    continue
                for middle in nx.all_simple_paths(inner, start, end, cutoff=80):
                    nodes = [outlet, *middle, inlet]
                    if nodes == primary["nodes"] or nodes in (item["nodes"] for item in alternatives):
                        continue
                    if len(alternatives) >= alternative_limit:
                        truncated = True
                        break
                    alternatives.append({
                        "nodes": nodes, "outlet": outlet, "inlet": inlet,
                        "length_m": _path_length_m(graph, nodes),
                    })
                if truncated:
                    break
            if truncated:
                break
        primary["alternatives"] = alternatives
        if truncated:
            diagnostics.append({
                **diagnostic,
                "reason": "path_limit",
                "limit": alternative_limit,
            })
    return list(shortest_by_ports.values()), diagnostics


def _group_overlapping_paths_python(candidates):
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


def _group_overlapping_paths(candidates, *, backend="python", rust_command=None):
    from .side_groups import group_paths
    return group_paths(candidates, backend=backend, rust_command=rust_command,
                       reference=lambda: _group_overlapping_paths_python(candidates))


def side_network_metadata_python(dataset, graph, paths, river_name, relation_index):
    primary_way_ids = set().union(*(
        _path_way_ids(graph, candidate["nodes"]) for candidate in paths
    ))
    outlet_way_ids = set().union(*(
        graph[candidate["nodes"][0]][candidate["nodes"][1]]["way_ids"]
        for candidate in paths
    ))
    relation = waterway_relation_for_ways(dataset, outlet_way_ids, relation_index)
    relation_ways = ({member["ref"] for member in relation.members
                      if member.get("type") == "way"} if relation else set())
    # A named relation must describe the whole returning route. Otherwise
    # unrelated spillways/tributaries become a side network carrying the
    # relation's name and identity. Preserve their individual main contacts.
    if relation_ways:
        paths = [candidate for candidate in paths
                 if _path_way_ids(graph, candidate["nodes"]) <= relation_ways]
        if not paths:
            return {"paths": [], "alternatives": [], "way_ids": set(), "outlet_way_ids": set(), "relation": relation, "published": False}
        primary_way_ids = set().union(*(
            _path_way_ids(graph, candidate["nodes"]) for candidate in paths
        ))
        outlet_way_ids = set().union(*(
            graph[candidate["nodes"][0]][candidate["nodes"][1]]["way_ids"]
            for candidate in paths
        ))
    # Only routes sharing the identified side waterway may join it.
    # A crossing tributary from the downloaded neighborhood is not an
    # alternate branch merely because it reaches the same two ports.
    alternatives = []
    for candidate in paths:
        for alternate in candidate.get("alternatives", []):
            alt_ways = _path_way_ids(graph, alternate["nodes"])
            if relation_ways and not alt_ways <= relation_ways:
                continue
            if not relation_ways and not alt_ways <= primary_way_ids:
                continue
            alternatives.append(alternate)
    way_ids = set()
    for candidate in [*paths, *alternatives]:
        way_ids.update(_path_way_ids(graph, candidate["nodes"]))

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
        return {"paths": paths, "alternatives": alternatives, "way_ids": way_ids, "outlet_way_ids": outlet_way_ids, "relation": relation, "published": False}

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

    return {"paths": paths, "alternatives": alternatives, "way_ids": way_ids,
            "outlet_way_ids": outlet_way_ids, "relation": relation, "published": True,
            "label": label, "name_source": name_source, "waterway_type": waterway_type,
            "ref": ref, "wikidata_id": branch_wikidata_id}


def side_network_metadata(dataset, graph, paths, river_name, relation_index, *, backend="python", rust_command=None):
    from .side_metadata import select_metadata
    return select_metadata(dataset, graph, paths, river_name, relation_index,
                           backend=backend, rust_command=rust_command,
                           reference=lambda: side_network_metadata_python(dataset, graph, paths, river_name, relation_index))


def side_network_routes_python(graph, paths, alternatives, main_index, distances):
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
    representative_nodes = representative_path["nodes"]
    representative_distances = {representative_nodes[0]: 0.0}
    for a, b in zip(representative_nodes, representative_nodes[1:]):
        representative_distances[b] = (representative_distances[a]
                                        + graph[a][b]["length_m"])
    side_paths = []
    seen = set()
    for alternate in alternatives:
        nodes = alternate["nodes"]
        different = [index for index, node in enumerate(nodes)
                     if node not in representative_distances]
        if not different or different[0] == 0 or different[-1] == len(nodes) - 1:
            continue
        start, end = nodes[different[0] - 1], nodes[different[-1] + 1]
        if start not in representative_distances or end not in representative_distances:
            continue
        if representative_distances[start] >= representative_distances[end]:
            continue
        segment = nodes[nodes.index(start):nodes.index(end) + 1]
        primary_segment = representative_nodes[
            representative_nodes.index(start):representative_nodes.index(end) + 1
        ]
        if segment == primary_segment:
            continue
        ids = sorted(_path_way_ids(graph, segment))
        identity = (start, end, tuple(ids))
        if identity in seen:
            continue
        seen.add(identity)
        side_paths.append({
            "node_ids": segment, "way_ids": ids,
            "start_node_id": start, "end_node_id": end,
            "start_distance_km": representative_distances[start] / 1000,
            "end_distance_km": representative_distances[end] / 1000,
        })

    return {"connections": connections, "junction": junction, "rejoin": rejoin,
            "representative_path": representative_path, "side_path": side_path, "side_paths": side_paths}


def side_network_routes(graph, paths, alternatives, main_index, distances, *, backend="python", rust_command=None):
    from .side_routes import assemble_routes
    return assemble_routes(graph, paths, alternatives, main_index, distances,
                           backend=backend, rust_command=rust_command,
                           reference=lambda: side_network_routes_python(graph, paths, alternatives, main_index, distances))


def find_side_networks(
    dataset,
    result,
    path,
    distances,
    river_name,
    excluded_way_ids=(),
    relation_index=None,
    *, backend="python", topology_backend="python", groups_backend="python", metadata_backend="python", routes_backend="python", canal_backend="python", waterbodies_backend="python", rust_command=None,
):
    """Build directed side networks from main-river outlets to main inlets.

    Purely undirected connections are deliberately ignored. A tributary such
    as the Sieber may be topologically connected to an upstream ditch system,
    but it is not a side stream unless the mapped Way directions form one
    continuous downstream route from and back to the main river. A proven
    returning canal may use its parent's direction in the temporary graph;
    contradictory raw canal Ways are reported separately as QA errors.
    """
    graph = _non_main_waterway_graph(dataset, result, excluded_way_ids, backend=backend, rust_command=rust_command)
    relation_index = relation_index if relation_index is not None else waterway_relation_index(dataset)
    direction_diagnostics = orient_proven_returning_canals(dataset, result, path, graph, relation_index, backend=canal_backend, waterbodies_backend=waterbodies_backend, rust_command=rust_command)
    main_nodes = set(path)
    main_index = {node: index for index, node in enumerate(path)}
    branches = []
    consumed_way_ids = set()
    candidates, unresolved_components = _directed_side_paths(graph, main_nodes, backend=backend, rust_command=rust_command)
    unresolved_components.extend(direction_diagnostics)

    for group in _group_overlapping_paths(candidates, backend=groups_backend, rust_command=rust_command):
        selection = side_network_metadata(dataset, graph, group["paths"], river_name, relation_index,
                                          backend=metadata_backend, rust_command=rust_command)
        consumed_way_ids.update(selection["way_ids"])
        if not selection["published"]:
            continue
        paths, alternatives = selection["paths"], selection["alternatives"]
        way_ids, outlet_way_ids = selection["way_ids"], selection["outlet_way_ids"]
        relation = selection["relation"]
        label, name_source = selection["label"], selection["name_source"]
        waterway_type, ref = selection["waterway_type"], selection["ref"]
        branch_wikidata_id = selection["wikidata_id"]

        route_plan = side_network_routes(graph, paths, alternatives, main_index, distances,
                                         backend=routes_backend, rust_command=rust_command)
        connections, junction, rejoin = route_plan["connections"], route_plan["junction"], route_plan["rejoin"]
        representative_path, side_path = route_plan["representative_path"], route_plan["side_path"]
        side_paths = route_plan["side_paths"]

        branches.append(
            RiverBranch(
                way_id=min(outlet_way_ids or way_ids),
                way_ids=sorted(way_ids),
                relation_id=relation.osm_id if relation else None,
                wikidata_id=branch_wikidata_id,
                river_id=branch_wikidata_id or (f"R{relation.osm_id}" if relation else None),
                kind="side_stream",
                label=label,
                junction_node_id=junction,
                junction_km=distances[junction] / 1000,
                junction_lon=dataset.nodes[junction].lon,
                junction_lat=dataset.nodes[junction].lat,
                side=branch_side(dataset, path, junction, side_path, main_nodes, backend=topology_backend, rust_command=rust_command),
                rejoin_node_id=rejoin,
                rejoin_km=distances[rejoin] / 1000,
                waterway_type=waterway_type,
                ref=ref,
                path_node_ids=representative_path["nodes"],
                path_length_km=representative_path["length_m"] / 1000,
                side_paths=side_paths,
                connections=connections,
                name_source=name_source,
            )
        )

    return branches, consumed_way_ids, unresolved_components
