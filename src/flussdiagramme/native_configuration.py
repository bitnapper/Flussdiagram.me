"""Shared native model configuration, separate from worker execution.

Portable defaults encode the accepted native contracts without importing host
geometry libraries. Host bindings are resolved only for calls to the native worker.
"""
from .feature_specs import feature_rules, NETWORK_NODE_SCOPE
from .model_rules import MIN_UNDERGROUND_KM, WAY_EVENT_RULES, STRUCTURE_EVENT_RULES
from .native_contracts import ID_ORDER_CONTRACT, WGS84_A, WGS84_F, unicode_name_contract

STAGES = ('start', 'features', 'connections', 'transfers', 'side_networks', 'branches', 'finalize')


def _ordering(portable):
    if portable:
        return ID_ORDER_CONTRACT
    from .native_transport import id_order_contract
    return id_order_contract()


def _geodesic_runtime(portable):
    if portable:
        return {'library': None, 'version': None, 'a': WGS84_A, 'f': WGS84_F}
    from .native_transport import geodesic_runtime_contract
    return geodesic_runtime_contract()


def _geos_runtime(portable):
    if portable:
        return None, None
    from .native_transport import geos_runtime
    return geos_runtime()


def model_configuration(stage, *, river_id=None, way_river_ids=None, portable=False):
    """Build a fresh stage contract; portable profiles omit host bindings."""
    if stage == 'start':
        return {'schema_version': 75, 'river_id': river_id, 'geodesic_runtime': _geodesic_runtime(portable), 'ordering': _ordering(portable), 'sum_mode': 'compensated' if portable or sum([1e+16, 1.0, 1.0]) == 1e+16 + 2.0 else 'plain', 'feature_specs': feature_rules()}
    if stage == 'features':
        library, version = _geos_runtime(portable)
        return {'schema_version': 76, 'geos_library': library, 'geos_version': version, 'feature_specs': feature_rules(), 'network_feature_specs': feature_rules((NETWORK_NODE_SCOPE,)), 'way_rules': WAY_EVENT_RULES, 'relation_rules': STRUCTURE_EVENT_RULES, 'whitespace': unicode_name_contract()[1]}
    if stage == 'connections':
        return {'schema_version': 77, 'way_river_ids': [{'way_id': way_id, 'river_id': river_id} for way_id, river_id in (way_river_ids or {}).items()]}
    if stage == 'transfers':
        return {'schema_version': 78, 'ordering': _ordering(portable), 'sum_mode': 'compensated' if portable or sum([1e+16, 1.0, 1.0]) == 1e+16 + 2.0 else 'plain'}
    if stage == 'side_networks':
        return {'schema_version': 79, 'ordering': _ordering(portable), 'sum_mode': 'compensated' if portable or sum([1e+16, 1.0, 1.0]) == 1e+16 + 2.0 else 'plain'}
    if stage == 'branches':
        library, version = _geos_runtime(portable)
        return {'schema_version': 80, 'ordering': _ordering(portable), 'sum_mode': 'compensated' if portable or sum([1e+16, 1.0, 1.0]) == 1e+16 + 2.0 else 'plain', 'minimum_km': MIN_UNDERGROUND_KM, 'whitespace': unicode_name_contract()[1], 'geos_library': library, 'geos_version': version, 'feature_specs': feature_rules(), 'way_rules': WAY_EVENT_RULES, 'relation_rules': STRUCTURE_EVENT_RULES}
    if stage == 'finalize':
        return {'schema_version': 81, 'casefold': unicode_name_contract()[0], 'way_river_ids': [{'way_id': way_id, 'river_id': river_id} for way_id, river_id in (way_river_ids or {}).items()]}
    raise ValueError(f"unknown native model stage: {stage}")
