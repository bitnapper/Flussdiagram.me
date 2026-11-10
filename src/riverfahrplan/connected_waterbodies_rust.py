"""Strict native standing-water preparation/ports, with original metadata order."""
import json
import math
import re
from .backend_selection import validate_backend
from .graph_rust import _run, geodesic_runtime_contract
from .passage_polygons import geos_runtime
from .structural_qa_rust import reference_id


def geometry(value):
    if type(value) is not dict or set(value) != {'type','coordinates'} or value['type'] not in {'Polygon','MultiPolygon'}:
        raise ValueError('invalid standing-water geometry')
    def coordinates(v):
        if type(v) is not list: raise ValueError('invalid waterbody coordinate structure')
        if len(v)==2 and all(type(n) in (int,float) for n in v):
            if not all(math.isfinite(n) for n in v): raise ValueError('nonfinite waterbody output')
        else:
            for p in v: coordinates(p)
    coordinates(value['coordinates'])
    return {'type':value['type'],'coordinates':value['coordinates']}


def _request(mode):
    library, version = geos_runtime()
    return {'schema_version':54,'mode':mode,'geos_library':library,'geos_version':version}


def _execute(request, command, decoder):
    def decode(value):
        if type(value) is not dict or set(value)!={'schema_version','result'} or type(value['schema_version']) is not int or value['schema_version']!=1:
            raise ValueError('invalid standing-water response')
        return decoder(value['result'])
    return _run(command,'--connected-waterbodies',request,300,decoder=decode)


def _check_compare(actual, expected, label):
    # Preserve object and coordinate order; tuple/list transport is the only conversion.
    if json.dumps(actual, ensure_ascii=False, separators=(',', ':'), allow_nan=False) != json.dumps(expected, ensure_ascii=False, separators=(',', ':'), allow_nan=False):
        raise ValueError(f'Rust/Python standing-water {label} mismatch')


def _preparation_dataset(dataset, rivers):
    """Keep only objects read by standing-water preparation, in source order."""
    from .connected_waterbodies import _kind
    from .osm import OsmDataset

    if not rivers:
        return OsmDataset()
    relations = {key: relation for key, relation in dataset.relations.items()
                 if _kind(relation.tags) and relation.tags.get('type') == 'multipolygon'}
    # Include all member roles, even unknown ones: the existing native reader
    # checks their boundary completeness before attempting polygon assembly.
    required_ways = {reference_id(member.get('ref')) for relation in relations.values()
                     for member in relation.members if member.get('type') == 'way'}
    required_ways.update(way_id for river in rivers
                         for way_id in river['properties'].get('osm_way_ids', []))
    ways = {key: way for key, way in dataset.ways.items()
            if key in required_ways or (_kind(way.tags) and len(way.node_ids) >= 4
                                      and way.node_ids[0] == way.node_ids[-1])}
    required_nodes = {node_id for way in ways.values() for node_id in way.node_ids}
    nodes = {key: node for key, node in dataset.nodes.items() if key in required_nodes}
    return OsmDataset(nodes=nodes, ways=ways, relations=relations)


