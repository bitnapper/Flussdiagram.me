"""An intake basin does not hide a proven through source river (#743)."""
from copy import deepcopy
import os
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.model import RiverBranch
from riverfahrplan.model_finalize import through_source_indices
from riverfahrplan.native_model import build_native_river_model
from riverfahrplan.osm import OsmDataset, OsmNode, OsmRelation, OsmWay
from riverfahrplan.svg_renderer import render_svg


def diversion_data(basin=True, direct_dam=False):
    data = OsmDataset()
    points = {1:(0,0), 2:(0,.001), 3:(0,.002), 4:(0,.003),
              5:(.002,.003), 6:(-.002,.003), 7:(-.002,.0031),
              101:(-.0001,.0029),102:(.0001,.0029),103:(.0001,.0031),104:(-.0001,.0031),
              201:(-.001,-.002),202:(.001,-.002),203:(.001,.0005),204:(-.001,.0005)}
    for i,(lon,lat) in points.items(): data.nodes[i] = OsmNode(i,lon,lat)
    data.ways[10] = OsmWay(10,[4,3,2,1],dict(waterway='canal',name='Ableitung',wikidata='Q1'))
    data.relations[50] = OsmRelation(50,dict(type='waterway',waterway='canal',name='Ableitung',wikidata='Q1'),
        [dict(type='way',ref=10,role='main_stream')])
    for wid,nodes in [(20,[5,4]),(21,[4,6]),(22,[4,7])]:
        data.ways[wid] = OsmWay(wid,nodes,dict(waterway='stream',name='Quellfluss'))
    data.relations[60] = OsmRelation(60,dict(type='waterway',waterway='stream',name='Quellfluss',wikidata='Q2'),
        [dict(type='way',ref=i,role='main_stream') for i in (20,21,22)])
    if basin: data.ways[100] = OsmWay(100,[101,102,103,104,101],dict(natural='water',water='basin'))
    data.ways[200] = OsmWay(200,[201,202,203,204,201],dict(natural='water',water='reservoir',name='Stausee'))
    data.ways[300] = OsmWay(300,[201,1,202] if direct_dam else [201,202],dict(waterway='dam'))
    return data


@pytest.mark.parametrize('basin',[False,True])
@pytest.mark.parametrize('direct_dam',[False,True])
def test_full_model_and_native_diversion(basin,direct_dam,tmp_path):
    data = diversion_data(basin,direct_dam)
    model = build_river_model(data,build_graph(data,'Q1'),'Q1')
    assert model.source_kind == 'diversion'
    assert model.source_donor.osm_id == 60 and model.source_donor.name == 'Quellfluss'
    assert model.source_donor.flow_direction == 'left'
    assert (model.source_waterbody is not None) == basin
    assert not any(b.relation_id == 60 for b in model.branches)
    assert model.mouth_receiver.osm_id == 200
    assert any(e.kind == 'dam' for e in model.events) == direct_dam
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if worker:
        assert build_native_river_model(data,'Q1',rust_command=worker).as_dict() == model.as_dict()
    for backend in ['python','rust'] if worker else ['python']:
        out = tmp_path / (backend+'.svg')
        render_svg(model,out,layout_preset='metro',embedded=True,legend=False,backend=backend,rust_command=worker)
        root = ET.parse(out).getroot()
        assert len(root.findall(".//*[@id='source-donor-relation-60']")) == 1
        assert not root.findall(".//*[@data-osm-way-id='20']")
        assert not root.findall(".//*[@data-osm-way-id='21']")
        assert root.find(".//*[@id='passage-way-200']") is not None  # Receiving lake remains visible.


def branches():
    return [RiverBranch(20,'tributary','Quellfluss',4,1,relation_id=60,side='right'),
            RiverBranch(21,'distributary','Quellfluss',4,1,relation_id=60,side='left'),
            RiverBranch(22,'distributary','Quellfluss',4,1,relation_id=60,side='left')]


@pytest.mark.parametrize('case',['base','same_name_only','same_bank','wrong_node','incoming_only',
                                  'different_name','ambiguous','transfer','unknown_transfer'])
def test_through_source_requires_identity_direction_and_unique_candidate(case):
    items = branches()
    valid = case in {'base','transfer'}
    if case == 'same_name_only':
        for b in items: b.relation_id = None
    elif case == 'same_bank': items[0].side = 'left'
    elif case == 'wrong_node': items[0].junction_node_id = 999
    elif case == 'incoming_only': items = items[:1]
    elif case == 'different_name': items[0].label = 'Anderer Fluss'
    elif case == 'ambiguous':
        extra = deepcopy(items)
        for b in extra: b.relation_id = 61
        items += extra
    elif case in {'transfer','unknown_transfer'}:
        items[0].kind = 'transfer'
        items[0].transfer_role = 'destination' if case == 'transfer' else None
    expected = (1,[0,1,2]) if valid else (None,[])
    assert through_source_indices(items,4) == expected
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if worker: assert through_source_indices(items,4,backend='compare',rust_command=worker) == expected


def test_sperrlutter_real_osm_regression(tmp_path):
    data = OsmDataset()
    data.merge_json(json.loads(Path(__file__).with_name('fixtures').joinpath('sperrlutter_diversion_743.json').read_text()))
    model = build_river_model(data,build_graph(data,'Q141853417'),'Q141853417')
    assert model.source_kind == 'diversion'
    assert model.source_donor.osm_id == 2388485
    assert model.source_donor.name == 'Sperrlutter'
    assert model.source_donor.flow_direction == 'left'
    assert model.source_waterbody.osm_id == 1571276044
    assert not any(b.relation_id == 2388485 for b in model.branches)
    assert not any(e.kind == 'dam' for e in model.events)
    assert model.mouth_receiver.osm_id == 15517024
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if worker:
        assert build_native_river_model(data,'Q141853417',rust_command=worker).as_dict() == model.as_dict()
    for backend in ['python','rust'] if worker else ['python']:
        out = tmp_path / (backend+'.svg')
        render_svg(model,out,layout_preset='metro',embedded=True,legend=False,backend=backend,rust_command=worker)
        root = ET.parse(out).getroot()
        assert len(root.findall(".//*[@id='source-donor-relation-2388485']")) == 1
        assert root.find(".//*[@id='source-donor-line']") is not None
        assert root.find(".//*[@id='passage-way-15517024']") is not None
        assert not root.findall(".//*[@data-osm-way-id='1034559981']")
