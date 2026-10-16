"""Serial regional selection with a retained native source and model inputs."""
from contextlib import ExitStack
from functools import wraps
import inspect
import sys
import time
from uuid import uuid4

from .osm import OsmDataset
from .worker_session import RustWorkerSession


class RetainedRegionalIndex:
    """Keep selection in Rust; expose shared Python records to existing adapters."""

    def __init__(self, dataset, session, paths=None, osmium_command='osmium'):
        self._closed = False
        self.dataset = dataset
        self.session = session
        self.key = 'regional-' + uuid4().hex
        self.river_key = self.key + '-river'
        self.way_river_ids = {}
        self.timings = {}
        self.started = started = time.perf_counter()
        try:
            if paths is None:
                session.import_dataset(self.key, dataset, timeout=1800)
            else:
                imported = session.import_pbf(self.key, paths, osmium_command=osmium_command, timeout=1800)
                expected = {name: len(getattr(dataset, name)) for name in ('nodes', 'ways', 'relations')}
                if imported['dataset_counts'] != expected:
                    raise ValueError('Native regional PBF source differs from the Python dataset')
            self.timings['native_regional_import_seconds'] = round(time.perf_counter() - started, 3)
            started = time.perf_counter()
            session.dataset_regional_index(self.key)
            # Existing links use the same synthetic way identities as the catalogue.
            from .river_identity import way_only_components
            from .catalogue import CATALOGUE_WATERWAYS
            for identity, ways in way_only_components(dataset, CATALOGUE_WATERWAYS).items():
                self.way_river_ids.update(dict.fromkeys(ways, identity))
            self.timings['index_seconds'] = round(time.perf_counter() - started, 3)
        except BaseException:
            self.close(suppress_errors=True)
            raise

    def subset_for(self, river_id, timings=None):
        started = time.perf_counter()
        selected = self.session.dataset_regional_select(self.key, river_id)
        if timings is not None:
            timings['native_selection_seconds'] = round(time.perf_counter() - started, 6)
        started = time.perf_counter()
        subset = OsmDataset(**{
            name: {oid: getattr(self.dataset, name)[oid] for oid in selected[field]}
            for name, field in [('nodes', 'node_ids'), ('ways', 'way_ids'), ('relations', 'relation_ids')]
        })
        if timings is not None:
            timings['materialization_seconds'] = round(time.perf_counter() - started, 6)
        return subset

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
        if first_error is not None and not suppress_errors:
            raise first_error


def native_regional_session(function):
    """Own one session/source for the opt-in serial driver, including failures."""
    signature = inspect.signature(function)

    @wraps(function)
    def wrapped(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        options = bound.arguments
        backend = options['regional_backend']
        if backend not in {'python', 'native'}:
            raise ValueError(f'unknown regional backend: {backend}')
        if backend == 'python':
            if options['native_region_pbf_paths'] is not None:
                raise ValueError('Native regional PBF paths require regional_backend="native"')
            return function(*args, **kwargs)
        if options['model_backend'] != 'native':
            raise ValueError('Native regional selection requires model_backend="native"')
        if options['jobs'] != 1:
            raise ValueError('Native regional selection currently requires jobs=1')
        if options['resume']:
            raise ValueError('--resume cannot validate native backends; use --incremental')
        if not options['rust_command']:
            raise ValueError('Native regional selection requires --rust-command')
        limit = options['native_cache_mib']
        if type(limit) is not int or limit <= 0:
            raise ValueError('Native cache MiB must be a positive integer')
        with ExitStack() as stack:
            session = options['rust_command']
            if not isinstance(session, RustWorkerSession):
                session = stack.enter_context(RustWorkerSession(session, cache_limit_bytes=limit * 1024**2))
            if options['progress'] is not None:
                options['progress']('Native Region: Quelle importieren und Auswahlindizes vorbereiten …')
            region = RetainedRegionalIndex(options['dataset'], session, options['native_region_pbf_paths'], options['osmium_command'])
            options['rust_command'] = session
            options['_native_region'] = region
            try:
                return function(*bound.args, **bound.kwargs)
            finally:
                region.close(suppress_errors=sys.exc_info()[0] is not None)

    return wrapped
