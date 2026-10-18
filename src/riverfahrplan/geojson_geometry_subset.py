"""Serialize GeoJSON dependencies while retaining all relation identities."""
import json
import math
from .structural_qa_rust import reference_id


def _integer(value):
    return isinstance(value, int) and not isinstance(value, bool) and -(2**63) <= value < 2**63


def _coordinate(value):
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except OverflowError:
        return False


def geometry_request(dataset, roots=None, river_id=None):
    relations = [{'key': key, 'id': r.osm_id,
                  'tags': {k: r.tags[k] for k in ('wikidata', 'type', 'waterway') if k in r.tags},
                  'members': [{'kind': m.get('type'), 'reference': reference_id(m.get('ref'))}
                              for m in r.members]} for key, r in dataset.relations.items()]
    if roots is not None:
        fields = {'schema_version', 'river_id', 'node_ids', 'way_ids', 'relation_ids'}
        if (type(roots) is not dict or set(roots) != fields
                or type(roots['schema_version']) is not int or roots['schema_version'] != 93
                or roots['river_id'] != river_id):
            raise ValueError('invalid GeoJSON geometry roots')
        for field in ('node_ids', 'way_ids', 'relation_ids'):
            ids = roots[field]
            if (type(ids) is not list or any(type(i) is not int or not _integer(i) for i in ids)
                    or ids != sorted(set(ids))):
                raise ValueError('invalid GeoJSON geometry root IDs')
        nodes = set(roots['node_ids']); ways = set(roots['way_ids'])
        indexed = {r['key']: r for r in relations}
        for root in roots['relation_ids']:
            current = indexed.get(root)
            stack = [] if current is None else [current]
            seen = set()
            while stack:
                relation = stack.pop()
                if relation['id'] in seen:
                    continue
                seen.add(relation['id'])
                nested = []
                for member in relation['members']:
                    ident = member['reference']
                    # Keep invalid refs in the complete relation request. Native
                    # traversal still reports them if the geometry reaches them.
                    if type(ident) is not int or not _integer(ident):
                        continue
                    if member['kind'] == 'way':
                        ways.add(ident)
                    elif member['kind'] == 'relation' and ident in indexed:
                        nested.append(indexed[ident])
                stack.extend(reversed(nested))
        for key in ways:
            way = dataset.ways.get(key)
            if way is not None:
                nodes.update(way.node_ids)
    node_rows = []
    for key, node in dataset.nodes.items():
        if roots is not None and (not _integer(key) or not _coordinate(node.lon) or not _coordinate(node.lat)):
            raise ValueError('invalid GeoJSON node')
        if roots is None or key in nodes:
            node_rows.append({'key': key, 'lon': node.lon, 'lat': node.lat})
    way_rows = []
    for key, way in dataset.ways.items():
        tags = {k: way.tags[k] for k in ('area', 'natural', 'water') if k in way.tags}
        if roots is not None:
            if not _integer(key) or not isinstance(way.node_ids, (list, tuple)) or any(not _integer(n) for n in way.node_ids):
                raise ValueError('invalid GeoJSON way')
            # Unused objects must not hide malformed/non-finite tag payloads.
            json.dumps(tags, ensure_ascii=False, allow_nan=False)
        if roots is None or key in ways:
            way_rows.append({'key': key, 'nodes': way.node_ids, 'tags': tags})
    return {'nodes': node_rows, 'ways': way_rows, 'relations': relations}
