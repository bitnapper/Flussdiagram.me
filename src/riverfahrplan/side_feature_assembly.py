"""Native side-feature plans with independent geometry and tunnel selectors."""
from copy import deepcopy
from dataclasses import asdict
import math
from .graph_rust import _run
from .model import RiverEvent, RiverBranch
from .path_events import feature_rules
from .water_features import water_area_event_kind


def schema(v, keys):
    if type(v) is not dict or set(v)!={'schema_version',*keys} or type(v['schema_version']) is not int or v['schema_version']!=1:
        raise ValueError('invalid side assembly response')
    return v


def finite(v):
    return type(v) in (int,float) and math.isfinite(v)


def event(v):
    if type(v) is not dict or set(v)!=set(RiverEvent.__dataclass_fields__):raise ValueError('invalid assembled event fields')
    if (not finite(v['km']) or any(type(v[k]) is not str for k in ('kind','label','object_type'))
            or any(v[k] is not None and type(v[k]) is not int for k in ('node_id','osm_id','boundary_osm_id','side_route_index'))
            or type(v['matched_node_ids']) is not list or any(type(n) is not int for n in v['matched_node_ids'])
            or type(v['matched_km_range']) is not list or len(v['matched_km_range']) not in (0,2)
            or any(not finite(k) for k in v['matched_km_range'])
            or (v['side_distance_km'] is not None and not finite(v['side_distance_km']))):raise ValueError('invalid assembled event')
    return RiverEvent(**v)


def distances(rows):
    if type(rows) is not list:raise ValueError('invalid side distances')
    out={}
    for d in rows:
        if type(d) is not dict or set(d)!={'node','distance_m'} or type(d['node']) is not int or d['node'] in out or not finite(d['distance_m']):raise ValueError('invalid side distance')
        out[d['node']]=d['distance_m']
    return out


def permutation(order, kms):
    if type(order) is not list or any(type(i) is not int for i in order) or sorted(order)!=list(range(len(kms))):raise ValueError('invalid side feature permutation')
    keys=[(kms[i],i) for i in order]
    if any(a>b for a,b in zip(keys,keys[1:])):raise ValueError('invalid stable side feature order')


