"""Association and projection of network point features onto the selected stem."""
import math

from .feature_specs import NETWORK_NODE_SCOPE, classify_network_node_feature
from .graph_rust import _run
from .model import RiverEvent
from .path_events import feature_rules, tagged_event


def project_network_node_features_python(dataset, result, path, distances, assigned_nodes, *, audit=None):
    """Project tagged nodes associated with target-relation Ways onto its path.

    The normal mapping is Relation -> member Way -> referenced feature Node.
    Direct node relation members remain supported as an alternative mapping.
    Nodes already on the selected main path were assigned before this function
    and are deliberately skipped.
    """
    events = []
    seen = set(assigned_nodes)
    segments = [
        (a_id, b_id)
        for a_id, b_id in zip(path, path[1:])
        if a_id in dataset.nodes and b_id in dataset.nodes
    ]
    if not segments:
        return events

    for relation in dataset.relations.values():
        member_way_ids = {
            int(member["ref"])
            for member in relation.members
            if member.get("type") == "way" and member.get("ref") is not None
        }
        if not member_way_ids.intersection(result.main_way_ids):
            continue
        way_node_ids = {
            node_id
            for way_id in member_way_ids
            if way_id in dataset.ways
            for node_id in dataset.ways[way_id].node_ids
        }
        direct_node_ids = {
            int(member["ref"])
            for member in relation.members
            if member.get("type") == "node" and member.get("ref") is not None
        }
        for node_id in sorted(way_node_ids | direct_node_ids):
            if node_id in seen or node_id not in dataset.nodes:
                continue
            node = dataset.nodes[node_id]
            semantic = tagged_event(node.tags)
            if classify_network_node_feature(node.tags) is None:
                continue

            best = None
            for a_id, b_id in segments:
                a = dataset.nodes[a_id]
                b = dataset.nodes[b_id]
                latitude = math.radians((a.lat + b.lat + node.lat) / 3)
                scale = math.cos(latitude)
                ax, ay = a.lon * scale, a.lat
                bx, by = b.lon * scale, b.lat
                px, py = node.lon * scale, node.lat
                dx, dy = bx - ax, by - ay
                length_squared = dx * dx + dy * dy
                if not length_squared:
                    fraction = 0.0
                else:
                    fraction = max(
                        0.0,
                        min(
                            1.0,
                            ((px - ax) * dx + (py - ay) * dy) / length_squared,
                        ),
                    )
                projected_x = ax + fraction * dx
                projected_y = ay + fraction * dy
                offset_squared = (
                    (px - projected_x) ** 2 + (py - projected_y) ** 2
                )
                candidate = (offset_squared, a_id, b_id, fraction)
                if best is None or candidate < best:
                    best = candidate

            _offset, a_id, b_id, fraction = best
            segment_length = result.graph[a_id][b_id]["length_m"]
            if audit is not None:
                audit.append({"node_id": node_id, "segment_node_ids": [a_id, b_id],
                              "fraction": fraction, "offset_squared": _offset})
            events.append(
                RiverEvent(
                    node_id=node_id,
                    km=(distances[a_id] + fraction * segment_length) / 1000,
                    kind=semantic[0],
                    label=semantic[1],
                    object_type="node",
                    osm_id=node_id,
                    match_method=(
                        "network_node_projection"
                        if node_id in way_node_ids
                        else "relation_node_projection"
                    ),
                )
            )
            seen.add(node_id)
    return events


