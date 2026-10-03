"""Reduced topology from #272 exports: canal plus separate spillway routes.

Coordinates and shared IDs are from the user-provided OSM-derived models.
Intermediate geometry is omitted; this is not a complete OSM extract.
"""
import pytest

from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset


COORDS = {
    1069202529: (10.4564866, 51.7660483),
    389688060: (10.4449697, 51.7626997),
    6455080747: (10.4448327, 51.7627407),
    1069202595: (10.4182972, 51.769567),
    1069202473: (10.3919368, 51.7635488),
    1492731040: (10.4383343, 51.7607244),
    6455080746: (10.4449629, 51.7628237),
    283406048: (10.4238324, 51.7734961),
    389712715: (10.4231917, 51.7758594),
}


def dataset(spillways_in_relation=False, connected=True):
    coords = dict(COORDS)
    # Identical coordinates with a different OSM node are a crossing, not a join.
    canal_contact = 389688060 if connected else 999
    if not connected:
        coords[999] = coords[389688060]
    ways = [
        (14391188, [1069202529, 389688060, 6455080747, 1069202595, 1069202473],
         {'waterway': 'stream', 'name': 'Große Söse'}),
        (375671861, [1492731040, canal_contact, 6455080746, 283406048, 389712715],
         {'waterway': 'ditch', 'name': 'Morgenbrodtstaler Graben'}),
        (688391142, [6455080746, 6455080747],
         {'waterway': 'stream', 'intermittent': 'yes'}),
        (375671857, [283406048, 1069202595],
         {'waterway': 'ditch', 'intermittent': 'yes'}),
    ]
    relation_ways = [375671861]
    if spillways_in_relation:
        relation_ways += [688391142, 375671857]
    data = OsmDataset()
    data.merge_json({'elements': [
        *[{'type': 'node', 'id': node, 'lon': lon, 'lat': lat,
           'tags': {'waterway': 'weir'} if node == 389688060 else {}}
          for node, (lon, lat) in coords.items()],
        *[{'type': 'way', 'id': ident, 'nodes': nodes, 'tags': tags}
          for ident, nodes, tags in ways],
        {'type': 'relation', 'id': 3814886,
         'tags': {'type': 'waterway', 'waterway': 'stream', 'name': 'Große Söse', 'wikidata': 'Q89827788'},
         'members': [{'type': 'way', 'ref': 14391188, 'role': 'main_stream'}]},
        {'type': 'relation', 'id': 534579,
         'tags': {'type': 'waterway', 'waterway': 'canal', 'name': 'Morgenbrodtstaler Graben', 'wikidata': 'Q89890970'},
         'members': [{'type': 'way', 'ref': ident, 'role': 'main_stream'} for ident in relation_ways]},
    ]})
    return data


def model(data, qid='Q89827788'):
    return build_river_model(data, build_graph(data, qid), qid)


def test_independent_spillways_do_not_become_named_canal_side_network():
    data = dataset()
    result = model(data)
    assert not any(b.kind == 'side_stream' and b.relation_id == 534579 for b in result.branches)
    assert any(b.relation_id == 534579 for b in result.branches)
    assert {6455080747, 1069202595} <= {b.junction_node_id for b in result.branches}
    assert result.main_path == [1069202473, 1069202595, 6455080747, 389688060, 1069202529]
    baseline = dataset()
    del baseline.ways[688391142]
    del baseline.ways[375671857]
    assert result.main_length_km == pytest.approx(model(baseline).main_length_km)
    for qid in ['Q89827788', 'Q89890970']:
        river = model(data, qid)
        assert [e.km for e in river.events] == sorted(e.km for e in river.events)
        assert all(0 <= e.km <= river.main_length_km for e in river.events)


def test_genuine_relation_side_network_remains_visible():
    result = model(dataset(spillways_in_relation=True))
    branch = next(b for b in result.branches if b.kind == 'side_stream' and b.relation_id == 534579)
    assert branch.label == 'Morgenbrodtstaler Graben'
    assert {c['node_id'] for c in branch.connections} == {389688060, 6455080747, 1069202595}


def test_same_coordinates_without_shared_node_do_not_join_waterways():
    result = model(dataset(connected=False))
    assert not any(b.relation_id == 534579 for b in result.branches)
    assert result.main_path == [1069202473, 1069202595, 6455080747, 389688060, 1069202529]
