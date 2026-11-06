"""Native selection with a temporary adapter for NetworkX view iteration."""
import math

from importlib.metadata import PackageNotFoundError, version as distribution_version

from .graph_rust import _run
from .native_contracts import ID_ORDER_CONTRACT


def id_order_contract():
    """Versioned compatibility policy for retained native graph selection."""
    import sys
    try:
        version = tuple(int(part) for part in distribution_version('networkx').split('.')[:2])
    except PackageNotFoundError:
        # The worker implements the ordering itself; no Python graph is used.
        version = None
    if (sys.implementation.name != 'cpython' or sys.hash_info.width != 64
            or sys.hash_info.modulus != (1 << 61) - 1
            or not (3, 10) <= sys.version_info[:2] <= (3, 14)
            or (version is not None and not (3, 0) <= version <= (3, 7))):
        raise ValueError('retained main path requires the CPython 64-bit / NetworkX 3.0–3.7 ordering contract')
    return ID_ORDER_CONTRACT


def select_main_path_rust(result, *, command, timeout=300):
    import networkx as nx

    # Reconstruct the ordered main-edge graph; no component/path algorithm here.
    graph = nx.Graph()
    edges = []
    for a, b in result.main_edge_keys:
        if result.graph.has_edge(a, b):
            data = result.graph[a][b]
            graph.add_edge(a, b, **data)
            edges.append({"nodes": [a, b], "length_m": data["length_m"]})

    def decode_components(value):
        if (type(value) is not dict or set(value) != {"schema_version", "components"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["components"]) is not list or not value["components"]):
            raise ValueError("invalid main component schema")
        positions = {}
        views = []
        for index, nodes in enumerate(value["components"]):
            if type(nodes) is not list or not nodes:
                raise ValueError("invalid component nodes")
            members = set()
            for node in nodes:
                if type(node) is not int or node not in graph or node in positions:
                    raise ValueError("invalid component partition")
                members.add(node)
                positions[node] = index
            views.append(graph.subgraph(members))
        if set(positions) != set(graph) or any(positions[a] != positions[b] for a, b in graph.edges):
            raise ValueError("incomplete component partition")
        return views

    views = _run(command, "--main-components", {"schema_version": 8, "edges": edges},
                 timeout, decoder=decode_components)
    # NetworkX's view ordering can depend on component size and Python set order.
    # Expose that compatibility information; selection and sums remain native.
    request = {"schema_version": 9, "components": [
        {"node_order": list(view), "adjacency": [
            [{"node": v, "length_m": data["length_m"]} for v, data in view[u].items()]
            for u in view
        ]} for view in views
    ], "directed_votes": [
        {"nodes": [a, b], "votes": data.get("votes", 1)}
        for a, b, data in result.directed_votes.edges(data=True)
    ], "sum_mode": "compensated" if sum([1e16, 1.0, 1.0]) == 1e16 + 2.0 else "plain"}

    def decode_selection(value):
        keys = {"schema_version", "component_index", "component_weight_m", "mouth_node_id", "path_node_ids"}
        if (type(value) is not dict or set(value) != keys
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["component_index"]) is not int
                or not 0 <= value["component_index"] < len(views)
                or type(value["mouth_node_id"]) is not int
                or type(value["component_weight_m"]) not in (float, int)
                or not math.isfinite(value["component_weight_m"]) or value["component_weight_m"] < 0):
            raise ValueError("invalid main path schema")
        main = views[value["component_index"]].copy()
        path = value["path_node_ids"]
        if (type(path) is not list or not path
                or any(type(node) is not int or node not in main for node in path)
                or len(set(path)) != len(path) or path[0] != value["mouth_node_id"]
                or any(not main.has_edge(a, b) for a, b in zip(path, path[1:]))):
            raise ValueError("invalid main path nodes")
        return main, value["mouth_node_id"], path

    return _run(command, "--main-path", request, timeout, decoder=decode_selection)


def assert_selection_equivalent(expected, actual):
    a, mouth_a, path_a = expected
    b, mouth_b, path_b = actual
    if list(a) != list(b) or mouth_a != mouth_b or path_a != path_b:
        raise ValueError("Rust/Python main selection mismatch: component, mouth or path order")
    for node in a:
        if list(a[node]) != list(b[node]) or any(a[node][v] != b[node][v] for v in a[node]):
            raise ValueError(f"Rust/Python main selection mismatch: adjacency at {node}")
