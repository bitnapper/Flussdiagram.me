"""Regional selection with a retained native source and isolated river jobs."""
from contextlib import ExitStack
from functools import wraps
import inspect
import sys
import time
from uuid import uuid4

from .osm import OsmDataset
from .publication_file_rust import merge_records, read_publication_file
from .worker_session import RustWorkerSession


class RetainedRegionalIndex:
    """Keep selection in Rust; expose shared Python records to existing adapters."""

    # Private reference switch for controlled profiling with identical binaries.
    _native_cache_preparation = True
    _compact_publication_records = True
    _prepared_batch_geojson = True
    _prepared_batch_metadata = True
    _compact_native_publication = True

    def __init__(self, dataset, session, paths=None, osmium_command='osmium', *, owns_dataset=False,
                 native_preparation=False):
        self.owns_dataset = owns_dataset
        self.native_preparation = native_preparation
        self.catalogue = None
        self.python_region_released = False
        self.tag_orders = {}
        self._last_selection = None
        self._prepared_selection = None
        self._closed = False
        self.dataset = dataset
        self.session = session
        self.key = 'regional-' + uuid4().hex
        self.river_key = self.key + '-river'
        self.way_river_ids = {}
        self.timings = {}
        self.started = started = time.perf_counter()
        try:
            if native_preparation and (not owns_dataset or not paths):
                raise ValueError('Native preparation requires owned PBF inputs')
            if paths is None:
                session.import_dataset(self.key, dataset, timeout=1800)
            else:
                imported = session.import_pbf(self.key, paths, osmium_command=osmium_command, timeout=1800,
                    **({'preserve_tag_order':True} if native_preparation else {}))
                expected = {name: len(getattr(dataset, name)) for name in ('nodes', 'ways', 'relations')}
                if not native_preparation and imported['dataset_counts'] != expected:
                    raise ValueError('Native regional PBF source differs from the Python dataset')
            self.timings['native_regional_import_seconds'] = round(time.perf_counter() - started, 3)
            started = time.perf_counter()
            if native_preparation:
                self.catalogue, self.way_river_ids = session.dataset_catalogue(self.key)
                self.timings['native_catalogue_seconds'] = round(time.perf_counter() - started, 3)
                started = time.perf_counter()
            session.dataset_regional_index(self.key)
            # Existing links use the same synthetic way identities as the catalogue.
            from .river_identity import way_only_components
            from .catalogue import CATALOGUE_WATERWAYS
            if not native_preparation:
                for identity, ways in way_only_components(dataset, CATALOGUE_WATERWAYS).items():
                    self.way_river_ids.update(dict.fromkeys(ways, identity))
            self.timings['index_seconds'] = round(time.perf_counter() - started, 3)
        except BaseException:
            self.close(suppress_errors=True)
            raise

    def fingerprint(self, river_id, links, options, *, include_selection=False):
        """Compute the established cache key on the held source, without records."""
        self._last_selection = None
        self._prepared_selection = None
        value = self.session.dataset_regional_fingerprint(self.key, river_id, links, options,
            include_selection=include_selection)
        if include_selection:
            self._prepared_selection = (river_id, value['selection'])
        return value['signature']

    def select_for(self, river_id, timings=None):
        started = time.perf_counter()
        prepared, self._prepared_selection = self._prepared_selection, None
        if prepared is not None and prepared[0] == river_id:
            selected = prepared[1]
        else:
            selected = self.session.dataset_regional_select(self.key, river_id)
        self._last_selection = (river_id, selected)
        if timings is not None:
            timings['native_selection_seconds'] = round(time.perf_counter() - started, 6)
        return selected

    def subset_for(self, river_id, timings=None):
        selected = self.select_for(river_id, timings)
        started = time.perf_counter()
        if self.python_region_released:
            subset = self.export_records(selected)
        else:
            subset = OsmDataset(**{
                name: {oid: getattr(self.dataset, name)[oid] for oid in selected[field]}
                for name, field in [('nodes', 'node_ids'), ('ways', 'way_ids'), ('relations', 'relation_ids')]
            })
        if timings is not None:
            timings['materialization_seconds'] = round(time.perf_counter() - started, 6)
        return subset

    def subset_file(self, river_id, path):
        if self._last_selection is None or self._last_selection[0] != river_id:
            raise ValueError('Native transfer requires the most recently selected river')
        selected = self._last_selection[1]
        return self.session.dataset_subset_file(self.key, path,
            **{field:selected[field] for field in ('node_ids','way_ids','relation_ids')})

    def structural_findings(self, selected_ids, backend):
        """Use the held region for native QA, preserving explicit comparisons."""
        from .qa import collect_structural_qa_findings
        selected_ids = tuple(selected_ids)
        if backend == 'python':
            return collect_structural_qa_findings(self.dataset, selected_ids)
        if backend not in {'rust', 'compare'}:
            raise ValueError('unknown structural QA backend')
        actual = self.session.dataset_structural_qa(self.key, selected_ids)
        if backend == 'compare':
            expected = collect_structural_qa_findings(self.dataset, selected_ids)
            if actual != expected:
                raise ValueError('Rust/Python structural QA mismatch')
            return expected
        return actual

    def release_python_region(self):
        if self.owns_dataset and not self.python_region_released:
            # Native tag maps are canonical; keep only exceptions needed for the
            # established metadata byte order, without retaining OSM objects.
            if not self.native_preparation:
                self.tag_orders = {
                    name: {oid: tuple(obj.tags) for oid, obj in getattr(self.dataset, name).items()
                           if list(obj.tags) != sorted(obj.tags)}
                    for name in ('nodes', 'ways', 'relations')}
            self.dataset.nodes.clear()
            self.dataset.ways.clear()
            self.dataset.relations.clear()
            self.python_region_released = True

    def export_records(self, selection):
        dataset = OsmDataset()
        for field in ('node_ids', 'way_ids', 'relation_ids'):
            ids = selection[field]
            for offset in range(0, len(ids), 4096):
                records = self.session.dataset_records(self.key,
                    preserve_tag_order=self.native_preparation, **{field: ids[offset:offset+4096]})
                merge_records(dataset, records)
        return self._restore_tag_orders(dataset)

    def _restore_tag_orders(self, dataset):
        for name, orders in self.tag_orders.items():
            for oid, obj in getattr(dataset, name).items():
                if oid in orders:
                    obj.tags = {key: obj.tags[key] for key in orders[oid]}
        return dataset

    def publication_dataset(self, catalogue, successful_dirs, *, provenance_only=False):
        successful_dirs = list(successful_dirs)
        successful_ids = {path.name for path in successful_dirs}
        rivers = [f for f in catalogue['features'] if
                  (f['properties'].get('river_id') or f['properties'].get('wikidata_id')) in successful_ids
                  and f.get('geometry')]
        dataset = read_publication_file(self.session, self.key,
            preserve_tag_order=self.native_preparation,
            river_way_ids=sorted({wid for f in rivers for wid in f['properties'].get('osm_way_ids', [])}),
            river_bounds=[f['bbox'] for f in rivers],
            files=[] if provenance_only else [
                {'river_id':directory.name,'input_path':str(directory/'river.json')}
                for directory in successful_dirs],
            **({'provenance_only':True} if provenance_only else {}))
        return self._restore_tag_orders(dataset)

    def retain_river(self, river_id):
        self.session.dataset_regional_subset(self.key, river_id, save_as=self.river_key)
        return self.river_key

    def release_river(self):
        self.session.drop(self.river_key)

    def close(self, *, suppress_errors=False):
        if self._closed:
            return
        first_error = None
        for key in (self.river_key, self.key):
            try:
                self.session.drop(key)
            except Exception as error:
                first_error = first_error or error
        self._closed = True
        self._last_selection = None
        self._prepared_selection = None
        if first_error is not None and not suppress_errors:
            raise first_error


