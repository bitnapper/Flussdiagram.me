"""Direct main-path point events; projected geometry stays at its own boundary."""
import math

from . import feature_specs
from .graph_rust import _run
from .model import RiverEvent


def tagged_event(tags):
    """Return a semantic event kind and only an actual OSM name as label."""
    kind = feature_specs.classify_point_feature(tags)
    if kind is not None:
        # Operating state does not remove an existing physical structure.
        return kind, tags.get('name', '')
    return None


def main_path_events_python(dataset, path, distances):
    events = {}

    def add(node, kind, label=''):
        if node not in distances:
            return
        if node in events:
            if label and label not in events[node].label:
                events[node].label = ' · '.join(part for part in (events[node].label, label) if part)
        else:
            events[node] = RiverEvent(node, distances[node] / 1000, kind, label, osm_id=node)

    add(path[0], 'mouth')
    add(path[-1], 'source')
    for node in path:
        event = tagged_event(dataset.nodes[node].tags)
        if event:
            add(node, *event)
    return events


def feature_rules(scopes=None):
    """Serialize the shared declarative rules, preserving specification order."""
    return [{'kind': spec.kind, 'tags': list(spec.tags),
             'present_tags': list(spec.present_tags), 'variants': [
                 {'kind': v.kind, 'tags': list(v.tags)} for v in spec.variants]}
            for spec in feature_specs.POINT_FEATURES if scopes is None or spec.scope in scopes]


def main_path_events(dataset, path, distances, *, backend='python', rust_command=None):
    if backend not in {'python', 'rust', 'compare'}:
        raise ValueError(f'unknown path events backend: {backend}')
    if backend == 'python':
        return main_path_events_python(dataset, path, distances)
    specs = feature_specs.POINT_FEATURES
    request = {'schema_version': 12,
               'nodes': [{'id': node, 'distance_m': distances[node], 'tags': dataset.nodes[node].tags}
                         for node in path],
               'feature_specs': feature_rules()}
    kinds = {'mouth', 'source'} | {spec.kind for spec in specs} | {v.kind for spec in specs for v in spec.variants}
    order = list(dict.fromkeys([path[0], path[-1], *path[1:-1]]))

    def decode(value):
        if (type(value) is not dict or set(value) != {'schema_version', 'events'}
                or type(value['schema_version']) is not int or value['schema_version'] != 1
                or type(value['events']) is not list):
            raise ValueError('invalid path events schema')
        events = {}
        for item in value['events']:
            if (type(item) is not dict or set(item) != {'node_id', 'km', 'kind', 'label'}
                    or type(item['node_id']) is not int or item['node_id'] not in path
                    or item['node_id'] in events or type(item['kind']) is not str or item['kind'] not in kinds
                    or type(item['label']) is not str
                    or item['label'] not in (
                        {'', dataset.nodes[item['node_id']].tags.get('name', '')}
                        if item['node_id'] in {path[0], path[-1]}
                        else {dataset.nodes[item['node_id']].tags.get('name', '')})
                    or type(item['km']) not in (int, float) or not math.isfinite(item['km'])
                    or item['km'] != distances[item['node_id']] / 1000):
                raise ValueError('invalid path event')
            node = item['node_id']
            if ((node == path[0] and item['kind'] != 'mouth')
                    or (node == path[-1] and node != path[0] and item['kind'] != 'source')
                    or (node not in {path[0], path[-1]} and item['kind'] in {'mouth', 'source'})):
                raise ValueError('invalid terminal event kind')
            events[node] = RiverEvent(node, float(item['km']), item['kind'], item['label'], osm_id=node)
        if (not {path[0], path[-1]} <= events.keys()
                or list(events) != [node for node in order if node in events]):
            raise ValueError('missing terminals or invalid event insertion order')
        return events

    actual = _run(rust_command, '--path-events', request, 300, decoder=decode)
    if backend == 'compare':
        expected = main_path_events_python(dataset, path, distances)
        if expected != actual or list(expected) != list(actual):
            raise ValueError('Rust/Python path events mismatch')
        return expected
    return actual


def side_point_events_python(dataset, nodes, distances):
    events = {}
    for node in nodes:
        event = tagged_event(dataset.nodes[node].tags)
        if event:
            events[node] = RiverEvent(node, distances[node] / 1000, event[0], event[1], osm_id=node)
    return events


def side_point_events(dataset, nodes, distances, *, backend='python', rust_command=None):
    if backend not in {'python', 'rust', 'compare'}:
        raise ValueError(f'unknown side point events backend: {backend}')
    if backend == 'python':
        return side_point_events_python(dataset, nodes, distances)
    nodes = list(nodes)
    request = {'schema_version': 36,
        'nodes': [{'id': n, 'distance_m': distances[n], 'tags': dataset.nodes[n].tags} for n in nodes],
        'feature_specs': feature_rules()}
    kinds = {s.kind for s in feature_specs.POINT_FEATURES} | {v.kind for s in feature_specs.POINT_FEATURES for v in s.variants}
    def decode(value):
        if (type(value) is not dict or set(value) != {'schema_version','events'}
                or type(value['schema_version']) is not int or value['schema_version'] != 1
                or type(value['events']) is not list):
            raise ValueError('invalid side point events schema')
        events = {}
        for e in value['events']:
            if (type(e) is not dict or set(e) != {'node_id','km','kind','label'}
                    or type(e['node_id']) is not int or e['node_id'] not in nodes or e['node_id'] in events
                    or type(e['km']) not in (int,float) or not math.isfinite(e['km'])
                    or e['km'] != distances[e['node_id']] / 1000
                    or type(e['kind']) is not str or e['kind'] not in kinds
                    or type(e['label']) is not str or e['label'] != dataset.nodes[e['node_id']].tags.get('name','')):
                raise ValueError('invalid side point event')
            events[e['node_id']] = RiverEvent(e['node_id'], e['km'], e['kind'], e['label'], osm_id=e['node_id'])
        if list(events) != [n for n in nodes if n in events]:
            raise ValueError('invalid side point insertion order')
        return events
    actual = _run(rust_command, '--path-events', request, 300, decoder=decode)
    if backend == 'compare':
        expected = side_point_events_python(dataset, nodes, distances)
        if actual != expected or list(actual) != list(expected):
            raise ValueError('Rust/Python side point events mismatch')
        return expected
    return actual
