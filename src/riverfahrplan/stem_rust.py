"""Reference adapter for directed terminal proof and ordered stem positions."""
import math

from .graph_rust import _run


def terminal_context_rust(dataset, result, main, path, relation_index, *, command, timeout=300, waterbodies_backend="python"):
    terminal_ways = [list({wid for other in result.graph.neighbors(node)
                          for wid in result.graph[node][other]['way_ids'] - result.main_way_ids})
                     for node in (path[0], path[-1])]
    indexed_ways = set(result.main_way_ids).union(*terminal_ways)
    relations = {rel.osm_id: rel for wid in indexed_ways for rel in relation_index.get(wid, ())}
    records = []
    needed_ways = set(indexed_ways)
    for rel in relations.values():
        # Preserve Python-set iteration of relation members for equal-hop routes.
        members = {int(m['ref']) for m in rel.members
                   if m.get('type') == 'way' and m.get('ref') is not None}
        main_members = {int(m['ref']) for m in rel.members
                        if m.get('type') == 'way' and (m.get('role') or '') in {'', 'main_stream'}
                        and m.get('ref') is not None}
        records.append({'id': rel.osm_id, 'tags': rel.tags,
                        'main_way_ids': list(main_members), 'member_way_ids': list(members)})
        needed_ways.update(members)
    ways = [dataset.ways[wid] for wid in needed_ways if wid in dataset.ways]
    request = {'schema_version': 10, 'path': list(path), 'main_nodes': list(main),
               'main_edges': [[a, b] for a, b in main.edges],
               'main_way_ids': list(result.main_way_ids), 'terminal_way_ids': terminal_ways,
               'existing_nodes': list({n for w in ways for n in w.node_ids if n in dataset.nodes}),
               'ways': [{'id': w.osm_id, 'nodes': w.node_ids, 'tags': w.tags} for w in ways],
               'relations': records, 'memberships': [
                   {'way_id': wid, 'relation_ids': list(dict.fromkeys(r.osm_id for r in relation_index.get(wid, ())))}
                   for wid in indexed_ways]}

    def ids(value):
        return (type(value) is list and all(type(n) is int for n in value)
                and value == sorted(set(value)))

    def decode(value):
        if (type(value) is not dict or set(value) != {'schema_version', 'has_candidates', 'context', 'diagnostics'}
                or type(value['schema_version']) is not int or value['schema_version'] != 1
                or type(value['has_candidates']) is not bool or type(value['diagnostics']) is not list):
            raise ValueError('invalid terminal schema')
        context, diagnostics = value['context'], value['diagnostics']
        diagnostic_keys = {
            'overlapping_identity': {'reason', 'relation_id'},
            'additional_contacts': {'reason', 'relation_id', 'node_ids'},
            'uncertain_parent_direction': {'reason', 'relation_id'},
            'incomplete_parent_continuation': {'reason', 'relation_id'},
            'multiple_parent_rivers': {'reason', 'relation_ids'},
        }
        for item in diagnostics:
            if (type(item) is not dict or type(item.get('reason')) is not str
                    or set(item) != diagnostic_keys.get(item['reason'])):
                raise ValueError('invalid terminal diagnostic')
            if 'relation_id' in item and (type(item['relation_id']) is not int or item['relation_id'] not in relations):
                raise ValueError('unknown diagnostic relation')
            if 'node_ids' in item and (not ids(item['node_ids']) or not set(item['node_ids']) <= set(main)):
                raise ValueError('invalid diagnostic contacts')
            if 'relation_ids' in item and (not ids(item['relation_ids']) or len(item['relation_ids']) < 2
                                           or not set(item['relation_ids']) <= relations.keys()):
                raise ValueError('invalid diagnostic relations')
        if context is not None:
            if (type(context) is not dict or set(context) != {'relation_id', 'source_node_id', 'mouth_node_id',
                                                               'way_ids', 'all_parent_way_ids', 'route'}
                    or type(context['relation_id']) is not int or context['relation_id'] not in relations
                    or any(type(context[k]) is not int for k in ('source_node_id', 'mouth_node_id'))
                    or {context['source_node_id'], context['mouth_node_id']} != {path[0], path[-1]}
                    or not ids(context['way_ids']) or not ids(context['all_parent_way_ids'])
                    or not set(context['all_parent_way_ids']) <= set(dataset.ways)
                    or type(context['route']) is not list or len(context['route']) < 2
                    or any(type(n) is not int or n not in dataset.nodes for n in context['route'])
                    or len(set(context['route'])) != len(context['route'])
                    or context['route'][0] != context['source_node_id']
                    or context['route'][-1] != context['mouth_node_id'] or diagnostics):
                raise ValueError('invalid terminal context')
            member_ids = {int(m['ref']) for m in relations[context['relation_id']].members
                          if m.get('type') == 'way' and m.get('ref') is not None}
            if not set(context['way_ids']).union(context['all_parent_way_ids']) <= member_ids:
                raise ValueError('unknown parent way')
            rel = relations[context['relation_id']]
            main_members = {int(m['ref']) for m in rel.members
                            if m.get('type') == 'way' and (m.get('role') or '') in {'', 'main_stream'}
                            and m.get('ref') is not None}
            route_edges = {(a, b) for wid in main_members if wid in dataset.ways
                           for way in [dataset.ways[wid]]
                           if way.tags.get('waterway') in {'river', 'stream'}
                           and (not way.tags.get('wikidata') or way.tags.get('wikidata') == rel.tags.get('wikidata'))
                           for a, b in zip(way.node_ids, way.node_ids[1:])
                           if a != b and a in dataset.nodes and b in dataset.nodes}
            if (set(context['way_ids']) != main_members
                    or any((a, b) not in route_edges for a, b in zip(context['route'], context['route'][1:]))):
                raise ValueError('invalid parent route')
            context = {**{key: context[key] for key in ('relation_id', 'source_node_id', 'mouth_node_id', 'way_ids', 'all_parent_way_ids', 'route')}, 'way_ids': set(context['way_ids']),
                       'all_parent_way_ids': set(context['all_parent_way_ids'])}
        if not value['has_candidates'] and (context is not None or diagnostics):
            raise ValueError('terminal result without candidates')
        diagnostics = [{key: item[key] for key in ('reason', 'relation_id', 'node_ids', 'relation_ids') if key in item}
                       for item in diagnostics]
        return value['has_candidates'], context, diagnostics

    candidates, context, diagnostics = _run(command, '--terminal-context', request, timeout, decoder=decode)
    # The independently selected standing-water boundary overrides both matches
    # and diagnostics whenever any parent candidate exists, exactly as Python.
    if candidates:
        from .sources import find_mouth_waterbody
        if any(find_mouth_waterbody(dataset, node, backend=waterbodies_backend, rust_command=command) is not None for node in {path[0], path[-1]}):
            return None, []
    return context, diagnostics


