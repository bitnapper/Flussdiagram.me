"""Native inner side-route paths, clamped elbows, lane offsets and chevrons."""
from copy import deepcopy
import pytest
from riverfahrplan import river_render_plan_rust as native
import native_test_api as svg
from test_graph_rust import worker
from test_side_event_svg_rust import side_model
VARIANTS = ['ordinary', 'fractional_flat', 'fractional_metro', 'tiny', 'collapsed', 'long', 'reverse_interval', 'outside', 'no_ports', 'zero_length', 'no_length', 'short', 'no_routes', 'missing_outlet', 'duplicate_port', 'huge_way_ids', 'many_routes', 'reverse_ports']

def route_model(variant):
    model = side_model('bridge', variant)
    b = model.branches[0]
    if variant == 'reverse_interval':
        b.side_paths[1]['start_distance_km'] = 4.0
        b.side_paths[1]['end_distance_km'] = 1.0
    if variant == 'outside':
        b.side_paths[1]['start_distance_km'] = -2.0
        b.side_paths[1]['end_distance_km'] = 8.0
    if variant == 'no_routes':
        b.side_paths = []
    if variant == 'missing_outlet':
        b.connections[0]['role'] = 'unknown'
    if variant == 'duplicate_port':
        b.connections.append({'node_id': 10, 'role': 'outlet', 'km': 3.0})
    if variant == 'huge_way_ids':
        b.way_id = 2 ** 80
        b.side_paths[1]['way_ids'] = [2 ** 85, 2 ** 90 + 1]
    if variant == 'many_routes':
        b.side_paths.extend([deepcopy(b.side_paths[1]) for _ in range(4)])
    if variant == 'reverse_ports':
        b.connections[0]['km'] = 8.0
        b.connections[-1]['km'] = 2.0
    return model
