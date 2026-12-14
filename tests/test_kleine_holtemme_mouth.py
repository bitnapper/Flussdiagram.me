"""Regression for a mapped confluence lying inside an unrelated water polygon."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from native_test_api import build_river_model, render_svg
from riverfahrplan.osm import OsmDataset


@pytest.fixture
def confluence():
    path = Path(__file__).with_name('fixtures') / 'kleine_holtemme_mouth.json'
    data = OsmDataset()
    data.merge_json(json.loads(path.read_text(encoding='utf-8')))
    return data


def test_kleine_holtemme_flows_into_holtemme(confluence, tmp_path):
    model = build_river_model(confluence, None, 'Q137673901')
    assert model.mouth_node_id == 11300255868
    assert (model.mouth_receiver.osm_id, model.mouth_receiver.name) == (846672214, 'Holtemme')
    assert model.mouth_receiver.wikidata_id == 'Q471338'
    path = tmp_path / 'kleine-holtemme.svg'
    render_svg(model, path, layout_preset='metro', embedded=True)
    root = ET.parse(path).getroot()
    assert root.find(".//*[@id='mouth-receiver-way-846672214']") is not None
    assert root.find(".//*[@id='mouth-receiver-way-1561757810']") is None


@pytest.mark.parametrize('variant', ['named_waterbody', 'no_destination', 'no_mouth_role'])
def test_water_polygon_retains_priority_without_explicit_confluence_evidence(confluence, variant):
    if variant == 'named_waterbody':
        confluence.ways[1561757810].tags['name'] = 'Becken'
    elif variant == 'no_destination':
        confluence.relations[20043455].tags.pop('destination')
    else:
        confluence.relations[20043455].members = [
            member for member in confluence.relations[20043455].members if member['role'] != 'mouth'
        ]
    model = build_river_model(confluence, None, 'Q137673901')
    assert model.mouth_receiver.osm_id == 1561757810
