"""Full-graph batch reader kept only as a publication test reference."""
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.native_model import _restore
from riverfahrplan.graph_rust import _decode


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


