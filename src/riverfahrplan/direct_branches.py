"""Native complete direct branch selection with independently selected tunnels."""
from dataclasses import asdict
import math
from .graph_rust import _run
from .model import RiverBranch


def select_direct_branches(dataset,result,path,distances,main_nodes,main_index,mouth,name,
                          parent_way_ids,side_stream_way_ids,transfer_way_ids,relation_index,*,
                          backend='python',topology_backend='python',underground_flags_backend='python',rust_command=None):
    from .hydrology import _direct_branches_python,_branch_is_underground
    if backend not in {'python','rust','compare'}:raise ValueError('unknown direct branches backend')
    args=(dataset,result,path,distances,main_nodes,main_index,mouth,name,parent_way_ids,side_stream_way_ids,transfer_way_ids,relation_index)
    def reference():return _direct_branches_python(*args,topology_backend=topology_backend,underground_flags_backend=underground_flags_backend,rust_command=rust_command)
    if backend=='python':return reference()
    request={'schema_version':42,'nodes':[{'id':n.osm_id,'lon':n.lon,'lat':n.lat} for n in dataset.nodes.values()],
        'ways':[{'id':w.osm_id,'nodes':w.node_ids,'tags':w.tags} for w in dataset.ways.values()],
        'relations':[{'id':r.osm_id,'tags':r.tags} for r in dataset.relations.values()],
        'memberships':{w:[r.osm_id for r in rs] for w,rs in relation_index.items()},
        'edges':[{'a':a,'b':b,'way_ids':sorted(e['way_ids'])} for a,b,e in result.graph.edges(data=True)],
        'path':path,'main_nodes':list(main_nodes),'main_index':[{'node':n,'index':i} for n,i in main_index.items()],
        'distances':[{'node':n,'distance_m':d} for n,d in distances.items()],'mouth':mouth,'main_name':name,
        'main_way_ids':sorted(result.main_way_ids),'parent_way_ids':sorted(parent_way_ids),
        'side_way_ids':sorted(side_stream_way_ids),'transfer_way_ids':sorted(transfer_way_ids)}
    positions={w:i for i,w in enumerate(dataset.ways)}
    excluded=result.main_way_ids|set(parent_way_ids)|set(side_stream_way_ids)|set(transfer_way_ids)
    def ordered(ids):
        if type(ids) is not list or any(type(w) is not int or w not in positions for w in ids) or len(set(ids))!=len(ids) or any(positions[a]>=positions[b] for a,b in zip(ids,ids[1:])):raise ValueError('invalid direct way order')
    def decode(v):
        if type(v) is not dict or set(v)!={'schema_version','branches','suppressed_mouth_way_ids','incomplete_side_paths'} or type(v['schema_version']) is not int or v['schema_version']!=1 or type(v['branches']) is not list or type(v['incomplete_side_paths']) is not list:raise ValueError('invalid direct branches response')
        ordered(v['suppressed_mouth_way_ids']);branches=[];ids=[]
        for raw in v['branches']:
            if type(raw) is not dict or not set(raw)<=set(RiverBranch.__dataclass_fields__):raise ValueError('invalid direct branch fields')
            b=RiverBranch(**raw)
            if type(b.way_id) is not int or b.way_id not in dataset.ways or b.way_id in excluded:raise ValueError('invalid direct branch identity')
            w=dataset.ways[b.way_id];nodes=[n for i,n in enumerate(w.node_ids) if i==0 or n!=w.node_ids[i-1]]
            if b.kind not in {'tributary','distributary','side_stream','waterway_contact'} or b.way_ids!=[w.osm_id] or b.path_node_ids!=nodes or type(b.junction_node_id) is not int or b.junction_node_id not in main_nodes or b.junction_node_id not in distances:raise ValueError('invalid direct branch route')
            node=dataset.nodes[b.junction_node_id]
            if type(b.junction_km) not in (int,float) or not math.isfinite(b.junction_km) or b.junction_km!=distances[b.junction_node_id]/1000 or b.junction_lon!=node.lon or b.junction_lat!=node.lat or b.side not in {None,'left','right'} or b.underground is not False:raise ValueError('invalid direct branch geometry')
            if b.rejoin_node_id is not None and (type(b.rejoin_node_id) is not int or b.rejoin_node_id not in main_nodes):raise ValueError('invalid direct rejoin')
            expected_km=distances[b.rejoin_node_id]/1000 if b.rejoin_node_id in distances else None
            if b.rejoin_km!=expected_km or b.waterway_type!=w.tags.get('waterway') or b.ref!=w.tags.get('ref'):raise ValueError('invalid direct metadata')
            if b.relation_id is not None and b.relation_id not in {r.osm_id for r in relation_index.get(w.osm_id,())}:raise ValueError('invalid direct relation provenance')
            r=dataset.relations.get(b.relation_id);labels={None,w.tags.get('name'),r.tags.get('name') if r else None}
            if b.label not in labels or b.name_source not in {None,'way','relation'} or type(b.qa_flags) is not list or len(set(b.qa_flags))!=len(b.qa_flags) or any(f not in {'incomplete_side_stream_path','name_from_relation_missing_way_name','junction_in_way_interior'} for f in b.qa_flags):raise ValueError('invalid direct label or QA flags')
            if type(b.connections) is not list or b.kind!='side_stream' and b.connections:raise ValueError('invalid direct ports')
            for c in b.connections:
                if type(c) is not dict or set(c)!={'node_id','km','role'} or type(c['node_id']) is not int or c['node_id'] not in main_nodes or c['role'] not in {'inlet','outlet'} or c['km']!=distances[c['node_id']]/1000:raise ValueError('invalid direct port')
            b.connections = [{key: c[key] for key in ('node_id', 'km', 'role')} for c in b.connections]
            ids.append(w.osm_id);branches.append(b)
        ordered(ids)
        if set(ids)&set(v['suppressed_mouth_way_ids']) or set(v['suppressed_mouth_way_ids'])&excluded:raise ValueError('conflicting direct suppression')
        diag_ids=[]
        for d in v['incomplete_side_paths']:
            if type(d) is not dict or set(d)!={'way_id','missing_segments','node_ids'} or type(d['way_id']) is not int or d['way_id'] not in dataset.ways or type(d['missing_segments']) is not list or not d['missing_segments']:raise ValueError('invalid incomplete direct path')
            w=dataset.ways[d['way_id']];clean=[n for i,n in enumerate(w.node_ids) if i==0 or n!=w.node_ids[i-1]]
            expected=[[a,b] for a,b in zip(clean,clean[1:]) if not result.graph.has_edge(a,b) or w.osm_id not in result.graph[a][b]['way_ids']]
            if d['missing_segments']!=expected or d['node_ids']!=sorted(set(clean)-set(dataset.nodes)):raise ValueError('invalid missing segment evidence')
            diag_ids.append(w.osm_id)
        ordered(diag_ids)
        diagnostics = [{key: d[key] for key in ('way_id', 'missing_segments', 'node_ids')}
                       for d in v['incomplete_side_paths']]
        return branches,v['suppressed_mouth_way_ids'],diagnostics
    actual=_run(rust_command,'--direct-branches',request,300,decoder=decode)
    for branch in actual[0]:branch.underground=_branch_is_underground(dataset,dataset.ways[branch.way_id],dataset.relations.get(branch.relation_id),backend=underground_flags_backend,rust_command=rust_command)
    if backend=='compare':
        expected=reference()
        if actual[1:]!=expected[1:] or [asdict(b) for b in actual[0]]!=[asdict(b) for b in expected[0]]:raise ValueError('Rust/Python direct branches mismatch')
        return expected
    return actual
