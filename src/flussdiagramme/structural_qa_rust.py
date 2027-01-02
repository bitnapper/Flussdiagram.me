"""Strict native structural relation QA; no rendered model is required."""
from .backend_selection import validate_backend
from .native_transport import _run

def reference_id(value):
    try:
        return int(value)
    except (ValueError, TypeError, OverflowError):
        return value

def collect(dataset, selected_ids, *, backend='rust', rust_command, reference=None):
    validate_backend(backend, rust_command)
    request = {'schema_version': 45, 'node_ids': list(dataset.nodes), 'relation_keys': list(dataset.relations), 'selected_ids': None if selected_ids is None else list(selected_ids), 'ways': [{'key': key, 'nodes': way.node_ids, 'tags': way.tags} for key, way in dataset.ways.items()], 'relations': [{'id': rel.osm_id, 'tags': rel.tags, 'members': [{'kind': m.get('type'), 'reference': reference_id(m.get('ref')), 'role': m.get('role')} for m in rel.members]} for rel in dataset.relations.values()]}
    actual = _run(rust_command, '--structural-qa', request, 300, decoder=decode)
    return actual

def decode(value):
    from .qa_finding import QaFinding
    codes = {'ambiguous_waterway_identity', 'missing_water_type', 'multiple_main_relations', 'waterway_relation_without_main_stream', 'nested_main_relation_unsupported', 'unknown_waterway_member_role', 'deprecated_waterway_tributary_relation', 'duplicate_main_relation_members', 'missing_main_relation_members', 'unsupported_main_waterway_type', 'missing_main_way_nodes', 'move_main_way_fgkz_to_relation', 'redundant_main_way_fgkz', 'main_way_relation_metadata', 'same_name_waterway_continuation'}
    selection_codes = {'skipped_incomplete_extract', 'skipped_standing_water', 'skipped_water_supply'}
    fields = {'code', 'message', 'severity', 'wikidata_id', 'object_type', 'osm_id', 'details'}
    if type(value) is not dict or set(value) != {'schema_version', 'findings'} or type(value['schema_version']) is not int or (value['schema_version'] != 1) or (type(value['findings']) is not list):
        raise ValueError('invalid structural QA response')
    output = []
    for finding in value['findings']:
        if type(finding) is not dict or set(finding) != fields or type(finding['code']) is not str:
            raise ValueError('invalid structural QA finding')
        code = finding['code']
        severities = {'info'} if code in selection_codes else {'warning', 'error'}
        if (
            (code not in codes and code not in selection_codes)
            or type(finding['message']) is not str or not finding['message']
            or type(finding['severity']) is not str or finding['severity'] not in severities
            or type(finding['wikidata_id']) is not str
            or finding['object_type'] not in (None, 'way', 'relation')
            or (finding['osm_id'] is not None and type(finding['osm_id']) is not int)
            or (finding['details'] is not None and type(finding['details']) is not dict)
        ):
            raise ValueError('invalid structural QA finding')
        output.append(QaFinding(**finding))
    return output
