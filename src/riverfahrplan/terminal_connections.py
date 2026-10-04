"""Identify a canal's parent river from its two terminal connections."""
import networkx as nx


def returning_canal_context(dataset, result, main, path, relation_index):
    """Require one directed parent river continuing beyond both canal ends.

    Names, relative lengths and undirected reachability are insufficient.
    Additional contacts and ambiguous/reversed parent routes remain explicit
    diagnostics instead of being promoted to a proven source/receiver.
    """
    if not result.main_way_ids or any(dataset.ways[w].tags.get('waterway') != 'canal'
                                       for w in result.main_way_ids if w in dataset.ways):
        return None, []
    ends = {path[0], path[-1]}
    if ends != {n for n, degree in main.degree if degree == 1} or len(ends) != 2:
        return None, []
    terminal_relations = []
    for node in ends:
        found = {}
        for other in result.graph.neighbors(node):
            for wid in result.graph[node][other]['way_ids'] - result.main_way_ids:
                for rel in relation_index.get(wid, ()):
                    if rel.tags.get('waterway') in {'river', 'stream'}:
                        found[rel.osm_id] = rel
        terminal_relations.append(found)
    candidates = set(terminal_relations[0]) & set(terminal_relations[1])
    if candidates:
        from .sources import find_mouth_waterbody
        if any(find_mouth_waterbody(dataset, node) is not None for node in ends):
            return None, []
    matches, diagnostics = [], []
    for rid in sorted(candidates):
        rel = terminal_relations[0][rid]
        way_ids = {int(m['ref']) for m in rel.members if m.get('type') == 'way'
                   and (m.get('role') or '') in {'', 'main_stream'} and m.get('ref') is not None}
        # A parent relation must not also claim the target's own ways.
        if way_ids & result.main_way_ids:
            diagnostics.append({'reason':'overlapping_identity', 'relation_id':rid})
            continue
        graph = nx.DiGraph()
        for wid in way_ids:
            way = dataset.ways.get(wid)
            if way is None or way.tags.get('waterway') not in {'river', 'stream'}:
                continue
            if way.tags.get('wikidata') and way.tags.get('wikidata') != rel.tags.get('wikidata'):
                continue
            graph.add_edges_from((a,b) for a,b in zip(way.node_ids,way.node_ids[1:])
                                 if a != b and a in dataset.nodes and b in dataset.nodes)
        contacts = set(graph) & set(main)
        if contacts != ends:
            diagnostics.append({'reason':'additional_contacts', 'relation_id':rid,
                                'node_ids':sorted(contacts)})
            continue
        a,b = path[0],path[-1]
        ab,ba = nx.has_path(graph,a,b),nx.has_path(graph,b,a)
        if ab == ba:
            diagnostics.append({'reason':'uncertain_parent_direction', 'relation_id':rid})
            continue
        source,mouth = (a,b) if ab else (b,a)
        route = nx.shortest_path(graph,source,mouth)
        # These contacts must lie inside the parent, not define its endpoints.
        if not (set(graph.predecessors(source)) - set(route)) or not (set(graph.successors(mouth)) - set(route)):
            diagnostics.append({'reason':'incomplete_parent_continuation', 'relation_id':rid})
            continue
        matches.append({'relation_id':rid, 'source_node_id':source,
                        'mouth_node_id':mouth, 'way_ids':way_ids, 'route':route})
    if len(matches) == 1 and not diagnostics:
        return matches[0], []
    if len(matches) > 1:
        diagnostics.append({'reason':'multiple_parent_rivers', 'relation_ids':[m['relation_id'] for m in matches]})
    return None, diagnostics
