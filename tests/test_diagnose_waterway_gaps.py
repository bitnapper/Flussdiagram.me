import runpy
from pathlib import Path

import pytest


SCAN = runpy.run_path(str(Path(__file__).parents[1] / 'scripts/diagnose-waterway-gaps.py'))['scan']


@pytest.mark.parametrize('mode,expected', [
    ('gap', True), ('connected', False), ('target_tunnel', False), ('edge', False),
])
def test_downstream_gap_candidates(mode, expected):
    nodes = [(10., 51.001), (10.001, 51.001), (10.0011, 51.0005), (10.0011, 51.0015)]
    ways = [[1, 2], [3, 4]]
    target_tags = {'waterway': 'stream'}
    if mode == 'connected':
        ways[1].insert(1, 2)
    if mode == 'target_tunnel':
        target_tags['tunnel'] = 'culvert'
    data = {'elements': [
        *[dict(type='node', id=i, lon=lon, lat=lat)
          for i, (lon, lat) in enumerate(nodes, 1)],
        dict(type='way', id=50, nodes=ways[0], tags={'waterway': 'stream'}),
        dict(type='way', id=51, nodes=ways[1], tags=target_tags),
    ]}
    east = 10.00105 if mode == 'edge' else 10.002
    rows = SCAN(data, (9.999, 51., east, 51.002), 12, 30)
    assert bool(rows) == expected
    if expected:
        row, = rows
        assert row['osm_node_ids'] == [2]
        assert row['osm_way_ids'] == [50, 51]
        assert row['distance_m'] == pytest.approx(7., abs=.2)
