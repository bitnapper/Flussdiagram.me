"""Proven fish-pass polygon crossings become events, never standing-water models."""
from dataclasses import asdict
import os

import pytest

from riverfahrplan.graph import build_graph
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.osm import OsmDataset, OsmNode, OsmRelation, OsmWay
from riverfahrplan.worker_session import RustWorkerSession


def dataset(location='middle', relation=False, named=True):
    data = OsmDataset()
    for i in range(1,5): data.nodes[i] = OsmNode(i,0,(i-1)*.001)
    data.ways[10] = OsmWay(10,[4,3,2,1],dict(waterway='river',name='Testfluss',wikidata='Q1'))
    data.relations[50] = OsmRelation(50,dict(type='waterway',waterway='river',name='Testfluss',wikidata='Q1'),
        [dict(type='way',ref=10,role='main_stream')])
    west,east,south,north = -.001,.001,.0005,.0025
    if location == 'source': south,north = .0025,.0035
    if location == 'mouth': south,north = -.0005,.0005
    if location in {'contained','hole'}: south,north = -.001,.004
    if location == 'outside': west,east = 1,2
    if location == 'side':
        data.nodes[5] = OsmNode(5,.002,.002); data.nodes[6] = OsmNode(6,.002,.001)
        data.ways[20] = OsmWay(20,[3,5,6,2],dict(waterway='stream',name='Seitenarm'))
        data.relations[50].members.append(dict(type='way',ref=20,role='side_stream'))
        west,east,south,north = .0015,.0025,.0008,.0022
    for i,(lon,lat) in enumerate([(west,south),(east,south),(east,north),(west,north)],101):
        data.nodes[i] = OsmNode(i,lon,lat)
    tags = dict(natural='water',water='fish_pass')
    if named: tags['name']='Fischaufstieg'
    data.ways[100] = OsmWay(100,[101,102,103,104,101],tags.copy())
    if relation:
        data.relations[200] = OsmRelation(200,dict(tags,type='multipolygon'),[dict(type='way',ref=100,role='outer')])
        if location == 'hole':
            for i,(lon,lat) in enumerate([(-.0005,-.0005),(.0005,-.0005),(.0005,.0035),(-.0005,.0035)],111):
                data.nodes[i]=OsmNode(i,lon,lat)
            data.ways[110]=OsmWay(110,[111,112,113,114,111],{})
            data.relations[200].members.append(dict(type='way',ref=110,role='inner'))
    return data


@pytest.mark.parametrize('location',['middle','source','mouth','contained','outside','side'])
@pytest.mark.parametrize('relation',[False,True])
@pytest.mark.parametrize('named',[False,True])
def test_fish_pass_area_model_and_native_features(location, relation, named):
    data=dataset(location,relation,named)
    model=build_river_model(data,build_graph(data,'Q1'),'Q1')
    assert model.source_waterbody is None
    assert model.mouth_receiver is None
    assert not model.passages
    ident=200 if relation else 100
    expected=[e for e in model.events if e.kind=='fish_pass']
    side=[e for b in model.branches for e in b.side_events if e.kind=='fish_pass']
    assert len(expected)==int(location not in {'outside','side'})
    assert len(side)==int(location=='side')
    for event in expected+side:
        assert event.osm_id==ident and event.object_type==('relation' if relation else 'way')
        assert event.label==('Fischaufstieg' if named else '')
        assert event.matched_km_range[0] < event.matched_km_range[1]
    worker=os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if not worker: return
    with RustWorkerSession(worker) as session:
        session.import_dataset('data',data)
        session.dataset_model_start('data','Q1',save_as='model')
        assert session.get('model',pointer='/source_waterbody') is None
        assert session.get('model',pointer='/mouth_waterbody') is None
        session.dataset_model_features('data','model',save_as='model')
        assert session.get('model',pointer='/passages') == []
        actual=[e for e in session.get('model',pointer='/projected_events') if e['kind']=='fish_pass']
        assert actual == [asdict(e) for e in expected]
        if location=='side':
            for stage in ['connections','transfers','side_networks','branches']:
                getattr(session,'dataset_model_'+stage)('data','model',save_as='model')
            branches=session.get('model',pointer='/branches')
            actual=[e for b in branches for e in b['side_events'] if e['kind']=='fish_pass']
            assert actual == [asdict(e) for e in side]
    if location=='side':
        from copy import deepcopy
        from riverfahrplan.hydrology import attach_side_features
        branches=deepcopy(model.branches)
        for branch in branches: branch.side_events.clear()
        attach_side_features(data,build_graph(data,'Q1'),branches,set(model.main_path),model.events,
            main_passages=model.passages,backend='compare',rust_command=worker)
        assert [asdict(e) for b in branches for e in b.side_events if e.kind=='fish_pass'] == [asdict(e) for e in side]


def test_hole_does_not_create_a_fish_pass_event():
    data=dataset('hole',True)
    model=build_river_model(data,build_graph(data,'Q1'),'Q1')
    assert not model.passages and not any(e.kind=='fish_pass' for e in model.events)
    worker=os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if worker:
        with RustWorkerSession(worker) as session:
            session.import_dataset('data',data)
            session.dataset_model_start('data','Q1',save_as='model')
            session.dataset_model_features('data','model',save_as='model')
            assert not session.get('model',pointer='/passages')
            assert not any(e['kind']=='fish_pass' for e in session.get('model',pointer='/projected_events'))


@pytest.mark.parametrize('backend',['python','rust'])
@pytest.mark.parametrize('shown',[False,True])
@pytest.mark.parametrize('location',['middle','side'])
def test_area_event_uses_fish_symbol_and_existing_visibility_option(tmp_path, backend, shown, location):
    import xml.etree.ElementTree as ET
    from riverfahrplan.svg_renderer import render_svg
    worker=os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if backend=='rust' and not worker: pytest.skip('native worker required')
    data=dataset(location)
    model=build_river_model(data,build_graph(data,'Q1'),'Q1')
    output=tmp_path/'fish.svg'
    render_svg(model,output,show_fish_passes=shown,backend=backend,rust_command=worker)
    def visible_elements(element):
        # Definitions are shared resources, not an additional visible event.
        if element.tag == '{http://www.w3.org/2000/svg}defs':
            return
        yield element
        for child in element:
            yield from visible_elements(child)
    symbols=[e for e in visible_elements(ET.parse(output).getroot())
             if 'fish-pass-symbol' in e.get('class','').split()]
    assert len(symbols)==int(shown)
