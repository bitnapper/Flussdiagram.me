"""Altwasser areas remain in exports; only established waterway branches render."""
from copy import deepcopy
from dataclasses import replace

import pytest

from riverfahrplan.geojson import river_geojson
from riverfahrplan.model import MouthReceiver, RiverPassage
from riverfahrplan.svg_renderer import render_svg
from test_mouth_waterbody_253 import dataset, model
from test_side_identity_272 import dataset as side_dataset, model as side_model
from riverfahrplan.osm import OsmNode, OsmWay


@pytest.mark.parametrize('layout', ['metro', 'compact', 'wide'])
@pytest.mark.parametrize('role', ['passage', 'mouth', 'source'])
@pytest.mark.parametrize('scale', ['uniform', 'proportional'])
def test_oxbow_is_omitted_before_layout_without_mutating_export_model(tmp_path, layout, role, scale):
    river = model(dataset())
    waterbody = MouthReceiver('way', 30, 'Altwasser-Test', 'oxbow')
    river = replace(river, branches=[], passages=[], mouth_receiver=None, source_waterbody=None)
    baseline = deepcopy(river)
    if role == 'passage':
        river.passages = [RiverPassage('way', 30, 'oxbow', 'Altwasser-Test', 1, 2, 0, river.main_length_km)]
    elif role == 'mouth':
        river.mouth_receiver = waterbody
    else:
        river.source_waterbody = waterbody
    original = deepcopy(river)
    target = tmp_path / 'oxbow.svg'
    expected = tmp_path / 'baseline.svg'
    options = dict(layout_preset=layout, vertical_scale=scale, debug=True, legend=True)
    render_svg(river, target, **options)
    render_svg(baseline, expected, **options)
    # No shape, label, hitbox, legend or extra spacing remains from the area.
    assert target.read_text() == expected.read_text()
    assert 'Altwasser-Test' not in target.read_text()
    assert river == original
    collection = river_geojson(river, dataset())
    features = [f for f in collection['features'] if f['properties'].get('kind') == 'oxbow']
    assert features
    assert all(f['properties']['osm_way_ids'] == [30] for f in features)
    assert all(f['geometry']['type'] == 'Polygon' for f in features)


@pytest.mark.parametrize('layout', ['metro', 'compact', 'wide'])
def test_established_side_stream_and_highlight_identity_remain_visible(tmp_path, layout):
    data = side_dataset(spillways_in_relation=True)
    river = side_model(data)
    branch = next(b for b in river.branches if b.kind == 'side_stream' and b.relation_id == 534579)
    # A mapped Altwasser area overlaps the real relation-defined side network.
    for n, (x, y) in enumerate([(10.40, 51.75), (10.46, 51.75), (10.46, 51.78), (10.40, 51.78)], 100):
        data.nodes[n] = OsmNode(n, x, y)
    data.ways[99] = OsmWay(99, [100, 101, 102, 103, 100],
                          {'natural': 'water', 'water': 'oxbow', 'name': 'Altwasserfläche'})
    river.passages.append(RiverPassage('way', 99, 'oxbow', 'Altwasserfläche',
                                      river.mouth_node_id, river.source_node_id, 0, river.main_length_km))
    target = tmp_path / 'side.svg'
    render_svg(river, target, layout_preset=layout, legend=True)
    svg = target.read_text()
    assert f'id="branch-path-way-{branch.way_id}"' in svg
    assert f'data-osm-way-id="{branch.way_id}"' in svg
    assert branch.label in svg
    assert 'Altwasserfläche' not in svg
    collection = river_geojson(river, data)
    side = next(f for f in collection['features'] if f['properties'].get('kind') == 'side_stream'
                and 534579 in f['properties']['osm_relation_ids'])
    assert branch.way_id in side['properties']['osm_way_ids']
    assert side['geometry']
    oxbow = next(f for f in collection['features'] if f['properties'].get('kind') == 'oxbow')
    assert oxbow['properties']['osm_way_ids'] == [99]
    assert oxbow['geometry']['type'] == 'Polygon'