def prepare(dataset, catalogue, successful_ids, *, backend, rust_command, reference, native_dataset_key=None):
    from .connected_waterbodies import _kind
    from .worker_session import RustWorkerSession
    validate_backend(backend,rust_command)
    if native_dataset_key is not None and (backend != 'rust' or not isinstance(rust_command, RustWorkerSession)):
        raise ValueError('retained waterbody preparation requires Rust and a caller-owned session')
    request=_request('prepare')
    rivers=[f for f in catalogue['features']
            if (f['properties'].get('river_id') or f['properties'].get('wikidata_id')) in successful_ids
            and f.get('geometry')]
    request.update(geodesic_runtime=geodesic_runtime_contract(),sum_mode='compensated' if sum([1e16,1.,1.])==1e16+2. else 'plain',
        catalogue={**catalogue,'features':rivers},successful_ids=sorted(successful_ids))
    if native_dataset_key is None:
        scoped = _preparation_dataset(dataset, rivers)
        def coordinate(v): return v if math.isfinite(v) else None
        request.update(
            nodes=[{'id':key,'lon':coordinate(n.lon),'lat':coordinate(n.lat)} for key,n in scoped.nodes.items()],
            # Candidate tags remain complete for provenance validation.
            ways=[{'key':key,'id':w.osm_id,'nodes':w.node_ids,'tags':w.tags if _kind(w.tags) else {}}
                  for key,w in scoped.ways.items()],
            relations=[{'id':r.osm_id,'tags':r.tags,'members':[{'object_type':m.get('type'),'reference':reference_id(m.get('ref')),'role':m.get('role')} for m in r.members]} for r in scoped.relations.values()])
    known={'way':{w.osm_id:w for w in dataset.ways.values()},'relation':{r.osm_id:r for r in dataset.relations.values()}}
    model_fields=('entity_kind','river_id','wikidata_id','name','waterbody_kind','area_m2','perimeter_m','connections','metadata','events','branches','passages','source_branches')
    props_fields=('entity_kind','feature_type','river_id','wikidata_id','name','diagram_available','detail_available','geometry_complete','waterway_types','osm_relation_ids','osm_way_ids')
    def decode(value):
        if type(value) is not dict or set(value)!={'records','findings','fallback'} or type(value['records']) is not list or type(value['findings']) is not list or type(value['fallback']) is not dict:
            raise ValueError('invalid native waterbody plan')
        fallback={}
        for f in rivers:
            identity=f['properties'].get('river_id') or f['properties'].get('wikidata_id')
            if identity in successful_ids and f.get('geometry'):
                fallback[identity]=f['geometry']
        if fallback!=value['fallback']:raise ValueError('invalid native river geometry provenance')
        records=[];ids=[]
        for record in value['records']:
            if type(record) is not dict or set(record)!={'model','feature','geojson'}:raise ValueError('invalid waterbody record')
            m=record['model'];f=record['feature'];g=record['geojson']
            if type(m) is not dict or set(m)!=set(model_fields) or m['entity_kind']!='waterbody' or type(m['river_id']) is not str or not re.fullmatch(r'(?:Q[1-9][0-9]*|[RW]-?\d+)',m['river_id']):raise ValueError('invalid waterbody model identity')
            if m['waterbody_kind'] not in {'lake','pond','reservoir','basin','water'} or any(type(m[k]) not in (int,float) or not math.isfinite(m[k]) or m[k]<0 for k in ('area_m2','perimeter_m')):raise ValueError('invalid standing-water measurements')
            if type(m['metadata']) is not dict or set(m['metadata'])!={'osm_objects'} or type(m['metadata']['osm_objects']) is not list or not m['metadata']['osm_objects']:raise ValueError('invalid waterbody objects')
            objects=[]
            for o in m['metadata']['osm_objects']:
                if type(o) is not dict or set(o)!={'object_type','osm_id','tags','roles'} or o['object_type'] not in known or type(o['osm_id']) is not int or o['osm_id'] not in known[o['object_type']] or o['roles']!=['main'] or o['tags']!=known[o['object_type']][o['osm_id']].tags:raise ValueError('invalid waterbody object provenance')
                objects.append({'object_type':o['object_type'],'osm_id':o['osm_id'],'tags':known[o['object_type']][o['osm_id']].tags,'roles':['main']})
            if type(m['connections']) is not list or not m['connections']:raise ValueError('invalid waterbody connections')
            connections=[]
            for c in m['connections']:
                if type(c) is not dict or set(c)!={'river_id','name'} or c['river_id'] not in fallback:raise ValueError('invalid waterbody river contact')
                connections.append({'river_id':c['river_id'],'name':c['name']})
            if [c['river_id'] for c in connections]!=sorted({c['river_id'] for c in connections}):raise ValueError('invalid waterbody contact order')
            if type(f) is not dict or set(f)!={'type','id','bbox','geometry','properties'} or f['type']!='Feature' or f['id']!=m['river_id'] or type(f['properties']) is not dict or set(f['properties'])!=set(props_fields):raise ValueError('invalid waterbody feature')
            p=f['properties']
            if p['river_id']!=m['river_id'] or p['wikidata_id']!=m['wikidata_id'] or p['name']!=m['name'] or p['waterway_types']!=[m['waterbody_kind']] or p['entity_kind']!='waterbody' or p['feature_type']!='waterbody':raise ValueError('invalid waterbody feature identity')
            for key,kind in [('osm_relation_ids','relation'),('osm_way_ids','way')]:
                if p[key]!=sorted(o['osm_id'] for o in objects if o['object_type']==kind):raise ValueError('invalid waterbody feature OSM ids')
            if type(f['bbox']) is not list or len(f['bbox'])!=4 or any(type(n) not in (int,float) or not math.isfinite(n) for n in f['bbox']):raise ValueError('invalid waterbody bbox')
            if type(g) is not dict or set(g)!={'type','schema_version','bbox','features'} or g['type']!='FeatureCollection' or type(g['schema_version']) is not int or g['schema_version']!=2 or g['bbox']!=f['bbox'] or g['features']!=[f]:raise ValueError('invalid waterbody GeoJSON')
            model={key:m[key] for key in model_fields};model['connections']=connections;model['metadata']={'osm_objects':objects}
            feature={'type':'Feature','id':f['id'],'bbox':f['bbox'],'geometry':geometry(f['geometry']),'properties':{key:p[key] for key in props_fields}}
            records.append({'model':model,'feature':feature,'geojson':{'type':'FeatureCollection','schema_version':2,'bbox':f['bbox'],'features':[feature]}});ids.append(m['river_id'])
        if ids!=sorted(set(ids)):raise ValueError('invalid waterbody order')
        findings=[]
        for f in value['findings']:
            if type(f) is not dict or set(f)!={'code','object_type','osm_id','name','detail'} or f['object_type'] not in known or f['osm_id'] not in known[f['object_type']] or f['code'] not in {'waterbody_geometry_error','nonfinite_waterbody_coordinates'} or type(f['detail']) is not str:raise ValueError('invalid native waterbody diagnostic')
            findings.append({key:f[key] for key in ('code','object_type','osm_id','name','detail')})
        return {'records':records,'findings':findings,'fallback':fallback}
    if native_dataset_key is None:
        actual=_execute(request,rust_command,decode)
    else:
        value=rust_command.dataset_waterbody_prepare(native_dataset_key,request)
        if (type(value) is not dict or set(value) != {'schema_version','key','plan'}
                or type(value['schema_version']) is not int or value['schema_version'] != 109
                or value['key'] != native_dataset_key):
            raise ValueError('invalid retained standing-water response')
        try:
            actual=decode(value['plan'])
        except (ValueError, TypeError, KeyError) as error:
            raise ValueError(f'invalid retained standing-water plan: {error}') from error
    if backend=='compare':_check_compare(actual,reference(),'preparation')
    return actual


