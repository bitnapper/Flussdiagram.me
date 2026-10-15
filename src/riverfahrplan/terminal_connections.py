"""Identify a distinct waterway's parent river from directed terminal connections."""
import networkx as nx


def returning_waterway_context(dataset, result, main, path, relation_index, *, backend="python", waterbodies_backend="python", rust_command=None):
    """Prove a directed parent, optionally verifying Rust against Python."""
    if backend not in {"python", "rust", "compare"}:
        raise ValueError(f"unknown terminal backend: {backend}")
    if backend == "python":
        return _returning_waterway_context_python(dataset, result, main, path, relation_index)
    from .stem_rust import terminal_context_rust
    actual = terminal_context_rust(dataset, result, main, path, relation_index, command=rust_command, waterbodies_backend=waterbodies_backend)
    if backend == "compare":
        expected = _returning_waterway_context_python(dataset, result, main, path, relation_index)
        if expected != actual:
            raise ValueError("Rust/Python terminal context mismatch")
        return expected
    return actual


def _returning_waterway_context_python(dataset, result, main, path, relation_index):
    """Require one directed parent river continuing beyond both waterway ends.

    Waterway type alone, names, lengths and undirected reachability are insufficient.
    Additional contacts and ambiguous/reversed parent routes remain explicit
    diagnostics instead of being promoted to a proven source/receiver.
    """
    from .graph import is_flowing_waterway
    if not result.main_way_ids or any(
        w not in dataset.ways or not is_flowing_waterway(dataset.ways[w].tags)
        for w in result.main_way_ids
    ):
        return None, []
    # There must be evidence of a separate watercourse identity. Do not infer
    # parenthood for arbitrary unnamed edges that happen to form a loop.
    target_relations = {rel.osm_id: rel for wid in result.main_way_ids
                        for rel in relation_index.get(wid, ())}
    if not target_relations and not any(
        dataset.ways[wid].tags.get('name') or dataset.ways[wid].tags.get('wikidata')
        for wid in result.main_way_ids
    ):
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
        # Suppress the parent's own alternate routes at the terminals too,
        # but never consume an additional intermediate connection.
        parent_way_ids = {int(m['ref']) for m in rel.members
                          if m.get('type') == 'way' and m.get('ref') is not None
                          and int(m['ref']) in dataset.ways
                          and is_flowing_waterway(dataset.ways[int(m['ref'])].tags)
                          and dataset.ways[int(m['ref'])].tags.get('wikidata')
                              in {None, '', rel.tags.get('wikidata')}}
        parent_contacts = {n for wid in parent_way_ids
                           for n in dataset.ways[wid].node_ids if n in main}
        if parent_contacts != ends or parent_way_ids & result.main_way_ids:
            diagnostics.append({'reason':'additional_contacts', 'relation_id':rid,
                                'node_ids':sorted(parent_contacts)})
            continue
        matches.append({'relation_id':rid, 'source_node_id':source,
                        'mouth_node_id':mouth, 'way_ids':way_ids,
                        'all_parent_way_ids':parent_way_ids, 'route':route})
    if len(matches) == 1 and not diagnostics:
        return matches[0], []
    if len(matches) > 1:
        diagnostics.append({'reason':'multiple_parent_rivers', 'relation_ids':[m['relation_id'] for m in matches]})
    return None, diagnostics


def orient_proven_returning_canals(dataset, result, path, graph, relation_index, *, backend="python", waterbodies_backend="python", rust_command=None):
    from .canal_orientation import orient
    return orient(dataset,result,path,graph,relation_index,backend=backend,command=rust_command,
        waterbodies_backend=waterbodies_backend,
        reference=lambda target: _orient_proven_returning_canals_python(dataset,result,path,target,relation_index))


