"""Optional catalogue geometry worker; the pure Python path needs no Rust."""
import json
import math
import subprocess


def _finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def rust_geometries(dataset, groups, command, timeout):
    """Transport only grouped Ways and their referenced nodes, once per catalogue."""
    if not command:
        raise ValueError("Rust-Katalog benötigt --rust-command")
    if not _finite_number(timeout) or timeout <= 0:
        raise ValueError("Rust-Timeout muss positiv und endlich sein")
    way_ids = set().union(*(group['way_ids'] for group in groups.values())) if groups else set()
    node_ids = {node_id for way_id in way_ids if way_id in dataset.ways
                for node_id in dataset.ways[way_id].node_ids}
    request = {
        'schema_version': 1,
        'nodes': [{'id': node_id, 'lon': dataset.nodes[node_id].lon,
                   'lat': dataset.nodes[node_id].lat}
                  for node_id in sorted(node_ids) if node_id in dataset.nodes],
        'ways': [{'id': way_id, 'nodes': dataset.ways[way_id].node_ids}
                 for way_id in sorted(way_ids) if way_id in dataset.ways],
        'groups': [{'id': ident, 'way_ids': sorted(group['way_ids'])}
                   for ident, group in sorted(groups.items())],
    }
    try:
        process = subprocess.run([str(command)],
            input=json.dumps(request, separators=(',', ':'), allow_nan=False),
            text=True, capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"Rust-Katalog konnte nicht ausgeführt werden: {error}") from error
    if process.returncode:
        raise ValueError(f"Rust-Katalog fehlgeschlagen (Exit {process.returncode}): {process.stderr[:1000]}")
    try:
        response = json.loads(process.stdout)
    except (ValueError, TypeError) as error:
        raise ValueError("Rust-Katalog liefert ungültiges JSON") from error
    if (type(response) is not dict or set(response) != {'schema_version', 'groups'}
            or type(response['schema_version']) is not int or response['schema_version'] != 1
            or type(response['groups']) is not list
            or len(response['groups']) != len(groups)):
        raise ValueError("Rust-Katalog liefert eine inkompatible Antwort")
    result = {}
    for expected_id, output in zip(sorted(groups), response['groups']):
        if (type(output) is not dict or set(output) != {
                'id', 'segments', 'missing_way_ids', 'missing_node_ids', 'bbox'}
                or output['id'] != expected_id):
            raise ValueError("Rust-Katalog verändert Gruppen oder deren Reihenfolge")
        for field in ('missing_way_ids', 'missing_node_ids'):
            values = output[field]
            if (type(values) is not list or any(type(v) is not int for v in values)
                    or values != sorted(set(values))):
                raise ValueError(f"Rust-Katalog liefert ungültige {field}")
        segments = output['segments']
        if (type(segments) is not list or any(type(s) is not list or len(s) < 2
                or any(type(p) is not list or len(p) != 2
                       or not all(_finite_number(v) for v in p) for p in s) for s in segments)):
            raise ValueError("Rust-Katalog liefert ungültige Segmente")
        bbox = output['bbox']
        if not segments:
            valid_bbox = bbox is None
        else:
            valid_bbox = (type(bbox) is list and len(bbox) == 4
                          and all(_finite_number(v) for v in bbox)
                          and bbox[0] <= bbox[2] and bbox[1] <= bbox[3])
        if not valid_bbox:
            raise ValueError("Rust-Katalog liefert eine ungültige Bounding Box")
        result[expected_id] = output
    return result