def decode_ports(value, model, allowed):
    if type(value) is not dict or set(value)!={'data','primary','reason'} or value['reason'] not in {'single_outflow','unique_through_watercourse','ambiguous_outflows','no_proven_outflow'}:raise ValueError('invalid native waterbody ports')
    d=value['data'];fields=('name','river_id','area_m2','waterbody_kind','center','ports')
    if type(d) is not dict or set(d)!=set(fields) or any(d[k]!=model.get(k) for k in fields[:4]) or type(d['center']) is not list or len(d['center'])!=2 or type(d['ports']) is not list:raise ValueError('invalid native diagram data')
    pfields=('river_id','name','direction','evidence','lon','lat','shore_order');decoded=[]
    for p in d['ports']:
        if type(p) is not dict or set(p)!=set(pfields) or p['river_id'] not in allowed or p['direction'] not in {'inflow','outflow','unknown'} or p['evidence'] not in {'directed_boundary_crossing','source_waterbody','mouth_receiver','boundary_contact','boundary_overlap','connected_catalogue_without_directed_port'} or any(type(p[k]) not in (int,float) or not math.isfinite(p[k]) for k in ('lon','lat')):raise ValueError('invalid native directed port')
        rank = p['shore_order']
        if rank is not None and (type(rank) is not int or not 0 <= rank < len(d['ports'])):
            raise ValueError('invalid native shoreline order')
        decoded.append({k:p[k] for k in pfields})
    if value['primary'] is not None and value['primary'] not in {p['river_id'] for p in decoded if p['direction']=='outflow'}:raise ValueError('invalid primary outflow')
    data={k:d[k] for k in fields};data['ports']=decoded
    return data,value['primary'],value['reason']


def ports(model, geojson, rivers, fallback, *, backend, rust_command, reference):
    validate_backend(backend,rust_command)
    request=_request('ports');request.update(model=model,geometry=geojson,rivers=[{'connection':c,'model':m,'geojson':g,'fallback':fallback.get(c['river_id'])} for c,m,g in rivers])
    actual=_execute(request,rust_command,lambda value: decode_ports(value,model,{c['river_id'] for c,m,g in rivers}))
    if backend=='compare':_check_compare(actual,reference(),'ports')
    return actual


def measure(geometries, *, backend, rust_command, reference):
    validate_backend(backend,rust_command)
    request=_request('measure');request.update(geometry={'type':'GeometryCollection','geometries':geometries},geodesic_runtime=geodesic_runtime_contract())
    def decode(value):
        if type(value) is not dict or set(value)!={'geometry','perimeter_m'} or type(value['perimeter_m']) not in (int,float) or not math.isfinite(value['perimeter_m']) or value['perimeter_m']<0:raise ValueError('invalid native waterbody refresh metrics')
        return geometry(value['geometry']),value['perimeter_m']
    actual=_execute(request,rust_command,decode)
    if backend=='compare':_check_compare(actual,reference(),'refresh')
    return actual
