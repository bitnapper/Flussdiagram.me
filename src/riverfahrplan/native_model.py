"""Complete native hydrology; Python acquires, transports and restores records."""
from contextlib import nullcontext, contextmanager
import sys
import time
from uuid import uuid4
from .worker_session import RustWorkerSession
from .graph_rust import _decode
from .model import RiverModel


def _record(value,keys):
    return {**{k:value[k] for k in keys if k in value},**{k:v for k,v in value.items() if k not in keys}}


def _branch_order(branch):
    branch['connections']=[_record(c,('node_id','km','role')) for c in branch['connections']]
    branch['transfer_connections']=[_record(c,('node_id','object_type','osm_id','name','wikidata_id','waterway_type','role')) for c in branch['transfer_connections']]
    branch['side_paths']=[_record(c,('node_ids','way_ids','start_node_id','end_node_id','start_distance_km','end_distance_km')) for c in branch['side_paths']]
    for child in branch['side_tributaries']:_branch_order(child)


def _restore(value):
    """Restore established field order at the serialization boundary."""
    for branch in value['branches']:_branch_order(branch)
    value['metadata'] = restore_native_metadata(value['metadata'])
    return RiverModel.from_dict(value)


def restore_native_metadata(metadata):
    """Preserve metadata serialization order without decoding the model."""
    m=_record(metadata,('main_way_count','terminal_parent_connection',
        'terminal_connection_diagnostics','underground_main_sections','node_count','edge_count',
        'suppressed_mouth_way_ids','unresolved_side_stream_components','source_waterbody_candidates',
        'source_formation_candidates','source_formation_rejected_reason','incomplete_side_stream_paths'))
    if m['terminal_parent_connection'] is not None:
        m['terminal_parent_connection']=_record(m['terminal_parent_connection'],('relation_id','source_node_id','mouth_node_id'))
    for key,order in [('terminal_connection_diagnostics',('reason','relation_id','relation_ids','node_ids')),
        ('unresolved_side_stream_components',('outlet_node_id','inlet_node_id','node_count','node_ids','way_ids','reason','limit')),
        ('source_waterbody_candidates',('object_type','osm_id','name','kind')),
        ('source_formation_candidates',('name','way_ids','relation_id','wikidata_id','destination')),
        ('incomplete_side_stream_paths',('way_id','missing_segments','node_ids'))]:
        if key in m:m[key]=[_record(d,order) for d in m[key]]
    return m


def native_model_result(dataset,river_id,*,rust_command,way_river_ids=None,stage_timings=None,pbf=False,osmium_command='osmium',timeout=300,include_graph=True,retained_dataset_key=None,publication_graph=False):
    """Return native graph and model; reuse caller sessions without retaining temporaries.

    Publication callers request compact graph facts for existing QA/export adapters.
    A supplied retained dataset stays owned by its caller.
    Pure model APIs omit that graph transfer. PBF import constructs no Python OSM data.
    """
    if publication_graph and not include_graph:
        raise ValueError("Publication graph facts require include_graph=True")
    with retained_native_model(dataset, river_id, rust_command=rust_command,
            way_river_ids=way_river_ids, stage_timings=stage_timings, pbf=pbf,
            osmium_command=osmium_command, timeout=timeout,
            retained_dataset_key=retained_dataset_key) as (session, model_key):
        if publication_graph:
            return read_retained_native_publication(session, model_key, river_id)
        graph = _decode(session.get(model_key, pointer='/graph')) if include_graph else None
        return graph, _restore(session.get(model_key, pointer='/model'))


@contextmanager
def retained_native_model(dataset, river_id, *, rust_command, way_river_ids=None,
                          stage_timings=None, pbf=False, osmium_command='osmium',
                          timeout=300, retained_dataset_key=None):
    """Keep the completed model alive through publication; release owned handles."""
    if retained_dataset_key is not None and (pbf or not isinstance(rust_command,RustWorkerSession)):
        raise ValueError('A retained dataset requires its caller-owned worker session')
    context=nullcontext(rust_command) if isinstance(rust_command,RustWorkerSession) else RustWorkerSession(rust_command)
    with context as session:
        key=retained_dataset_key or 'native-'+uuid4().hex;model_key='native-model-'+uuid4().hex
        def timed(name,call):
            started=time.perf_counter();result=call()
            if stage_timings is not None:stage_timings[name]=round(time.perf_counter()-started,3)
            return result
        try:
            if retained_dataset_key is None:
                if pbf:timed('native_import_seconds',lambda:session.import_pbf(key,dataset,osmium_command=osmium_command,timeout=timeout))
                else:timed('native_import_seconds',lambda:session.import_dataset(key,dataset,timeout=timeout))
            timed('native_start_seconds',lambda:session.dataset_model_start(key,river_id,save_as=model_key,timeout=timeout))
            for stage in ('features','connections','transfers','side_networks','branches','finalize'):
                options={'way_river_ids':way_river_ids} if stage=='finalize' else {}
                timed('native_'+stage+'_seconds',lambda stage=stage,options=options:getattr(session,'dataset_model_'+stage)(key,model_key,save_as=model_key,timeout=timeout,**options))
            yield session, model_key
        finally:
            failed=sys.exc_info()[0] is not None
            for handle in ((model_key,) if retained_dataset_key is not None else (model_key,key)):
                try:session.drop(handle)
                except ValueError:
                    if not failed:raise


def build_native_river_model(dataset,river_id,*,rust_command,way_river_ids=None,stage_timings=None,timeout=300):
    """Build complete hydrology from an acquired OsmDataset without Python algorithms."""
    return native_model_result(dataset,river_id,rust_command=rust_command,way_river_ids=way_river_ids,
        stage_timings=stage_timings,timeout=timeout,include_graph=False)[1]


def read_native_river_model(paths,river_id,*,rust_command,osmium_command='osmium',way_river_ids=None,timeout=1800):
    """Import PBFs in the worker and return the complete neutral model."""
    return native_model_result(paths,river_id,rust_command=rust_command,way_river_ids=way_river_ids,
        pbf=True,osmium_command=osmium_command,timeout=timeout,include_graph=False)[1]


def read_retained_native_model(session, key, river_id):
    """Decode a caller-owned completed batch result without recomputing or dropping it."""
    if not isinstance(session, RustWorkerSession):
        raise ValueError('A retained model requires its caller-owned worker session')
    value = session.get(key)
    if not isinstance(value, dict) or set(value) != {'graph', 'model'}:
        raise ValueError('A retained publication model requires graph and model')
    model = _restore(value['model'])
    if model.wikidata_id != river_id:
        raise ValueError('Retained model belongs to a different river')
    return _decode(value['graph']), model


def read_retained_native_publication(session, key, river_id):
    """Read completed model with only the graph facts used by publication/QA."""
    if not isinstance(session, RustWorkerSession):
        raise ValueError('A retained model requires its caller-owned worker session')
    from .publication_graph import decode
    value=session.model_publication(key,river_id)
    if (type(value) is not dict or set(value)!={'schema_version','river_id','model','graph'}
            or type(value['schema_version']) is not int or value['schema_version']!=87
            or value['river_id']!=river_id):
        raise ValueError('invalid retained publication response')
    graph=decode(value['graph'])
    model=_restore(value['model'])
    if model.wikidata_id!=river_id:
        raise ValueError('Retained model belongs to a different river')
    return graph,model