def _orient_proven_returning_canals_python(dataset, result, path, graph, relation_index):
    """Use the same proven parent relation in the inverse river view.

    Only complete, uniquely identified linear canal chains qualify. Correct
    edge directions in this temporary classification graph, preserving the
    raw OSM ways and recording every contradictory way as a QA error.
    """
    from .graph import GraphResult, determine_main_way_ids, edge_key, main_component, main_path
    from .river_identity import relation_river_id, way_only_components
    main_nodes = set(path)
    adjacent = {wid for node in path for other in result.graph.neighbors(node)
                for wid in result.graph[node][other]['way_ids'] - result.main_way_ids
                if wid in dataset.ways and dataset.ways[wid].tags.get('waterway') == 'canal'}
    targets = set()
    uncovered = set()
    for wid in adjacent:
        relations = [rel for rel in relation_index.get(wid, ()) if rel.tags.get('waterway') == 'canal']
        if relations:
            targets.update(relation_river_id(rel) for rel in relations)
        elif dataset.ways[wid].tags.get('wikidata'):
            targets.add(dataset.ways[wid].tags['wikidata'])
        else:
            uncovered.add(wid)
    if uncovered:
        targets.update(rid for rid, ways in way_only_components(dataset, {'canal'}).items() if ways & uncovered)
    diagnostics = []
    available_way_ids = {wid for _a,_b,edge in graph.edges(data=True) for wid in edge["way_ids"]}
    station = {n:i for i,n in enumerate(path)}
    for rid in sorted(targets):
        ids = determine_main_way_ids(dataset, rid)
        edges = {edge_key(a,b) for wid in ids if wid in dataset.ways
                 for a,b in zip(dataset.ways[wid].node_ids, dataset.ways[wid].node_ids[1:])
                 if result.graph.has_edge(a,b)}
        # Reuse the existing graph; never rebuild the whole neighborhood for
        # each adjacent canal when processing a large parent river.
        canal_result = GraphResult(result.graph, result.directed_votes, ids, edges)
        # Excluded transfers must not be silently reintroduced.
        if not ids or ids & result.main_way_ids or not ids <= available_way_ids:
            continue
        if any(dataset.ways[wid].tags.get('wikidata') not in {None, '', rid}
               or {relation_river_id(rel) for rel in relation_index.get(wid, ())
                   if rel.tags.get('waterway') == 'canal'} - {rid}
               for wid in ids):
            continue
        try:
            canal_main = main_component(canal_result)
        except ValueError:
            continue
        used_ids = {wid for _a,_b,edge in canal_main.edges(data=True) for wid in edge["way_ids"] if wid in ids}
        if used_ids != ids or not nx.is_tree(canal_main) or any(degree > 2 for _node,degree in canal_main.degree):
            continue
        endpoints = [n for n,degree in canal_main.degree if degree == 1]
        if len(endpoints) != 2 or set(canal_main) & main_nodes != set(endpoints):
            continue
        canal_path = main_path(canal_main, endpoints[0])
        context, _uncertain = returning_waterway_context(dataset, canal_result, canal_main, canal_path, relation_index)
        if not context or not {w for w in context['way_ids'] if w in dataset.ways} <= result.main_way_ids:
            continue
        source,mouth = context['source_node_id'],context['mouth_node_id']
        if station[source] <= station[mouth]:
            continue
        downstream = list(reversed(main_path(canal_main, mouth)))
        index = {n:i for i,n in enumerate(downstream)}
        diagnostic_start = len(diagnostics)
        for wid in sorted(ids):
            way = dataset.ways.get(wid)
            if way is None:
                continue
            reversed_nodes = {n for a,b in zip(way.node_ids,way.node_ids[1:])
                              if a in index and b in index and index[a] > index[b]
                              for n in (a,b)}
            if reversed_nodes:
                diagnostics.append({'reason':'reversed_canal_way','way_id':wid,'way_ids':[wid],
                                    'node_ids':sorted(reversed_nodes), 'canal_id':rid,
                                    'parent_relation_id':context['relation_id']})
        if len(diagnostics) == diagnostic_start:
            continue
        # Replace only this canal's membership; co-located unrelated edges
        # retain their own mapped direction and identity.
        for a,b in zip(downstream,downstream[1:]):
            edge_ids = canal_main[a][b]['way_ids'] & ids
            for u,v in [(a,b),(b,a)]:
                if graph.has_edge(u,v):
                    remaining = graph[u][v]['way_ids'] - edge_ids
                    if remaining:
                        graph[u][v]['way_ids'] = remaining
                    else:
                        graph.remove_edge(u,v)
            if graph.has_edge(a,b):
                graph[a][b]['way_ids'].update(edge_ids)
            else:
                graph.add_edge(a,b,way_ids=set(edge_ids),length_m=canal_main[a][b]['length_m'])
    return diagnostics
