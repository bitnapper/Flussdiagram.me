"""Bounded record-file ingestion for a conservative native publication view."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from .osm import OsmDataset

FIELDS = {'node_ids': ('node', 'nodes'), 'way_ids': ('way', 'ways'), 'relation_ids': ('relation', 'relations')}


def merge_records(dataset, records):
    for obj in records.get('elements', []):
        if 'tag_keys' in obj:
            keys, tags = obj['tag_keys'], obj['tags']
            if (type(keys) is not list or any(type(k) is not str for k in keys)
                    or len(keys) != len(tags) or set(keys) != set(tags)):
                raise ValueError('invalid native PBF tag-key order')
            obj['tags'] = {key: tags[key] for key in keys}
    dataset.merge_json(records)


def _uint(value):
    return type(value) is int and 0 <= value < 2**64


def _read(path, ack, key, limit, *, provenance_only=False):
    schema = 110 if provenance_only else 108
    if (type(ack) is not dict or set(ack) != {'schema_version','key','output_path','bytes','sha256','counts','chunks'}
            or type(ack['schema_version']) is not int or ack['schema_version'] != schema or ack['key'] != key
            or ack['output_path'] != str(path) or not _uint(ack['bytes']) or not _uint(ack['chunks'])
            or type(ack['sha256']) is not str or len(ack['sha256']) != 64
            or any(c not in '0123456789abcdef' for c in ack['sha256'])
            or type(ack['counts']) is not dict or set(ack['counts']) != set(FIELDS)
            or any(not _uint(n) for n in ack['counts'].values())
            or ack['chunks'] != sum((n+4095)//4096 for n in ack['counts'].values())):
        raise ValueError('invalid publication file acknowledgement')
    if provenance_only and ack['counts']['node_ids']:
        raise ValueError('provenance export contains coordinates')
    dataset = OsmDataset(); digest = hashlib.sha256(); count = 0
    with path.open('rb') as stream:
        for field, (kind, collection) in FIELDS.items():
            total = ack['counts'][field]
            for offset in range(0, total, 4096):
                raw = stream.readline(min(limit+1, ack['bytes']-count+1))
                if not raw.endswith(b'\n') or len(raw) > limit:
                    raise ValueError('invalid publication record framing or byte limit')
                count += len(raw); digest.update(raw)
                frame = json.loads(raw)
                if (type(frame) is not dict or set(frame) != {'schema_version','field','offset','records'}
                        or type(frame['schema_version']) is not int or frame['schema_version'] != schema
                        or frame['field'] != field or type(frame['offset']) is not int or frame['offset'] != offset
                        or type(frame['records']) is not dict or set(frame['records']) != {'elements'}
                        or type(frame['records']['elements']) is not list
                        or len(frame['records']['elements']) != min(4096,total-offset)):
                    raise ValueError('invalid publication record block')
                for obj in frame['records']['elements']:
                    if (type(obj) is not dict or obj.get('type') != kind or type(obj.get('id')) is not int
                            or not -(2**63) <= obj['id'] < 2**63):
                        raise ValueError('invalid publication record identity')
                    if provenance_only:
                        topology = 'nodes' if kind == 'way' else 'members'
                        if (set(obj) - {'tag_keys'} != {'type','id','tags',topology}
                                or type(obj.get(topology)) is not list or obj[topology]
                                or type(obj.get('tags')) is not dict
                                or any(type(k) is not str or type(v) is not str for k,v in obj['tags'].items())):
                            raise ValueError('invalid publication provenance record')
                merge_records(dataset, frame['records'])
            if len(getattr(dataset, collection)) != total:
                raise ValueError('invalid publication record count')
        if count != ack['bytes'] or stream.read(1) or digest.hexdigest() != ack['sha256']:
            raise ValueError('invalid publication file length or hash')
    return dataset


def read_publication_file(session, key, *, files, river_way_ids, river_bounds, preserve_tag_order, provenance_only=False):
    with TemporaryDirectory(prefix='riverfahrplan-publication-') as directory:
        path = Path(directory)/'publication.jsonl'
        ack = session.dataset_publication_file(key, files=files, river_way_ids=river_way_ids,
            river_bounds=river_bounds, preserve_tag_order=preserve_tag_order, output_path=path,
            **({'provenance_only':True} if provenance_only else {}))
        try:
            return _read(path, ack, key, session._response_limit, provenance_only=provenance_only)
        except (OSError, TypeError, KeyError, UnicodeError) as error:
            raise ValueError(f'invalid native publication file: {error}') from error
