"""Metro side arms need joined diagonals and spine, not capped subpaths."""
import pytest
from riverfahrplan.model import RiverBranch
from riverfahrplan.svg_renderer import _metro_ports


def arm(ports):
    return RiverBranch(way_id=10, kind='side_stream', label='Seitenarm',
                       junction_node_id=1, junction_km=0, rejoin_node_id=2,
                       rejoin_km=10, connections=ports)


@pytest.mark.parametrize('sign', [-1, 1])
@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('span', [10, 200])
def test_two_port_path_has_continuous_joins(sign, reverse, span):
    ports = [{'node_id': 1, 'km': 0, 'role': 'outlet'},
             {'node_id': 2, 'km': 10, 'role': 'inlet'}]
    if reverse:
        ports.reverse()
    branch = arm(ports)
    path, start, end, geometry = _metro_ports(branch, 100, 100 + sign * 40,
                                             lambda km: span - km * span / 10)
    assert path.count('M ') == 1
    assert path.count('L ') == 3
    assert len(geometry) == 2
    assert start <= end
    assert [g[0] for g in geometry] == ports  # flow metadata and port order retained


def test_multiport_network_retains_separate_connections():
    branch = arm([{'node_id': 1, 'km': 0, 'role': 'outlet'},
                  {'node_id': 2, 'km': 10, 'role': 'inlet'},
                  {'node_id': 3, 'km': 5, 'role': 'inlet'}])
    path, _, _, geometry = _metro_ports(branch, 100, 140, lambda km: 200 - 20 * km)
    assert path.count('M ') == 4
    assert len(geometry) == 3