def stem_positions_python(main, path, terminal_context):
    path = list(path)
    if terminal_context and path[0] != terminal_context['mouth_node_id']:
        path.reverse()
    distances = {path[0]: 0.0}
    for downstream, upstream in zip(path, path[1:]):
        distances[upstream] = distances[downstream] + main[downstream][upstream]['length_m']
    return path, distances


def stem_positions(main, path, terminal_context, *, backend='python', rust_command=None):
    if backend not in {'python', 'rust', 'compare'}:
        raise ValueError(f'unknown stem backend: {backend}')
    if backend == 'python':
        return stem_positions_python(main, path, terminal_context)
    request = {'schema_version': 11, 'path': list(path),
               'edge_lengths_m': [main[a][b]['length_m'] for a, b in zip(path, path[1:])],
               'terminal_mouth_node_id': terminal_context['mouth_node_id'] if terminal_context else None}

    def decode(value):
        if (type(value) is not dict or set(value) != {'schema_version', 'path_node_ids', 'distances_m'}
                or type(value['schema_version']) is not int or value['schema_version'] != 1
                or type(value['path_node_ids']) is not list or type(value['distances_m']) is not list
                or any(type(n) is not int for n in value['path_node_ids'])
                or value['path_node_ids'] not in (list(path), list(reversed(path)))
                or (terminal_context and value['path_node_ids'][0] != terminal_context['mouth_node_id'])
                or (not terminal_context and value['path_node_ids'] != list(path))
                or len(value['distances_m']) != len(path)
                or any(type(n) not in (int, float) or not math.isfinite(n) or n < 0 for n in value['distances_m'])
                or value['distances_m'][0] != 0.0
                or any(a > b for a, b in zip(value['distances_m'], value['distances_m'][1:]))):
            raise ValueError('invalid stem positions')
        return value['path_node_ids'], dict(zip(value['path_node_ids'], value['distances_m']))

    actual = _run(rust_command, '--stem-positions', request, 300, decoder=decode)
    if backend == 'compare':
        expected = stem_positions_python(main, path, terminal_context)
        if expected != actual or list(expected[1]) != list(actual[1]):
            raise ValueError('Rust/Python stem positions mismatch')
        return expected
    return actual
