"""Regression for a mapped confluence lying inside an unrelated water polygon."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from native_test_api import build_graph, build_river_model, collect_osm_qa_findings, process, render_svg
from flussdiagramme.osm import OsmDataset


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


def test_publication_reports_the_flowline_gap_before_the_confluence(confluence, tmp_path):
    model = process('Q137673901', confluence, tmp_path / 'river.json', tmp_path / 'river.svg')
    finding, = [f for f in model.metadata['qa_findings'] if f['code'] == 'standing_water_passage_flowline']
    assert (finding['severity'], finding['object_type'], finding['osm_id']) == ('warning', 'way', 1561757810)
    assert 'waterway=flowline' in finding['message']
    assert finding['details']['way_ids'] == [1054252153]


@pytest.mark.parametrize('tags', [{'waterway': 'flowline'}, {'tunnel': 'culvert'}, {'tunnel': 'yes'}])
def test_flowline_or_tunnel_before_the_confluence_does_not_warn(confluence, tags):
    graph = build_graph(confluence, 'Q137673901')
    model = build_river_model(confluence, None, 'Q137673901')
    assert model.passages
    confluence.ways[1054252153].tags.update(tags)
    findings = collect_osm_qa_findings(confluence, graph, model)
    assert not any(f.code == 'standing_water_passage_flowline' for f in findings)
