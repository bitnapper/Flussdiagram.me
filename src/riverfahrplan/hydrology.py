import math

from .graph import choose_mouth, distances_from_mouth, main_component, main_path
from .model import RiverBranch, RiverEvent, RiverModel


EVENT_TAGS = {
    ("waterway", "weir"): "Wehr",
    ("waterway", "dam"): "Staudamm",
    ("waterway", "waterfall"): "Wasserfall",
    ("waterway", "rapids"): "Stromschnellen",
    ("waterway", "lock_gate"): "Schleusentor",
    ("waterway", "sluice_gate"): "Schütz",
    ("waterway", "floodgate"): "Fluttor",
    ("waterway", "fish_pass"): "Fischpass",
    ("barrier", "weir"): "Wehr",
    ("barrier", "dam"): "Staudamm",
    ("natural", "spring"): "Quelle",
}


def classify_branch(node_ids, main_nodes, main_index):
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
    name = tags.get("name")
    for (key, value), label in EVENT_TAGS.items():
        if tags.get(key) == value:
            return label, f"{label}: {name}" if name else label
    if "ford" in tags:
        return "ford", f"Furt: {name}" if name else "Furt"
    if name:
        return "named_point", name
    return None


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

    def add(node, kind, label):
        if node not in distances:
            return
        km = distances[node] / 1000
        if node in events:
            if label not in events[node].label:
                events[node].label += " · " + label
        else:
            events[node] = RiverEvent(node, km, kind, label)

    add(path[0], "mouth", "Mündung")
    add(path[-1], "source", "Quelle / oberes Ende")
    for node in path:
        event = tagged_event(dataset.nodes[node].tags)
        if event:
            add(node, *event)

    branches = []
    branch_junction_nodes = set()
    for way in dataset.ways.values():
        if way.osm_id in result.main_way_ids or "waterway" not in way.tags:
            continue
        classification = classify_branch(way.node_ids, main_nodes, main_index)
        if not classification:
            continue
        kind, junction, rejoin = classification
        if junction not in distances:
            continue

        label = (
            way.tags.get("name")
            or way.tags.get("ref")
            or way.tags.get("waterway")
            or f"OSM-Way {way.osm_id}"
        )
        side = _branch_side(dataset, path, junction, way.node_ids, main_nodes)
        rejoin_km = distances[rejoin] / 1000 if rejoin in distances else None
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
            )
        )
        branch_junction_nodes.add(junction)
        if rejoin is not None:
            branch_junction_nodes.add(rejoin)

        if kind == "tributary":
            add(junction, kind, "Zufluss: " + label)
        elif kind == "distributary":
            add(junction, kind, "Abfluss: " + label)
        else:
            add(junction, kind, "Seitenarm: " + label)

    # A generic junction is useful only when no named/known branch already explains it.
    for node in path:
        if result.graph.degree(node) > 2 and node not in branch_junction_nodes:
            add(node, "junction", "Verzweigung")

    return RiverModel(
        wikidata_id=wikidata_id,
        name=name,
        mouth_node_id=path[0],
        source_node_id=path[-1],
        main_length_km=distances[path[-1]] / 1000,
        main_path=path,
        events=sorted(events.values(), key=lambda event: event.km),
        branches=sorted(branches, key=lambda branch: branch.junction_km),
        metadata={
            "main_way_count": len(result.main_way_ids),
            "node_count": result.graph.number_of_nodes(),
            "edge_count": result.graph.number_of_edges(),
        },
    )
