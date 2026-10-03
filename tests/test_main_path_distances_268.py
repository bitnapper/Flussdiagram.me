"""Main-path order must survive a shorter, separately mapped side channel."""

import pytest

from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset
from riverfahrplan.svg_renderer import render_svg


def case(shortcut):
    dataset = OsmDataset()
    nodes = [
        (1, 10, 50), (2, 10.01, 50), (3, 10.01, 50.01),
        (4, 10, 50.001), (5, 10, 50.02), (6, 10, 50.0005),
        (11, 9.999, 50.0005), (12, 10.001, 50.0005),
        (13, 10.011, 50.0095), (14, 10.011, 50.011),
        (15, 10.009, 50.011), (16, 9.999, 50.002),
        (21, 10.009, 50.01), (22, 10.011, 50.01),
    ]
    dataset.merge_json({'elements': [
        *[{'type': 'node', 'id': n, 'lon': lon, 'lat': lat,
           'tags': {'waterway': 'weir'} if n in (4, 6) else {}}
          for n, lon, lat in nodes],
        {'type': 'way', 'id': 100, 'nodes': [5, 4, 3, 2, 1],
         'tags': {'waterway': 'river', 'name': 'Testfluss'}},
        {'type': 'way', 'id': 300, 'nodes': [11, 12, 13, 14, 15, 16, 11],
         'tags': {'natural': 'water', 'water': 'reservoir', 'name': 'Testteich'}},
        {'type': 'way', 'id': 400, 'nodes': [21, 3, 22],
         'tags': {'waterway': 'dam', 'name': 'Testdamm'}},
        {'type': 'relation', 'id': 900,
         'tags': {'type': 'waterway', 'waterway': 'river', 'wikidata': 'QTEST'},
         'members': [{'type': 'way', 'ref': 100, 'role': 'main_stream'}]},
    ]})
    if shortcut:
        dataset.merge_json({'elements': [
            {'type': 'way', 'id': 200, 'nodes': [4, 6, 1],
             'tags': {'waterway': 'stream', 'name': 'Abkürzung'}},
        ]})
    result = build_graph(dataset, 'QTEST')
    return dataset, result, build_river_model(dataset, result, 'QTEST')


def test_short_side_channel_cannot_change_main_length_order_or_reservoir(tmp_path):
    _, _, baseline = case(False)
    _, graph, model = case(True)
    assert model.main_path == baseline.main_path == [1, 2, 3, 4, 5]
    expected_m = sum(graph.graph[a][b]['length_m']
                     for a, b in zip(model.main_path, model.main_path[1:]))
    assert model.main_length_km == pytest.approx(expected_m / 1000)
    assert model.main_length_km == pytest.approx(baseline.main_length_km)
    passage = next(p for p in model.passages if p.osm_id == 300)
    before = sum(graph.graph[a][b]['length_m'] for a, b in [(1, 2)]) / 1000
    assert passage.downstream_node_id == 3
    assert passage.upstream_node_id == 4
    assert before < passage.downstream_km < passage.upstream_km < model.main_length_km
    dam = next(e for e in model.events if e.osm_id == 400)
    assert dam.km == passage.downstream_km
    assert dam.match_method == 'passage_downstream_boundary'
    weir = next(e for e in model.events if e.node_id == 4)
    assert weir.km == passage.upstream_km
    side = next(b for b in model.branches if 200 in b.way_ids)
    assert side.rejoin_km == passage.upstream_km
    assert side.junction_km == 0
    side_weir = next(e for e in side.side_events if e.node_id == 6)
    assert side_weir.side_distance_km > 0
    assert side_weir.side_distance_km < side.path_length_km
    render_svg(model, tmp_path / 'river.svg')
