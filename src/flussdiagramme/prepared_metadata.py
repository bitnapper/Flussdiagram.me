"""Read native publication metadata without rebuilding tags or model provenance."""
import hashlib
import json
import os
from pathlib import Path
import re
from types import SimpleNamespace
from .worker_session import RustWorkerSession


def read(value, dataset, river_id, key, session, prepared_qa):
    if not isinstance(session, RustWorkerSession) or prepared_qa is None:
        raise ValueError('prepared metadata requires its caller-owned worker and QA')
    if type(value) is not dict or set(value) != {'path', 'ack'}:
        raise ValueError('invalid prepared metadata handoff')
    path = Path(value['path']); ack = value['ack']
    if (type(ack) is not dict or set(ack) != {'schema_version', 'key', 'river_id', 'output_path', 'bytes', 'sha256'}
            or type(ack['schema_version']) is not int or ack['schema_version'] != 123
            or ack['key'] != key or ack['river_id'] != river_id or ack['output_path'] != os.fspath(path)
            or type(ack['bytes']) is not int or not 0 < ack['bytes'] <= session._response_limit
            or type(ack['sha256']) is not str or not re.fullmatch('[0-9a-f]{64}', ack['sha256'])):
        raise ValueError('invalid prepared metadata acknowledgement')
    try:
        with path.open('rb') as stream: content = stream.read(ack['bytes'] + 1)
    except OSError as error:
        raise ValueError('cannot read prepared metadata') from error
    if len(content) != ack['bytes'] or hashlib.sha256(content).hexdigest() != ack['sha256']:
        raise ValueError('invalid prepared metadata bytes or hash')
    try:
        metadata = json.loads(content)
        canonical = json.dumps(metadata, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    except (ValueError, UnicodeDecodeError) as error:
        raise ValueError('invalid prepared metadata JSON') from error
    if type(metadata) is not dict or canonical != content or type(metadata.get('osm_objects')) is not list:
        raise ValueError('invalid prepared publication metadata')
    collections = {'node':dataset.nodes, 'way':dataset.ways, 'relation':dataset.relations}
    roles = {'main', 'event', 'event_boundary', 'branch', 'branch_junction', 'side_event', 'passage',
             'mouth_receiver', 'source_waterbody', 'source_donor', 'source_branch'}
    previous = None
    for obj in metadata['osm_objects']:
        if (type(obj) is not dict or list(obj) != ['object_type', 'osm_id', 'roles', 'tags']
                or type(obj['object_type']) is not str or obj['object_type'] not in collections
                or type(obj['osm_id']) is not int):
            raise ValueError('invalid prepared metadata object')
        identity = obj['object_type'], obj['osm_id']
        if previous is not None and identity <= previous: raise ValueError('invalid prepared metadata order')
        previous = identity
        source = collections[obj['object_type']].get(obj['osm_id'])
        if (source is None or type(obj['tags']) is not dict or obj['tags'] != source.tags
                or list(obj['tags']) != list(source.tags)):
            raise ValueError('invalid prepared metadata tag provenance')
        if (type(obj['roles']) is not list or not obj['roles']
                or any(type(role) is not str or role not in roles for role in obj['roles'])
                or obj['roles'] != sorted(set(obj['roles']))):
            raise ValueError('invalid prepared metadata roles')
    # The existing finding decoder now uses the native file's diagnostic view,
    # rather than fields reconstructed on the Python RiverModel.
    for field in ('incomplete_side_stream_paths', 'terminal_connection_diagnostics'):
        if type(metadata.get(field, [])) is not list or any(type(item) is not dict for item in metadata.get(field, [])):
            raise ValueError('invalid prepared diagnostic provenance')
    from .model_qa_rust import collect
    findings = collect(dataset, None, SimpleNamespace(wikidata_id=river_id, metadata=metadata),
                       backend='rust', rust_command=session, reference=None,
                       retained_model_key=key, prepared_qa=prepared_qa)
    if [finding.as_dict() for finding in findings] != metadata.get('qa_findings'):
        raise ValueError('invalid prepared metadata QA binding')
    return metadata, findings