def native(dataset,result,branches,main_nodes,main_events,relation_index,main_passages,*,command,passages_backend,polygons_backend,underground_flags_backend,structure_backend,crossings_backend):
    from .water_features import waterway_relation_index
    from .passages import WaterAreaCandidates,find_passages,project_way_events
    from .crossings import find_crossings
    from .hydrology import _branch_is_underground
    index=relation_index if relation_index is not None else waterway_relation_index(dataset)
    assigned={(e.object_type,e.osm_id if e.osm_id is not None else e.node_id) for e in main_events}
    assigned.update((p.object_type,p.osm_id) for p in main_passages)
    identities=[{'object_type':t,'osm_id':i} for t,i in assigned]
    orders=[]
    event_owner_ids={};child_owner_ids={};event_owners=[];child_owners=[]
    for i,b in enumerate(branches):
        event_owners.append(event_owner_ids.setdefault(id(b.side_events),i))
        child_owners.append(child_owner_ids.setdefault(id(b.side_tributaries),i))
        nodes=set(b.path_node_ids[1:-1])
        nodes.update(n for r in b.side_paths for n in r['node_ids'][1:-1])
        orders.append(list(nodes))
    def port(c):
        n=c['node_id']
        if type(n) is int and not -(2**63)<=n<2**63:n=str(n)
        return {'node_id':n,'role':c['role'],'km':c['km']}
    request={'schema_version':41,'mode':'prepare',
        'nodes':[{'id':n.osm_id,'lon':n.lon,'lat':n.lat,'tags':n.tags} for n in dataset.nodes.values()],
        'ways':[{'id':w.osm_id,'nodes':w.node_ids,'tags':w.tags} for w in dataset.ways.values()],
        'relations':[{'id':r.osm_id,'tags':r.tags} for r in dataset.relations.values()],
        'memberships':{w:[r.osm_id for r in rs] for w,rs in index.items()},
        'edges':[{'a':a,'b':b,'length_m':e['length_m']} for a,b,e in result.graph.edges(data=True)],
        'main_nodes':list(main_nodes),'main_way_ids':sorted(result.main_way_ids),'side_node_orders':orders,
        'event_owners':event_owners,'child_owners':child_owners,
        'parents':[{'kind':b.kind,'way_ids':b.way_ids,'relation_id':b.relation_id,'path':b.path_node_ids,
            'side_paths':[{k:r[k] for k in ('node_ids','start_distance_km','end_distance_km')} for r in b.side_paths],
            'connections':[port(c) for c in b.connections],
            'existing_event_kms':[e.km for e in b.side_events],'existing_child_kms':[c.junction_km for c in b.side_tributaries]} for b in branches],
        'assigned_events':identities,'feature_specs':feature_rules(),
        'sum_mode':'compensated' if sum([1e16,1.,1.])==1e16+2. else 'plain'}
    children={}
    point_kinds={s['kind'] for s in request['feature_specs']}|{v['kind'] for s in request['feature_specs'] for v in s['variants']}
    def decode_prepare(v):
        schema(v,{'frames'})
        if type(v['frames']) is not list:raise ValueError('invalid side assembly frames')
        previous=-1
        for f in v['frames']:
            keys={'parent_index','event_owner','child_owner','side_nodes','distances','total_m','outlet_km','inlet_km','side_paths','routes','point_events','children','existing_event_kms','existing_child_kms'}
            if type(f) is not dict or set(f)!=keys or type(f['parent_index']) is not int or not previous<f['parent_index']<len(branches):raise ValueError('invalid side parent index')
            i=f['parent_index'];previous=i;b=branches[i]
            if type(f['event_owner']) is not int or type(f['child_owner']) is not int or f['event_owner']!=event_owners[i] or f['child_owner']!=child_owners[i]:raise ValueError('invalid side list ownership')
            if b.kind!='side_stream' or len(b.path_node_ids)<3 or f['side_nodes']!=orders[i] or not finite(f['total_m']) or not f['total_m'] or not finite(f['outlet_km']) or not finite(f['inlet_km']):raise ValueError('invalid prepared side spine')
            dist=distances(f['distances'])
            if not set(f['side_nodes'])<=set(dist) or not set(dist)<=set(dataset.nodes):raise ValueError('invalid prepared side distance nodes')
            if f['side_paths']!=request['parents'][i]['side_paths'] or f['existing_event_kms']!=request['parents'][i]['existing_event_kms'] or f['existing_child_kms']!=request['parents'][i]['existing_child_kms']:raise ValueError('invalid side frame history')
            route_nodes=[b.path_node_ids,*[r['node_ids'] for r in b.side_paths]]
            if type(f['routes']) is not list or len(f['routes'])!=len(route_nodes):raise ValueError('invalid side geometry routes')
            for r,nodes in zip(f['routes'],route_nodes):
                if type(r) is not dict or set(r)!={'node_ids','total_m','from_mouth'} or r['node_ids']!=nodes or not finite(r['total_m']) or set(distances(r['from_mouth']))!=set(nodes):raise ValueError('invalid side route geometry')
            if type(f['point_events']) is not list or type(f['children']) is not list:raise ValueError('invalid side feature records')
            seen=set()
            for raw in f['point_events']:
                e=event(raw)
                if e.object_type!='node' or e.kind not in point_kinds or e.node_id!=e.osm_id or e.node_id not in f['side_nodes'] or e.node_id in seen or e.label!=dataset.nodes[e.node_id].tags.get('name',''):raise ValueError('invalid side point provenance')
                seen.add(e.node_id)
            new_children=[]
            for raw in f['children']:
                if type(raw) is not dict or not set(raw)<=set(RiverBranch.__dataclass_fields__):raise ValueError('invalid side tributary fields')
                child=RiverBranch(**raw)
                way=dataset.ways.get(child.way_id)
                if (child.kind!='tributary' or way is None or child.way_ids!=[way.osm_id] or child.path_node_ids!=way.node_ids
                        or not way.node_ids or child.junction_node_id!=way.node_ids[-1] or child.junction_node_id not in f['side_nodes']
                        or not finite(child.junction_km) or child.underground is not False
                        or child.relation_id is not None and child.relation_id not in dataset.relations):raise ValueError('invalid side tributary provenance')
                new_children.append(child)
            children[i]=new_children
        return v['frames']
    frames=_run(command,'--side-feature-assembly',request,300,decoder=decode_prepare)
    external=[];candidates=None;allowed={};allowed_kinds={};allowed_labels={}
    for f in frames:
        i=f['parent_index'];parent=branches[i];dist=distances(f['distances'])
        node_events={e['node_id']:event(e) for e in f['point_events']}
        waters=[];projected=[]
        if candidates is None:candidates=WaterAreaCandidates(dataset)
        for route in f['routes']:
            nodes=route['node_ids']
            water=find_passages(dataset,list(reversed(nodes)),distances(route['from_mouth']),None,
                candidates=candidates.for_path(nodes),backend=passages_backend,polygons_backend=polygons_backend,rust_command=command)
            waters.append([asdict(p) for p in water])
            projected.extend(project_way_events(dataset,nodes,dist,node_events,[],backend=structure_backend,rust_command=command))
            projected.extend(find_crossings(dataset,nodes,dist,set(parent.way_ids),backend=crossings_backend,rust_command=command))
        external.append({'parent_index':i,'passages':waters,'projected_events':[asdict(e) for e in projected]})
        allowed[i]={(e['object_type'],e['osm_id']) for e in f['point_events']}|{(p['object_type'],p['osm_id']) for route in waters for p in route}|{(e.object_type,e.osm_id) for e in projected}
        allowed_kinds[i]={};allowed_labels[i]={}
        evidence=[(e['object_type'],e['osm_id'],e['kind'],e['label']) for e in f['point_events']]
        evidence.extend((p['object_type'],p['osm_id'],water_area_event_kind(p['kind']) or 'waterbody',
            p['label'] or ('' if water_area_event_kind(p['kind']) else p['kind']))
            for route in waters for p in route
            if (p['kind'] in {'lake','pond','reservoir','basin','water'} or water_area_event_kind(p['kind']))
            and p['upstream_km']>p['downstream_km'])
        evidence.extend((e.object_type,e.osm_id,e.kind,e.label) for e in projected)
        for t,oid,kind,label in evidence:
            allowed_kinds[i].setdefault((t,oid),set()).add(kind)
            allowed_labels[i].setdefault((t,oid),set()).add(label)
        for child in children[i]:
            child.underground=_branch_is_underground(dataset,dataset.ways[child.way_id],dataset.relations.get(child.relation_id),backend=underground_flags_backend,rust_command=command)
    decoded_events={}
    def decode_finish(v):
        schema(v,{'plans'})
        if type(v['plans']) is not list or len(v['plans'])!=len(frames):raise ValueError('incomplete side assembly plans')
        seen=set(assigned)
        event_state={};child_state={}
        for p,f in zip(v['plans'],frames):
            if type(p) is not dict or set(p)!={'parent_index','events','event_order','child_order'} or type(p['parent_index']) is not int or p['parent_index']!=f['parent_index'] or type(p['events']) is not list:raise ValueError('invalid side assembly plan')
            i=p['parent_index'];new=[]
            for raw in p['events']:
                e=event(raw);identity=(e.object_type,e.osm_id)
                if identity not in allowed[i] or e.kind not in allowed_kinds[i].get(identity,set()) or e.label not in allowed_labels[i].get(identity,set()) or identity in seen or e.side_distance_km is None or e.side_route_index is not None and not 0<=e.side_route_index<len(branches[i].side_paths):raise ValueError('invalid side feature association')
                seen.add(identity);new.append(e)
            all_events=event_state.setdefault(f['event_owner'],branches[i].side_events.copy())+new
            all_children=child_state.setdefault(f['child_owner'],branches[i].side_tributaries.copy())+children[i]
            permutation(p['event_order'],[e.km for e in all_events])
            permutation(p['child_order'],[b.junction_km for b in all_children])
            event_state[f['event_owner']]=[all_events[j] for j in p['event_order']]
            child_state[f['child_owner']]=[all_children[j] for j in p['child_order']]
            decoded_events[i]=new
        return v['plans']
    plans=_run(command,'--side-feature-assembly',{'schema_version':41,'mode':'finish','frames':frames,
        'external':external,'assigned_events':identities},300,decoder=decode_finish)
    for p in plans:
        i=p['parent_index'];parent=branches[i]
        events=parent.side_events+decoded_events[i];tribs=parent.side_tributaries+children[i]
        parent.side_events[:]=[events[j] for j in p['event_order']]
        parent.side_tributaries[:]=[tribs[j] for j in p['child_order']]


def attach(dataset,result,branches,main_nodes,main_events,relation_index,main_passages,*,backend,command,reference,**selectors):
    if backend not in {'python','rust','compare'}:raise ValueError('unknown side feature assembly backend')
    if backend=='python':return reference(branches)
    if backend=='rust':return native(dataset,result,branches,main_nodes,main_events,relation_index,main_passages,command=command,**selectors)
    clone=deepcopy(branches)
    native(dataset,result,clone,main_nodes,main_events,relation_index,main_passages,command=command,**selectors)
    reference(branches)
    if [asdict(b) for b in clone]!=[asdict(b) for b in branches]:raise ValueError('Rust/Python side feature assembly mismatch')
