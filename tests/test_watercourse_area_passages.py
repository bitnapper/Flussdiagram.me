"""Watercourse polygons must not create standing-water passages on any route."""
import os

import pytest

from riverfahrplan.osm import OsmDataset, OsmNode, OsmRelation, OsmWay
from riverfahrplan.passages import WaterAreaCandidates, find_passages


@pytest.mark.parametrize('kind', ['river', 'stream', 'canal', 'riverbank', 'lake', 'pond', 'reservoir'])
@pytest.mark.parametrize('object_type', ['way', 'relation'])
@pytest.mark.parametrize('indexed', [False, True])
@pytest.mark.parametrize('backend', ['python', 'compare'])
def test_watercourse_surfaces_do_not_become_lake_passages(kind, object_type, indexed, backend):
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if backend == 'compare' and not worker:
        pytest.skip('native worker required for comparison')
    data = OsmDataset()
    for ident, lon, lat in [(1,0,0),(2,1,0),(3,2,0),
                            (10,-1,-1),(11,3,-1),(12,3,1),(13,-1,1)]:
        data.nodes[ident] = OsmNode(ident,lon,lat)
    tags = dict(natural='water',name='Benannte Wasserfläche')
    tags['waterway' if kind == 'riverbank' else 'water'] = kind
    data.ways[100] = OsmWay(100,[10,11,12,13,10],tags if object_type == 'way' else {})
    if object_type == 'relation':
        data.relations[200] = OsmRelation(200,dict(tags,type='multipolygon'),
            [dict(type='way',ref=100,role='outer')])
    path, distances = [1,2,3], {1:0.,2:1000.,3:2000.}
    candidates = WaterAreaCandidates(data).for_path(path) if indexed else None
    before = data.to_overpass_json()
    actual = find_passages(data,path,distances,None,candidates=candidates,
                           backend=backend,rust_command=worker)
    assert [p.osm_id for p in actual] == ([100 if object_type == 'way' else 200]
        if kind in {'lake','pond','reservoir'} else [])
    assert data.to_overpass_json() == before
