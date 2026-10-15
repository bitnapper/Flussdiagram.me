"""Native inverse-canal proof with ordered temporary graph edit replay."""
import math
from .graph_rust import _run
from .graph import GraphResult, edge_key
from .main_path_rust import select_main_path_rust


def _schema(v, keys):
    if type(v) is not dict or set(v) != {'schema_version', *keys} or type(v['schema_version']) is not int or v['schema_version'] != 1:
        raise ValueError('invalid canal orientation response')
    return v


def _ids(v):
    return type(v) is list and all(type(i) is int for i in v) and v == sorted(set(v))


def _edges(graph):
    return [{'a': a, 'b': b, 'length_m': e['length_m'], 'way_ids': sorted(e['way_ids'])}
            for a, b, e in graph.edges(data=True)]


def _forced_path(main, start, command):
    request = {'schema_version': 39, 'forced_mouth': start, 'components': [{
        'node_order': list(main), 'adjacency': [[{'node': v, 'length_m': e['length_m']}
        for v, e in main[u].items()] for u in main]}], 'directed_votes': [],
        'sum_mode': 'compensated' if sum([1e16, 1., 1.]) == 1e16 + 2. else 'plain'}
    def decode(v):
        _schema(v, {'component_index', 'component_weight_m', 'mouth_node_id', 'path_node_ids'})
        p = v['path_node_ids']
        if (type(v['component_index']) is not int or v['component_index'] != 0
                or type(v['mouth_node_id']) is not int or v['mouth_node_id'] != start
                or type(v['component_weight_m']) not in (int, float) or not math.isfinite(v['component_weight_m'])
                or type(p) is not list or not p or p[0] != start or len(set(p)) != len(p)
                or any(type(n) is not int or n not in main for n in p)
                or any(not main.has_edge(a,b) for a,b in zip(p,p[1:]))):
            raise ValueError('invalid forced canal path')
        return p
    return _run(command, '--main-path', request, 300, decoder=decode)


