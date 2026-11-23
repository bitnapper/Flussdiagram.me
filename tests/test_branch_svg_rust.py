"""Native compact/wide branch paths, tunnels and directional chevrons."""
from copy import deepcopy
import pytest
from riverfahrplan import river_render_plan_rust as native
import native_test_api as svg
from riverfahrplan.model import RiverModel, RiverBranch
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_river_render_plan_rust import options

def network(variant):
    connections = [{'node_id': 10, 'km': 2.0, 'role': 'outlet'}, {'node_id': 20, 'km': 8.0, 'role': 'inlet'}]
    branch = RiverBranch(123, 'side_stream', 'Nebenarm', 10, 2.0, side='left', rejoin_node_id=20, rejoin_km=8.0, connections=connections, path_node_ids=[10, 20], underground_sections=[[3.0, 7.0]])
    if variant == 'reverse':
        branch.path_node_ids.reverse()
    if variant == 'short':
        connections[1]['km'] = 2.01
        branch.rejoin_km = 2.01
    if variant == 'single':
        connections[1]['km'] = 2.0
        branch.rejoin_km = 2.0
    if variant == 'whole_tunnel':
        branch.underground = True
    if variant == 'multi':
        connections.insert(1, {'node_id': 30, 'km': 5.0, 'role': 'outlet'})
    if variant == 'unknown':
        connections[1].pop('role')
        branch.path_node_ids = []
    if variant == 'duplicate_node':
        connections.append({'node_id': 10, 'km': 4.0, 'role': 'outlet'})
    if variant == 'no_ports':
        branch.connections = []
    if variant == 'outside':
        branch.underground_sections = [[-2.0, 12.0], [8.0, 1.0]]
    if variant in ['tributary', 'distributary', 'contact', 'transfer', 'fish']:
        branch.kind = 'waterway_contact' if variant == 'contact' else 'tributary' if variant == 'fish' else variant
        branch.underground = True
        if variant == 'fish':
            branch.waterway_type = 'fish_pass'
    if variant == 'huge_id':
        branch.way_id = 2 ** 80
    if variant == 'right':
        branch.side = 'right'
    return RiverModel('Q1', 'Test', 1, 2, 10.0, [], branches=[branch])
VARIANTS = ['reverse', 'short', 'single', 'whole_tunnel', 'multi', 'unknown', 'duplicate_node', 'no_ports', 'outside', 'tributary', 'distributary', 'contact', 'transfer', 'fish', 'huge_id', 'right']

@pytest.mark.parametrize('preset', ['compact', 'wide'])
def test_native_full_svg_blocks_reference(preset, worker, monkeypatch, tmp_path):
    model = network('multi')
    a, b = (tmp_path / 'python.svg', tmp_path / 'rust.svg')
    svg.render_svg(model, a, layout_preset=preset)

    def forbidden(*a, **kw):
        raise AssertionError('Python branch serializer executed')
    pass
    svg.render_svg(model, b, layout_preset=preset, backend='rust', rust_command=worker)
    assert a.read_bytes() == b.read_bytes()
