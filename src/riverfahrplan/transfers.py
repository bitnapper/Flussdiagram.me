"""Recognise directed waterways that transfer water between river systems."""

import networkx as nx

from .graph import GEOD, is_flowing_waterway
from .model import RiverBranch
from .side_networks import branch_side
from .water_features import waterway_relation_for_ways


def _relation_way_ids(dataset, relation):
    return {
        int(member["ref"])
        for member in relation.members
        if member.get("type") == "way"
        and member.get("ref") is not None
        and int(member["ref"]) in dataset.ways
    }


def _relation_graph(dataset, way_ids):
    """Build only mapped Way directions; do not infer or reverse flow."""
    graph = nx.DiGraph()
    for way_id in way_ids:
        way = dataset.ways[way_id]
        if not is_flowing_waterway(way.tags):
            continue
        for first, second in zip(way.node_ids, way.node_ids[1:]):
            a = dataset.nodes.get(first)
            b = dataset.nodes.get(second)
            if a is None or b is None or first == second:
                continue
            length_m = abs(float(GEOD.inv(a.lon, a.lat, b.lon, b.lat)[2]))
            if graph.has_edge(first, second):
                graph[first][second]["way_ids"].add(way_id)
                graph[first][second]["length_m"] = min(
                    graph[first][second]["length_m"], length_m
                )
            else:
                graph.add_edge(
                    first,
                    second,
                    way_ids={way_id},
                    length_m=length_m,
                )
    return graph


def _external_waterway(dataset, node_id, relation_way_ids, main_way_ids):
    """Return the best separate flowing waterway touching an endpoint."""
    candidates = []
    for way in dataset.ways.values():
        if (
            way.osm_id in relation_way_ids
            or way.osm_id in main_way_ids
            or node_id not in way.node_ids
            or not is_flowing_waterway(way.tags, is_main=True)
        ):
            continue
        relation = waterway_relation_for_ways(dataset, {way.osm_id})
        tags = relation.tags if relation else way.tags
        name = tags.get("name") or way.tags.get("name")
        wikidata_id = tags.get("wikidata") or way.tags.get("wikidata")
        candidates.append((
            0 if wikidata_id else 1,
            0 if name else 1,
            way.osm_id,
            {
                "node_id": node_id,
                "object_type": "relation" if relation else "way",
                "osm_id": relation.osm_id if relation else way.osm_id,
                "name": name,
                "wikidata_id": wikidata_id,
                "waterway_type": tags.get("waterway") or way.tags.get("waterway"),
            },
        ))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[:3])
    return candidates[0][3]


def _component_way_ids(graph, nodes):
    way_ids = set()
    for first, second in graph.subgraph(nodes).edges:
        way_ids.update(graph[first][second]["way_ids"])
    return way_ids


def _path_length(graph, node_ids):
    return sum(
        graph[first][second]["length_m"]
        for first, second in zip(node_ids, node_ids[1:])
    )


def _representative_path(graph, target_node, target_role, opposite_connections):
    paths = []
    for connection in opposite_connections:
        endpoint = connection["node_id"]
        try:
            if target_role == "source":
                path = nx.shortest_path(graph, target_node, endpoint, weight="length_m")
            else:
                path = nx.shortest_path(graph, endpoint, target_node, weight="length_m")
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            continue
        paths.append(path)
    return max(paths, key=lambda path: _path_length(graph, path), default=[])


