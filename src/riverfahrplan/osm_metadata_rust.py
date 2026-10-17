"""Native metadata role plans; preserve original tag payloads and key order."""
from .graph_rust import _run


def collect(dataset,model,main_way_ids,*,backend,rust_command,reference,retained_model_key=None):
    if backend not in {'python','rust','compare'}:raise ValueError('unknown OSM metadata backend')
    if backend=='python':return reference()
    def ref(o):return None if o is None else {'object_type':o.object_type,'osm_id':o.osm_id}
    dataset_request={'relations':[{'osm_id':r.osm_id,'wikidata_id':r.tags.get('wikidata') if isinstance(r.tags.get('wikidata'),str) else None} for r in dataset.relations.values()]}
    if retained_model_key is None:
        request={'schema_version':43,**dataset_request,
            'known_objects':{'node':list(dataset.nodes),'way':list(dataset.ways),'relation':list(dataset.relations)},
            'main_way_ids':list(main_way_ids),'model':{
                'wikidata_id':model.wikidata_id,'mouth_node_id':model.mouth_node_id,'source_node_id':model.source_node_id,
                'events':[{k:getattr(e,k) for k in ('object_type','osm_id','node_id','boundary_object_type','boundary_osm_id')} for e in model.events],
                'branches':[{'way_id':b.way_id,'way_ids':b.way_ids,'relation_id':b.relation_id,'junction_node_id':b.junction_node_id,'side_events':[ref(e) for e in b.side_events]} for b in model.branches],
                'passages':[ref(p) for p in model.passages],'mouth_receiver':ref(model.mouth_receiver),
                'source_waterbody':ref(model.source_waterbody),'source_donor':ref(model.source_donor),
                'source_branches':[{k:getattr(b,k) for k in ('way_id','way_ids','relation_id')} for b in model.source_branches]}}
    collections={'node':dataset.nodes,'way':dataset.ways,'relation':dataset.relations}
    roles={'main','event','event_boundary','branch','branch_junction','side_event','passage','mouth_receiver','source_waterbody','source_donor','source_branch'}
    def decode(v):
        if type(v) is not dict or set(v)!={'schema_version','objects'} or type(v['schema_version']) is not int or v['schema_version']!=(90 if retained_model_key is not None else 1) or type(v['objects']) is not list:raise ValueError('invalid OSM metadata response')
        out=[];previous=None
        for o in v['objects']:
            if type(o) is not dict or set(o)!={'object_type','osm_id','roles'} or type(o['object_type']) is not str or o['object_type'] not in collections or type(o['osm_id']) is not int:raise ValueError('invalid metadata identity')
            key=(o['object_type'],o['osm_id'])
            if previous is not None and key<=previous:raise ValueError('invalid metadata order')
            previous=key
            if type(o['roles']) is not list or not o['roles'] or any(type(r) is not str or r not in roles for r in o['roles']) or o['roles']!=sorted(set(o['roles'])):raise ValueError('invalid metadata roles')
            if o['osm_id'] not in collections[o['object_type']]:
                if retained_model_key is not None:continue
                raise ValueError('invalid metadata identity')
            out.append({**o,'tags':dict(collections[o['object_type']][o['osm_id']].tags)})
        return out
    if retained_model_key is None:
        actual=_run(rust_command,'--osm-metadata',request,300,decoder=decode)
    else:
        from .worker_session import RustWorkerSession
        if not isinstance(rust_command,RustWorkerSession):
            raise ValueError('retained model metadata requires a caller-owned worker session')
        actual=decode(rust_command.model_metadata_plan(retained_model_key,model.wikidata_id,dataset_request))
    if backend=='compare':
        expected=reference()
        if actual!=expected:raise ValueError('Rust/Python OSM metadata mismatch')
        return expected
    return actual