def orient_native(dataset, result, path, graph, relation_index, *, command, waterbodies_backend):
    from .terminal_connections import returning_waterway_context
    ways = [{'id': w.osm_id, 'nodes': w.node_ids, 'tags': w.tags,
             'name_key': (w.tags.get('name') or '').strip().casefold()} for w in dataset.ways.values()]
    relations = [{'id': r.osm_id, 'tags': r.tags, 'members': [{
        'type': m.get('type', ''), 'ref': int(m['ref']) if m.get('ref') is not None else None,
        'role': m.get('role') or ''} for m in r.members]} for r in dataset.relations.values()]
    request = {'schema_version': 40, 'mode': 'prepare', 'ways': ways, 'relations': relations,
        'memberships': {w: list(dict.fromkeys(r.osm_id for r in rs)) for w, rs in relation_index.items()},
        'main_way_ids': sorted(result.main_way_ids), 'main_path': path, 'result_edges': _edges(result.graph),
        'available_way_ids': sorted({w for _, _, e in graph.edges(data=True) for w in e['way_ids']})}
    def decode_candidates(v):
        _schema(v, {'candidates'})
        if type(v['candidates']) is not list: raise ValueError('invalid canal candidates')
        previous = None
        for c in v['candidates']:
            if (type(c) is not dict or set(c) != {'canal_id','way_ids','main_way_parts','edge_pairs'}
                    or type(c['canal_id']) is not str or (previous is not None and c['canal_id'] <= previous)
                    or not _ids(c['way_ids']) or not c['way_ids'] or not set(c['way_ids']) <= set(dataset.ways)
                    or set(c['way_ids']) & result.main_way_ids): raise ValueError('invalid canal identity')
            previous = c['canal_id']
            parts = c['main_way_parts']
            if parts is not None:
                if type(parts) is not dict or set(parts) != {'direct','included','excluded'} or any(type(a) is not list or any(type(i) is not int for i in a) or len(set(a)) != len(a) for a in parts.values()):
                    raise ValueError('invalid canal identity history')
                ids = (set(parts['direct']) - set(parts['excluded'])) | set(parts['included'])
                if ids != set(c['way_ids']): raise ValueError('invalid canal identity parts')
            pairs = c['edge_pairs']
            if type(pairs) is not list or any(type(p) is not list or len(p) != 2 or any(type(n) is not int for n in p) or p[0]>=p[1] for p in pairs): raise ValueError('invalid canal edges')
            expected = {edge_key(a,b) for wid in c['way_ids'] for a,b in zip(dataset.ways[wid].node_ids,dataset.ways[wid].node_ids[1:]) if result.graph.has_edge(a,b)}
            if pairs != [list(p) for p in sorted(expected)]: raise ValueError('invalid canal edge evidence')
        return v['candidates']
    candidates = _run(command, '--canal-orientation', request, 300, decoder=decode_candidates)
    diagnostics = []
    for c in candidates:
        parts = c['main_way_parts']
        ids = set(c['way_ids']) if parts is None else (set(parts['direct']) - set(parts['excluded'])) | set(parts['included'])
        # Recreate only interpreter set/view history; selection stays native.
        edges = {edge_key(a,b) for wid in ids for a,b in zip(dataset.ways[wid].node_ids,dataset.ways[wid].node_ids[1:]) if result.graph.has_edge(a,b)}
        if not edges: continue
        canal_result = GraphResult(result.graph, result.directed_votes, ids, edges)
        main, _, _ = select_main_path_rust(canal_result, command=command)
        def decode_inspect(v):
            _schema(v, {'eligible','endpoints'})
            if type(v['eligible']) is not bool or type(v['endpoints']) is not list: raise ValueError('invalid canal eligibility')
            endpoints = [n for n,d in main.degree if d==1]
            if v['endpoints'] != (endpoints if v['eligible'] else []): raise ValueError('invalid canal endpoints')
            if v['eligible'] and (len(endpoints)!=2 or set(main)&set(path)!=set(endpoints)): raise ValueError('invalid canal contacts')
            return v['endpoints']
        endpoints = _run(command, '--canal-orientation', {'schema_version':40,'mode':'inspect',
            'way_ids':sorted(ids),'main_nodes':path,'node_order':list(main),'edges':_edges(main)},300,decoder=decode_inspect)
        if not endpoints: continue
        canal_path = _forced_path(main, endpoints[0], command)
        if len(canal_path)<2: continue
        context, _ = returning_waterway_context(dataset, canal_result, main, canal_path, relation_index,
            backend='rust', waterbodies_backend=waterbodies_backend, rust_command=command)
        if not context: continue
        upstream = _forced_path(main, context['mouth_node_id'], command)
        finish = {'schema_version':40,'mode':'finish','canal_id':c['canal_id'],'way_ids':sorted(ids),
            'ways':ways,'main_way_ids':sorted(result.main_way_ids),'main_path':path,
            'context':{k: sorted(context[k]) if k=='way_ids' else context[k] for k in ('relation_id','source_node_id','mouth_node_id','way_ids')},
            'upstream_path':upstream,'edges':_edges(main)}
        def decode_finish(v):
            _schema(v, {'diagnostics','edits','downstream'})
            if any(type(v[k]) is not list for k in ('diagnostics','edits','downstream')): raise ValueError('invalid canal edit plan')
            if v['downstream'] not in ([],list(reversed(upstream))): raise ValueError('invalid canal direction')
            previous = None
            for d in v['diagnostics']:
                if (type(d) is not dict or set(d)!={'reason','way_id','way_ids','node_ids','canal_id','parent_relation_id'}
                        or d['reason']!='reversed_canal_way' or type(d['way_id']) is not int or d['way_id'] not in ids
                        or d['way_ids'] != [d['way_id']] or not _ids(d['node_ids']) or not d['node_ids']
                        or not set(d['node_ids'])<=set(dataset.ways[d['way_id']].node_ids)&set(upstream)
                        or d['canal_id']!=c['canal_id'] or d['parent_relation_id']!=context['relation_id']
                        or (previous is not None and d['way_id']<=previous)): raise ValueError('invalid canal diagnostic')
                previous = d['way_id']
            pairs = list(zip(v['downstream'],v['downstream'][1:])) if v['diagnostics'] else []
            if len(v['edits']) != len(pairs): raise ValueError('incomplete canal edits')
            for e,(a,b) in zip(v['edits'],pairs):
                if (type(e) is not dict or set(e)!={'a','b','way_ids','length_m'} or type(e['a']) is not int or type(e['b']) is not int
                        or (e['a'],e['b'])!=(a,b) or not main.has_edge(a,b) or not _ids(e['way_ids'])
                        or set(e['way_ids'])!=main[a][b]['way_ids']&ids
                        or type(e['length_m']) not in (int,float) or not math.isfinite(e['length_m']) or e['length_m']!=main[a][b]['length_m']):
                    raise ValueError('invalid canal edge edit')
            return v
        plan = _run(command, '--canal-orientation', finish, 300, decoder=decode_finish)
        diagnostics.extend({key: d[key] for key in ('reason', 'way_id', 'way_ids', 'node_ids', 'canal_id', 'parent_relation_id')}
                           for d in plan['diagnostics'])
        for e in plan['edits']:
            a,b=e['a'],e['b']; edge_ids=main[a][b]['way_ids']&ids
            for u,v in ((a,b),(b,a)):
                if graph.has_edge(u,v):
                    remaining=graph[u][v]['way_ids']-edge_ids
                    if remaining:graph[u][v]['way_ids']=remaining
                    else:graph.remove_edge(u,v)
            if graph.has_edge(a,b):graph[a][b]['way_ids'].update(edge_ids)
            else:graph.add_edge(a,b,way_ids=set(edge_ids),length_m=e['length_m'])
    return diagnostics


def orient(dataset,result,path,graph,relation_index,*,backend,command,waterbodies_backend,reference):
    if backend not in {'python','rust','compare'}:raise ValueError('unknown canal orientation backend')
    if backend=='python':return reference(graph)
    if backend=='rust':return orient_native(dataset,result,path,graph,relation_index,command=command,waterbodies_backend=waterbodies_backend)
    clone=graph.copy()
    for a,b,e in graph.edges(data=True):clone[a][b]['way_ids']=e['way_ids'].copy()
    actual=orient_native(dataset,result,path,clone,relation_index,command=command,waterbodies_backend=waterbodies_backend)
    expected=reference(graph)
    if actual!=expected or list(graph)!=list(clone) or list(graph.edges(data=True))!=list(clone.edges(data=True)) or any(list(graph[n])!=list(clone[n]) or list(graph.predecessors(n))!=list(clone.predecessors(n)) for n in graph):
        raise ValueError('Rust/Python inverse canal orientation mismatch')
    return expected