def find_transfers_python(dataset, result, path, distances, river_name, *, topology_backend="python", rust_command=None):
    """Return direct, non-recursive transfers involving the selected river.

    A transfer must connect exactly one point of the selected main path to at
    least one separate flowing waterway in mapped OSM direction.  Relation
    membership and ``destination=*`` are acquisition hints, not proof.
    """
    main_nodes = set(path)
    branches = []
    consumed_way_ids = set()

    for relation in sorted(dataset.relations.values(), key=lambda item: item.osm_id):
        if relation.tags.get("type") != "waterway" and "waterway" not in relation.tags:
            continue
        relation_way_ids = _relation_way_ids(dataset, relation)
        if not relation_way_ids or relation_way_ids <= result.main_way_ids:
            continue
        graph = _relation_graph(dataset, relation_way_ids - result.main_way_ids)
        if not graph:
            continue

        for component_nodes in nx.weakly_connected_components(graph):
            component = graph.subgraph(component_nodes).copy()
            target_contacts = []
            for node_id in component_nodes & main_nodes:
                if any(first not in main_nodes for first, _ in component.in_edges(node_id)):
                    target_contacts.append((node_id, "destination"))
                if any(second not in main_nodes for _, second in component.out_edges(node_id)):
                    target_contacts.append((node_id, "source"))
            # A relation leaving and returning to this main path is a side
            # network. Ambiguous multiple contacts are not guessed here.
            if len(target_contacts) != 1:
                continue
            target_node, target_role = target_contacts[0]

            external_connections = []
            for node_id in sorted(component_nodes):
                roles = []
                if component.in_degree(node_id) == 0:
                    roles.append("source")
                if component.out_degree(node_id) == 0:
                    roles.append("destination")
                if node_id == target_node:
                    roles = [role for role in roles if role != target_role]
                if not roles:
                    continue
                external = _external_waterway(
                    dataset, node_id, relation_way_ids, result.main_way_ids
                )
                if external is not None:
                    external_connections.extend(
                        {**external, "role": role} for role in roles
                    )

            opposite_role = "destination" if target_role == "source" else "source"
            opposite = [
                item for item in external_connections if item["role"] == opposite_role
            ]
            if not opposite:
                continue
            destination = relation.tags.get("destination")
            if destination and target_role == "source" and not any(
                item.get("name") == destination for item in opposite
            ):
                opposite[0]["name"] = opposite[0].get("name") or destination

            representative_path = _representative_path(
                component, target_node, target_role, opposite
            )
            if len(representative_path) < 2:
                continue
            component_way_ids = _component_way_ids(component, component_nodes)
            consumed_way_ids.update(component_way_ids)
            touching_way_ids = {
                way_id
                for way_id in component_way_ids
                if target_node in dataset.ways[way_id].node_ids
            }
            representative_way_id = min(touching_way_ids or component_way_ids)
            way = dataset.ways[representative_way_id]
            raw_name = relation.tags.get("name") or way.tags.get("name")
            label = raw_name if raw_name and raw_name != river_name else None
            branches.append(RiverBranch(
                way_id=representative_way_id,
                way_ids=sorted(component_way_ids),
                relation_id=relation.osm_id,
                wikidata_id=relation.tags.get("wikidata") or way.tags.get("wikidata"),
                river_id=relation.tags.get("wikidata") or way.tags.get("wikidata") or f"R{relation.osm_id}",
                kind="transfer",
                label=label,
                junction_node_id=target_node,
                junction_km=distances[target_node] / 1000,
                junction_lon=dataset.nodes[target_node].lon,
                junction_lat=dataset.nodes[target_node].lat,
                side=branch_side(
                    dataset, path, target_node, representative_path, main_nodes,
                    backend=topology_backend, rust_command=rust_command,
                ),
                waterway_type=relation.tags.get("waterway") or way.tags.get("waterway"),
                ref=relation.tags.get("ref") or way.tags.get("ref"),
                path_node_ids=representative_path,
                path_length_km=_path_length(component, representative_path) / 1000,
                connections=[{
                    "node_id": target_node,
                    "km": distances[target_node] / 1000,
                    "role": "outlet" if target_role == "source" else "inlet",
                }],
                name_source="relation" if relation.tags.get("name") else "way",
                transfer_role=target_role,
                transfer_connections=opposite,
            ))

    return branches, consumed_way_ids


def find_transfers(dataset, result, path, distances, river_name, *, topology_backend="python", backend="python", rust_command=None):
    from .transfers_rust import detect_transfers
    return detect_transfers(dataset,result,path,distances,river_name,backend=backend,rust_command=rust_command,
                            reference=lambda:find_transfers_python(dataset,result,path,distances,river_name,
                                                                  topology_backend=topology_backend,rust_command=rust_command))