def project_network_node_features(dataset, result, path, distances, assigned_nodes, *,
                                  backend='python', rust_command=None):
    if backend not in {'python', 'rust', 'compare'}:
        raise ValueError(f'unknown network projection backend: {backend}')
    if backend == 'python':
        return project_network_node_features_python(dataset, result, path, distances, assigned_nodes)
    relations = []
    needed_ways = set()
    needed_nodes = set(path)
    for rel in dataset.relations.values():
        way_ids = [int(m['ref']) for m in rel.members if m.get('type') == 'way' and m.get('ref') is not None]
        node_ids = [int(m['ref']) for m in rel.members if m.get('type') == 'node' and m.get('ref') is not None]
        relations.append({'id': rel.osm_id, 'way_ids': way_ids, 'node_ids': node_ids})
        if result.main_way_ids.intersection(way_ids):
            needed_ways.update(way_ids)
            needed_nodes.update(node_ids)
    ways = [dataset.ways[wid] for wid in needed_ways if wid in dataset.ways]
    needed_nodes.update(n for way in ways for n in way.node_ids)
    nodes = [dataset.nodes[n] for n in needed_nodes if n in dataset.nodes]
    segments = [{'nodes': [a, b], 'length_m': result.graph[a][b]['length_m'],
                 'start_distance_m': distances[a]}
                for a, b in zip(path, path[1:]) if a in dataset.nodes and b in dataset.nodes]
    request = {'schema_version': 13, 'nodes': [
        {'id': n.osm_id, 'lon': n.lon, 'lat': n.lat, 'tags': n.tags} for n in nodes],
        'ways': [{'id': w.osm_id, 'nodes': w.node_ids} for w in ways], 'relations': relations,
        'main_way_ids': list(result.main_way_ids), 'assigned_node_ids': list(assigned_nodes),
        'segments': segments, 'feature_specs': feature_rules(),
        'network_feature_specs': feature_rules((NETWORK_NODE_SCOPE,))}
    segment_map = {tuple(s['nodes']): s for s in segments}
    known_nodes = {n.osm_id for n in nodes}
    origins = {}
    for index, rel in enumerate(relations):
        if not result.main_way_ids.intersection(rel['way_ids']):
            continue
        way_nodes = {n for wid in rel['way_ids'] if wid in dataset.ways for n in dataset.ways[wid].node_ids}
        for node in way_nodes.union(rel['node_ids']):
            if node in known_nodes:
                origins.setdefault(node, (index, 'network_node_projection' if node in way_nodes else 'relation_node_projection'))
    kinds = {s['kind'] for s in request['feature_specs']} | {
        v['kind'] for s in request['feature_specs'] for v in s['variants']}

    def decode(value):
        if (type(value) is not dict or set(value) != {'schema_version', 'events'}
                or type(value['schema_version']) is not int or value['schema_version'] != 1
                or type(value['events']) is not list):
            raise ValueError('invalid network projection schema')
        events, audit, seen, previous = [], [], set(assigned_nodes), None
        for item in value['events']:
            if (type(item) is not dict or set(item) != {'node_id', 'km', 'kind', 'label', 'match_method',
                                                       'segment_node_ids', 'fraction', 'offset_squared'}
                    or type(item['node_id']) is not int or item['node_id'] not in known_nodes
                    or item['node_id'] in seen or type(item['kind']) is not str or item['kind'] not in kinds
                    or item['node_id'] not in origins
                    or type(item['label']) is not str or item['label'] != dataset.nodes[item['node_id']].tags.get('name', '')
                    or type(item['match_method']) is not str or item['match_method'] not in {
                        'network_node_projection', 'relation_node_projection'}
                    or type(item['segment_node_ids']) is not list or len(item['segment_node_ids']) != 2
                    or any(type(n) is not int for n in item['segment_node_ids'])
                    or tuple(item['segment_node_ids']) not in segment_map
                    or any(type(item[k]) not in (float, int) or not math.isfinite(item[k])
                           for k in ('fraction', 'offset_squared', 'km'))
                    or not 0 <= item['fraction'] <= 1 or item['offset_squared'] < 0):
                raise ValueError('invalid projected event')
            segment = segment_map[tuple(item['segment_node_ids'])]
            km = (segment['start_distance_m'] + item['fraction'] * segment['length_m']) / 1000
            if item['km'] != km:
                raise ValueError('invalid projected kilometre')
            node = item['node_id']
            relation_index, method = origins[node]
            position = (relation_index, node)
            if item['match_method'] != method or (previous is not None and position <= previous):
                raise ValueError('invalid projection provenance or order')
            events.append(RiverEvent(node, float(item['km']), item['kind'], item['label'],
                                     osm_id=node, match_method=item['match_method']))
            audit.append({k: item[k] for k in ('node_id', 'segment_node_ids', 'fraction', 'offset_squared')})
            seen.add(node)
            previous = position
        return events, audit

    actual, audit = _run(rust_command, '--network-projection', request, 300, decoder=decode)
    if backend == 'compare':
        expected_audit = []
        expected = project_network_node_features_python(dataset, result, path, distances, assigned_nodes, audit=expected_audit)
        if expected != actual or audit != expected_audit:
            raise ValueError('Rust/Python network projection mismatch: events or selected segment')
        return expected
    return actual