def native_regional_session(function):
    """Own one session/source for the opt-in native driver, including failures."""
    signature = inspect.signature(function)

    @wraps(function)
    def wrapped(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        options = bound.arguments
        backend = options['regional_backend']
        size = options['native_model_batch_size']
        workers = options['native_model_workers']
        if (type(workers) is not int or not 1 <= workers <= 32
                or (workers > 1 and not size)):
            raise ValueError('native_model_workers requires 1..32 and an enabled native model batch')
        if (type(size) is not int or not 0 <= size <= 1024
                or (size and (backend != 'native' or options['jobs'] != 1))):
            raise ValueError('native_model_batch_size requires 0..1024, native regional backend and jobs=1 when enabled')
        if backend not in {'python', 'native'}:
            raise ValueError(f'unknown regional backend: {backend}')
        if backend == 'python':
            if options['native_region_pbf_paths'] is not None:
                raise ValueError('Native regional PBF paths require regional_backend="native"')
            return function(*args, **kwargs)
        if options['model_backend'] != 'native':
            raise ValueError('Native regional selection requires model_backend="native"')
        jobs = options['jobs']
        if jobs != 'auto' and (type(jobs) is not int or jobs < 1):
            raise ValueError("jobs must be 'auto' or a positive integer")
        if options['resume']:
            raise ValueError('--resume cannot validate native backends; use --incremental')
        if not options['rust_command']:
            raise ValueError('Native regional selection requires --rust-command')
        limit = options['native_cache_mib']
        if type(limit) is not int or limit <= 0:
            raise ValueError('Native cache MiB must be a positive integer')
        if options['dataset'] is None and not options['native_region_pbf_paths']:
            raise ValueError('A dataset-free regional build requires native PBF inputs')
        with ExitStack() as stack:
            session = options['rust_command']
            if not isinstance(session, RustWorkerSession):
                session = stack.enter_context(RustWorkerSession(session, cache_limit_bytes=limit * 1024**2))
            owns_dataset = options['dataset'] is None
            native_preparation = owns_dataset and options['structural_qa_backend'] == 'rust'
            preparation_started = time.perf_counter()
            area_preparation_seconds = None
            if options['native_area_pbf_paths'] is not None:
                if options['areas_backend'] not in {None, 'rust'}:
                    raise ValueError('Native area PBF paths require Rust areas')
                from .areas_rust import NativeAreaIndex
                if options['progress'] is not None:
                    options['progress']('Native Region: Gebietsindex vor dem Modellbau vorbereiten …')
                options['_native_area_index'] = stack.enter_context(NativeAreaIndex.from_pbf(
                    options['native_area_pbf_paths'], osmium_command=options['osmium_command'],
                    rust_command=session))
                area_preparation_seconds = time.perf_counter() - preparation_started
            if options['progress'] is not None:
                options['progress']('Native Region: Quelle importieren und Auswahlindizes vorbereiten …')
            python_preparation_started = time.perf_counter()
            if owns_dataset:
                if not options['native_region_pbf_paths']:
                    raise ValueError('A dataset-free regional build requires native PBF inputs')
                from .pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
                options['dataset'] = OsmDataset()
                if not native_preparation:
                    for path in options['native_region_pbf_paths']:
                        options['dataset'].merge_dataset(load_pbf_dataset(path, options['osmium_command'], REGIONAL_FILTER_EXPRESSIONS))
            python_preparation_seconds = time.perf_counter() - python_preparation_started
            region = RetainedRegionalIndex(options['dataset'], session, options['native_region_pbf_paths'],
                options['osmium_command'], owns_dataset=owns_dataset, native_preparation=native_preparation)
            region.started = preparation_started
            if area_preparation_seconds is not None:
                region.timings['native_area_preparation_seconds'] = round(area_preparation_seconds, 3)
            if owns_dataset:
                region.timings['python_region_preparation_seconds'] = round(python_preparation_seconds, 3)
            options['rust_command'] = session
            options['_native_region'] = region
            try:
                return function(*bound.args, **bound.kwargs)
            finally:
                region.close(suppress_errors=sys.exc_info()[0] is not None)

    return wrapped
