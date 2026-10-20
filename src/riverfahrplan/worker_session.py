"""Explicit persistent native requests; no retries or implicit fallback."""
import json
import math
import os
import queue
import signal
import subprocess
import threading


class RustWorkerSession:
    """A sequential worker owned by one process; use as a context manager."""
    def __init__(self,command,*,cache_limit_bytes=256*1024*1024,response_limit_bytes=512*1024*1024):
        if not command or type(cache_limit_bytes) is not int or cache_limit_bytes<=0:
            raise ValueError('native worker requires command and positive cache limit')
        if type(response_limit_bytes) is not int or response_limit_bytes<=0:
            raise ValueError('positive native worker response limit required')
        self.argv=[os.fspath(command)] if isinstance(command,(str,os.PathLike)) else list(command)
        if not self.argv or any(not isinstance(a,str) for a in self.argv):raise ValueError('invalid native worker command')
        self.owner=os.getpid();self._lock=threading.Lock();self._responses=queue.Queue();self._errors=bytearray()
        self._sequence=0;self._closed=False;self._response_limit=response_limit_bytes
        self._frame_limit=min(max(cache_limit_bytes,16*1024*1024),512*1024*1024)
        try:
            self.process=subprocess.Popen([*self.argv,'--serve',str(cache_limit_bytes)],stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=os.name=='posix')
        except OSError as error:
            self._closed=True
            raise ValueError(f'native worker start failed: {error}') from error
        threading.Thread(target=self._read_responses,daemon=True).start()
        threading.Thread(target=self._read_errors,daemon=True).start()

    def __fspath__(self):
        if len(self.argv)!=1:raise ValueError('multi-argument worker cannot be represented as one filesystem path')
        return self.argv[0]

    def _read_responses(self):
        try:
            while True:
                line=self.process.stdout.readline(self._response_limit+1)
                if not line:break
                if len(line)>self._response_limit or not line.endswith(b'\n'):
                    self._responses.put(('failure','native worker response byte limit/framing error'));return
                self._responses.put(('response',line))
        except (OSError,ValueError) as error:self._responses.put(('failure',str(error)))
        finally:self._responses.put(('failure','native worker closed its output'))

    def _read_errors(self):
        try:
            while True:
                data=os.read(self.process.stderr.fileno(),4096)
                if not data:return
                self._errors.extend(data)
                if len(self._errors)>8192:del self._errors[:-8192]
        except (OSError,ValueError):pass

    def _abort(self):
        self._closed=True
        if not hasattr(self,'process') or os.getpid()!=self.owner:return
        try:
            if os.name=='posix':os.killpg(self.process.pid,signal.SIGKILL)
            elif self.process.poll() is None:self.process.kill()
        except ProcessLookupError:pass
        try:self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:pass

    def _exchange(self,operation,timeout):
        if not math.isfinite(timeout) or timeout<=0:raise ValueError('positive finite native worker timeout required')
        if os.getpid()!=self.owner:raise ValueError('native worker session cannot be reused after fork')
        if self._closed:raise ValueError('native worker session is closed')
        self._sequence+=1
        encoded=json.dumps({'schema_version':1,'id':self._sequence,'operation':operation},ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')+b'\n'
        if len(encoded)>self._frame_limit:raise ValueError('native worker request byte limit exceeded')
        def write():
            try:self.process.stdin.write(encoded);self.process.stdin.flush()
            except (OSError,ValueError) as error:self._responses.put(('failure',f'native worker input failed: {error}'))
        threading.Thread(target=write,daemon=True).start()
        try:
            status,payload=self._responses.get(timeout=timeout)
            if status!='response':raise ValueError(f'{payload}: {self._errors.decode("utf-8",errors="replace")[-1000:]}')
            response=json.loads(payload)
            if (type(response) is not dict or type(response.get('schema_version')) is not int or response['schema_version']!=1
                    or type(response.get('id')) is not int or response['id']!=self._sequence
                    or set(response) not in ({'schema_version','id','result'},{'schema_version','id','error'})):
                raise ValueError('invalid native worker response envelope')
            if 'error' in response and type(response['error']) is not str:raise ValueError('invalid native worker error envelope')
        except queue.Empty as error:
            self._abort();raise ValueError('native worker request timed out; worker and children terminated') from error
        except BaseException:self._abort();raise
        if 'error' in response:raise ValueError(f'native worker request failed: {response["error"]}')
        return response['result']

    def operation(self,operation,*,timeout=300):
        if os.getpid()!=self.owner:raise ValueError('native worker session cannot be reused after fork')
        with self._lock:return self._exchange(operation,timeout)

    def call(self,mode,request,*,bindings=(),save_as=None,return_result=True,timeout=300):
        return self.operation({'op':'call','mode':mode,'request':request,'bindings':list(bindings),
                               'save_as':save_as,'return_result':return_result},timeout=timeout)

    def run(self,mode,request,timeout,*,decoder):
        response=self.call(mode,request,timeout=timeout)
        if type(response) is not dict or set(response)!={'result','retained'} or response['retained'] is not None:
            self._abort();raise ValueError('invalid native worker call result')
        try:return decoder(response['result'])
        except (ValueError,TypeError,KeyError) as error:raise ValueError(f'Rust-Graph liefert ungültiges Ergebnis: {error}') from error

    def put(self,key,value):return self.operation({'op':'put','key':key,'value':value})
    def get(self,key,*,pointer=''):return self.operation({'op':'get','key':key,'pointer':pointer})

    def model_geojson_roots(self,key,river_id,*,timeout=300):
        return self.operation({'op':'model_geojson_roots','schema_version':93,
            'key':key,'river_id':river_id},timeout=timeout)

    def model_publication_view(self,key,river_id,*,timeout=300):
        return self.operation({'op':'model_publication','schema_version':124,'key':key,'river_id':river_id},timeout=timeout)

    def model_svg_file(self,key,river_id,request,*,timeout=300):
        return self.operation({'op':'model_svg_file','schema_version':request.get('schema_version',96),
            'key':key,'river_id':river_id,'request':request},timeout=timeout)

    def model_json_file(self,key,river_id,request,*,timeout=300):
        return self.operation({'op':'model_json_file','schema_version':request.get('schema_version',97),
            'key':key,'river_id':river_id,'request':request},timeout=timeout)

    def model_geojson_file(self,key,river_id,dataset,*,timeout=300):
        return self.operation({'op':'model_geojson_file','schema_version':92,
            'key':key,'river_id':river_id,'dataset':dataset},timeout=timeout)

    def model_geojson(self,key,river_id,dataset,*,timeout=300):
        return self.operation({'op':'model_geojson','schema_version':91,
            'key':key,'river_id':river_id,'dataset':dataset},timeout=timeout)

    def model_metadata_plan(self,key,river_id,dataset,*,timeout=300):
        return self.operation({'op':'model_metadata_plan','schema_version':90,
            'key':key,'river_id':river_id,'dataset':dataset},timeout=timeout)

    def model_metadata(self,key,river_id,dataset,*,timeout=300):
        return self.operation({'op':'model_metadata','schema_version':89,
            'key':key,'river_id':river_id,'dataset':dataset},timeout=timeout)

    def model_qa(self,key,river_id,dataset,*,timeout=300):
        return self.operation({'op':'model_qa','schema_version':88,
            'key':key,'river_id':river_id,'dataset':dataset},timeout=timeout)

    def model_publication(self,key,river_id,*,timeout=300):
        return self.operation({'op':'model_publication','schema_version':87,
            'key':key,'river_id':river_id},timeout=timeout)

    def drop(self,key):return self.operation({'op':'drop','key':key})
    def area_index(self,key,request):
        return self.operation({'op':'area_index','schema_version':101,'key':key,'request':request},timeout=300)
    def area_index_pbf(self,key,request):
        return self.operation({'op':'area_index_pbf','schema_version':103,'key':key,'request':request},timeout=300)
    def area_query(self,key,mode,coordinates):
        return self.operation({'op':'area_query','schema_version':102,'key':key,
            'request':{'schema_version':102,'mode':mode,'coordinates':coordinates}},timeout=300)
    def area_query_batch(self,key,queries):
        return self.operation({'op':'area_query_batch','schema_version':104,'key':key,
            'request':{'schema_version':104,'queries':queries}},timeout=300)
    def area_file_enrich(self,key,request):
        return self.operation({'op':'area_file_enrich','schema_version':105,'key':key,'request':request},timeout=300)
    def area_file_dataset(self,key,dataset_key,request):
        return self.operation({'op':'area_file_dataset','schema_version':106,'key':key,
            'dataset_key':dataset_key,'request':request},timeout=300)
    def stats(self):return self.operation({'op':'stats'})

    def import_dataset(self,key,dataset,*,timeout=300):
        from .catalogue_rust import unicode_name_contract
        folds,spaces=unicode_name_contract()
        return self.operation({'op':'import_dataset','key':key,'dataset':{
            'schema_version':82,'casefold':folds,'whitespace':spaces,
            'nodes':[{'id':n.osm_id,'lon':n.lon,'lat':n.lat,'tags':n.tags} for n in dataset.nodes.values()],
            'ways':[{'id':w.osm_id,'nodes':w.node_ids,'tags':w.tags} for w in dataset.ways.values()],
            'relations':[{'id':r.osm_id,'tags':r.tags,'members':[
                {'type':m['type'],'ref':int(m['ref']) if m.get('ref') is not None else None,'role':m.get('role')}
                for m in r.members]} for r in dataset.relations.values()]}},timeout=timeout)

    def import_subset_file(self,key,path,*,timeout=300):
        return self.operation({'op':'import_subset_file','key':key,'path':os.path.abspath(path)},timeout=timeout)

    def dataset_subset_file(self,key,path,*,node_ids=(),way_ids=(),relation_ids=(),timeout=300):
        return self.operation({'op':'dataset_subset_file','key':key,'path':os.path.abspath(path),
                               'node_ids':list(node_ids),'way_ids':list(way_ids),
                               'relation_ids':list(relation_ids)},timeout=timeout)

    def import_pbf(self,key,paths,*,osmium_command='osmium',filters=None,preserve_tag_order=False,timeout=1800):
        from pathlib import Path
        from .catalogue_rust import unicode_name_contract
        from .pbf import REGIONAL_FILTER_EXPRESSIONS
        folds,spaces=unicode_name_contract()
        return self.operation({'op':'import_pbf','key':key,'paths':[str(Path(p).resolve(strict=True)) for p in paths],
                               'osmium_command':os.fspath(osmium_command),'filters':list(REGIONAL_FILTER_EXPRESSIONS if filters is None else filters),
                               'casefold':folds,'whitespace':spaces,
                               **({'preserve_tag_order':True} if preserve_tag_order else {})},timeout=timeout)

    def dataset_structural_qa(self,key,selected_ids=None,*,timeout=300):
        """Read structural findings directly from a retained source."""
        from .structural_qa_rust import decode
        return decode(self.operation({'op':'dataset_structural_qa','key':key,
            'selected_ids':None if selected_ids is None else list(selected_ids)},timeout=timeout))

    def dataset_catalogue(self,key,*,timeout=300):
        """Build the initial catalogue and way-only identities in the held region."""
        from . import __version__
        from .native_catalogue import decode
        generator = {'name':'osm-river-fahrplan','version':__version__}
        return decode(self.operation({'op':'dataset_catalogue','key':key,
            'generator':generator},timeout=timeout), generator)

    def dataset_records(self,key,*,node_ids=(),way_ids=(),relation_ids=(),preserve_tag_order=False,timeout=300):
        """Export requested records in the supplied order without retaining copies."""
        return self.operation({'op':'dataset_records','key':key,'node_ids':list(node_ids),
                               'way_ids':list(way_ids),'relation_ids':list(relation_ids),
                               **({'preserve_tag_order':True} if preserve_tag_order else {})},timeout=timeout)

    def dataset_waterbody_prepare(self,key,request,*,timeout=300):
        return self.operation({'op':'dataset_waterbody_prepare','schema_version':109,'key':key,
            'request':{**request,'schema_version':109}},timeout=timeout)

    def dataset_publication_select(self,key,*,river_way_ids=(),river_bounds=(),extra_node_ids=(),timeout=300):
        """Conservative standing-water candidates and river/path adapter records."""
        return self.operation({'op':'dataset_publication_select','key':key,'river_way_ids':list(river_way_ids),
                               'river_bounds':list(river_bounds),'extra_node_ids':list(extra_node_ids)},timeout=timeout)

    def dataset_publication_file(self,key,*,output_path,files=(),river_way_ids=(),river_bounds=(),preserve_tag_order=False,provenance_only=False,timeout=300):
        schema = 110 if provenance_only else 108
        return self.operation({'op':'dataset_publication_file','schema_version':schema,'key':key,
            'request':{'schema_version':schema,'files':list(files),'river_way_ids':list(river_way_ids),
                'river_bounds':list(river_bounds),'preserve_tag_order':preserve_tag_order,
                'output_path':os.fspath(output_path),'input_limit_bytes':self._response_limit,
                'record_limit_bytes':self._response_limit}},timeout=timeout)

    def dataset_publication_files(self,key,*,files=(),river_way_ids=(),river_bounds=(),timeout=300):
        value = self.operation({'op':'dataset_publication_files','schema_version':107,'key':key,
            'files':list(files),'river_way_ids':list(river_way_ids),'river_bounds':list(river_bounds),
            'input_limit_bytes':self._response_limit},timeout=timeout)
        if (type(value) is not dict or set(value) != {'schema_version','key','selection'}
                or type(value['schema_version']) is not int or value['schema_version'] != 107
                or value['key'] != key or type(value['selection']) is not dict
                or set(value['selection']) != {'node_ids','way_ids','relation_ids'}):
            raise ValueError('invalid publication file selection')
        for ids in value['selection'].values():
            if (type(ids) is not list or any(type(oid) is not int or not -(2**63) <= oid < 2**63 for oid in ids)
                    or len(set(ids)) != len(ids)):
                raise ValueError('invalid publication selection IDs')
        return value['selection']

    def dataset_regional_index(self,key,*,timeout=300):
        """Prepare reusable selection indexes for one retained region."""
        from .passage_polygons import geos_runtime
        library,version=geos_runtime()
        return self.operation({'op':'dataset_regional_index','key':key,'geos_library':library,'geos_version':version},timeout=timeout)

    def dataset_regional_select(self,key,river_id,*,timeout=300):
        """Return ordered subset IDs without transferring OSM records."""
        return self.operation({'op':'dataset_regional_select','key':key,'river_id':river_id},timeout=timeout)

    def dataset_regional_fingerprint(self, key, river_id, links, options, *, include_selection=False, timeout=300):
        """Hash a selected retained source without exporting its records (117)."""
        value = self.operation({'op':'dataset_regional_fingerprint', 'schema_version':117,
            'key':key, 'river_id':river_id, 'links':list(links.items()), 'options':options,
            'include_selection':include_selection}, timeout=timeout)
        fields = {'schema_version','key','river_id','signature'} | ({'selection'} if include_selection else set())
        if (type(value) is not dict or set(value) != fields or type(value['schema_version']) is not int
                or value['schema_version'] != 117 or value['key'] != key or value['river_id'] != river_id
                or type(value['signature']) is not str or len(value['signature']) != 64
                or any(c not in '0123456789abcdef' for c in value['signature'])):
            raise ValueError('invalid regional fingerprint acknowledgement')
        if include_selection:
            selection = value['selection']
            if (type(selection) is not dict or set(selection) != {'schema_version','node_ids','way_ids','relation_ids'}
                    or type(selection['schema_version']) is not int or selection['schema_version'] != 1):
                raise ValueError('invalid fingerprint selection')
            for field in ('node_ids','way_ids','relation_ids'):
                ids = selection[field]
                if (type(ids) is not list or any(type(oid) is not int or not -(2**63) <= oid < 2**63 for oid in ids)
                        or len(set(ids)) != len(ids)):
                    raise ValueError('invalid fingerprint selection IDs')
        return value

    def dataset_regional_subset(self,key,river_id,*,save_as,timeout=300):
        """Create a typed retained river dataset from a prepared region."""
        return self.operation({'op':'dataset_regional_subset','key':key,'river_id':river_id,'save_as':save_as},timeout=timeout)

    def dataset_regional_model_batch(self, key, jobs, *, way_river_ids=None,
                                     include_graph=False, workers=1, prepare_qa=False, prepare_publication=False, prepare_geojson=False, prepare_metadata=False, timeout=1800):
        """Select and compute ordered jobs in one native request (serial 85 / parallel 86).

        Jobs contain river_id and a fresh save_as key. Successful graph/model
        values are caller-owned until drop; item errors do not stop later jobs.
        The timeout covers the entire request, and kills it without retry.
        """
        if type(workers) is not int or not 1 <= workers <= 32:
            raise ValueError('native model workers must be between 1 and 32')
        return self.operation({'op':'dataset_regional_model_batch','key':key,
            **({'workers':workers} if workers > 1 else {}),
            'schema_version':123 if prepare_metadata else 120 if prepare_geojson else 119 if prepare_publication else 118 if prepare_qa else 85 if workers == 1 else 86,
            **({'prepare_qa':True} if prepare_qa else {}),
            **({'prepare_publication':True} if prepare_publication else {}),
            **({'prepare_geojson':True} if prepare_geojson else {}),
            **({'prepare_metadata':True} if prepare_metadata else {}),'jobs':list(jobs),'include_graph':include_graph,
            'configuration':{stage:model_configuration(stage, river_id='',
                way_river_ids=way_river_ids if stage == 'finalize' else None)
                for stage in ('start','features','connections','transfers','side_networks','branches','finalize')}},
            timeout=timeout)

    def dataset_graph(self,key,river_id,*,save_as=None,return_result=True,timeout=300):
        from .graph_rust import geodesic_runtime_contract
        return self.operation({'op':'dataset_graph','key':key,'river_id':river_id,'geodesic_runtime':geodesic_runtime_contract(),
                               'save_as':save_as,'return_result':return_result},timeout=timeout)

    def graph_main_path(self,graph_key,*,save_as=None,return_result=True,timeout=300):
        from .main_path_rust import id_order_contract
        return self.call('--graph-main-path',{'schema_version':74,'graph':None,
            'ordering':id_order_contract(),
            'sum_mode':'compensated' if sum([1e16,1.0,1.0])==1e16+2.0 else 'plain'},
            bindings=[{'source':graph_key,'target':'/graph'}],save_as=save_as,
            return_result=return_result,timeout=timeout)

    def dataset_model_start(self,key,river_id,*,save_as,timeout=300):
        return self.operation({'op': 'dataset_model_start', 'key': key, 'save_as': save_as, 'configuration': model_configuration('start', river_id=river_id, way_river_ids=None)}, timeout=timeout)

    def dataset_model_features(self,key,model_key,*,save_as,timeout=300):
        return self.operation({'op': 'dataset_model_features', 'key': key, 'model_key': model_key, 'save_as': save_as, 'configuration': model_configuration('features', river_id=None, way_river_ids=None)}, timeout=timeout)

    def dataset_model_finalize(self,key,model_key,*,save_as,way_river_ids=None,timeout=300):
        return self.operation({'op': 'dataset_model_finalize', 'key': key, 'model_key': model_key, 'save_as': save_as, 'configuration': model_configuration('finalize', river_id=None, way_river_ids=way_river_ids)}, timeout=timeout)

    def dataset_model_branches(self,key,model_key,*,save_as,timeout=300):
        return self.operation({'op': 'dataset_model_branches', 'key': key, 'model_key': model_key, 'save_as': save_as, 'configuration': model_configuration('branches', river_id=None, way_river_ids=None)}, timeout=timeout)

    def dataset_model_side_networks(self,key,model_key,*,save_as,timeout=300):
        return self.operation({'op': 'dataset_model_side_networks', 'key': key, 'model_key': model_key, 'save_as': save_as, 'configuration': model_configuration('side_networks', river_id=None, way_river_ids=None)}, timeout=timeout)

    def dataset_model_transfers(self,key,model_key,*,save_as,timeout=300):
        return self.operation({'op': 'dataset_model_transfers', 'key': key, 'model_key': model_key, 'save_as': save_as, 'configuration': model_configuration('transfers', river_id=None, way_river_ids=None)}, timeout=timeout)

    def dataset_model_connections(self,key,model_key,*,save_as,way_river_ids=None,timeout=300):
        return self.operation({'op': 'dataset_model_connections', 'key': key, 'model_key': model_key, 'save_as': save_as, 'configuration': model_configuration('connections', river_id=None, way_river_ids=way_river_ids)}, timeout=timeout)

    def close(self):
        if os.getpid()!=self.owner:self._closed=True;return
        with self._lock:
            if not self._closed:
                try:self._exchange({'op':'shutdown'},2);self.process.wait(timeout=2)
                except (ValueError,subprocess.TimeoutExpired):self._abort()
                finally:self._closed=True
            if hasattr(self,'process'):
                for pipe in (self.process.stdin,self.process.stdout,self.process.stderr):
                    try:pipe.close()
                    except (OSError,ValueError):pass

    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
    def __del__(self):
        if hasattr(self,'_closed') and not self._closed:self._abort()


def native_pipeline_session(function):
    """Reuse one explicitly selected worker across a model/render operation."""
    import inspect
    from functools import wraps
    signature=inspect.signature(function)
    @wraps(function)
    def wrapped(*args,**kwargs):
        from .backend_selection import validate_model_backend
        bound=signature.bind_partial(*args,**kwargs)
        backend=bound.arguments.get('model_backend','python');command=bound.arguments.get('rust_command')
        validate_model_backend(backend,command)
        if backend=='python' or isinstance(command,RustWorkerSession):return function(*args,**kwargs)
        with RustWorkerSession(command) as session:
            bound.arguments['rust_command']=session
            return function(*bound.args,**bound.kwargs)
    return wrapped


def model_configuration(stage, *, river_id=None, way_river_ids=None):
    """One runtime/rule contract for staged and batch native models."""
    if stage == 'start':
        from .graph_rust import geodesic_runtime_contract
        from .main_path_rust import id_order_contract
        from .path_events import feature_rules
        return {'schema_version': 75, 'river_id': river_id, 'geodesic_runtime': geodesic_runtime_contract(), 'ordering': id_order_contract(), 'sum_mode': 'compensated' if sum([1e+16, 1.0, 1.0]) == 1e+16 + 2.0 else 'plain', 'feature_specs': feature_rules()}
    if stage == 'features':
        from .passage_polygons import geos_runtime
        from .path_events import feature_rules
        from .feature_specs import NETWORK_NODE_SCOPE
        from .structure_relations import WAY_EVENT_RULES, STRUCTURE_EVENT_RULES
        from .catalogue_rust import unicode_name_contract
        library, version = geos_runtime()
        return {'schema_version': 76, 'geos_library': library, 'geos_version': version, 'feature_specs': feature_rules(), 'network_feature_specs': feature_rules((NETWORK_NODE_SCOPE,)), 'way_rules': WAY_EVENT_RULES, 'relation_rules': STRUCTURE_EVENT_RULES, 'whitespace': unicode_name_contract()[1]}
    if stage == 'connections':
        return {'schema_version': 77, 'way_river_ids': [{'way_id': way_id, 'river_id': river_id} for way_id, river_id in (way_river_ids or {}).items()]}
    if stage == 'transfers':
        from .main_path_rust import id_order_contract
        return {'schema_version': 78, 'ordering': id_order_contract(), 'sum_mode': 'compensated' if sum([1e+16, 1.0, 1.0]) == 1e+16 + 2.0 else 'plain'}
    if stage == 'side_networks':
        from .main_path_rust import id_order_contract
        return {'schema_version': 79, 'ordering': id_order_contract(), 'sum_mode': 'compensated' if sum([1e+16, 1.0, 1.0]) == 1e+16 + 2.0 else 'plain'}
    if stage == 'branches':
        from .main_path_rust import id_order_contract
        from .catalogue_rust import unicode_name_contract
        from .passage_polygons import geos_runtime
        from .path_events import feature_rules
        from .structure_relations import WAY_EVENT_RULES, STRUCTURE_EVENT_RULES
        from .hydrology import MIN_UNDERGROUND_KM
        library, version = geos_runtime()
        return {'schema_version': 80, 'ordering': id_order_contract(), 'sum_mode': 'compensated' if sum([1e+16, 1.0, 1.0]) == 1e+16 + 2.0 else 'plain', 'minimum_km': MIN_UNDERGROUND_KM, 'whitespace': unicode_name_contract()[1], 'geos_library': library, 'geos_version': version, 'feature_specs': feature_rules(), 'way_rules': WAY_EVENT_RULES, 'relation_rules': STRUCTURE_EVENT_RULES}
    if stage == 'finalize':
        from .catalogue_rust import unicode_name_contract
        return {'schema_version': 81, 'casefold': unicode_name_contract()[0], 'way_river_ids': [{'way_id': way_id, 'river_id': river_id} for way_id, river_id in (way_river_ids or {}).items()]}
    raise ValueError(f"unknown native model stage: {stage}")
