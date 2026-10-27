"""Relation identity/name remain authoritative at a differently named mouth Way."""
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

import pytest

from riverfahrplan.direct_branches import select_direct_branches
from riverfahrplan.graph import build_graph, select_main_path
from riverfahrplan.model import RiverModel
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from riverfahrplan.water_features import waterway_relation_index
from riverfahrplan.wikidata_tributaries import build_export
from riverfahrplan.svg_renderer import render_svg

WORKER = Path(__file__).resolve().parents[1]/'rust/catalogue-geometry/target/debug/riverfahrplan-catalogue-geometry'


def select(way_name='Sachsengraben', relation_name='Uffe', backend='python', relation=True):
    data = OsmDataset()
    for i,lon,lat in [(1,10.,50.),(2,10.,50.001),(3,10.,50.002),(4,9.999,50.001)]:
        data.nodes[i] = OsmNode(i,lon,lat)
    data.ways[100] = OsmWay(100,[3,2,1],{'waterway':'river','wikidata':'Q872343','name':'Wieda'})
    data.ways[200] = OsmWay(200,[4,2],{'waterway':'river','wikidata':'Q200680','name':way_name,'alt_name':'Uffe'})
    if relation:
        data.relations[3824516] = OsmRelation(3824516,{'type':'waterway','waterway':'river','name':relation_name,'alt_name':'Sachsengraben','wikidata':'Q200680'},[{'type':'way','ref':200}])
    graph = build_graph(data,'Q872343')
    _,mouth,path = select_main_path(graph)
    distances = {path[0]:0.}
    for a,b in zip(path,path[1:]): distances[b]=distances[a]+graph.graph[a][b]['length_m']
    before=deepcopy(data.to_overpass_json())
    branches, suppressed, incomplete = select_direct_branches(data,graph,path,distances,set(path),
        {n:i for i,n in enumerate(path)},mouth,'Wieda',set(),set(),set(),waterway_relation_index(data),
        backend=backend,rust_command=str(WORKER))
    assert data.to_overpass_json()==before
    assert not suppressed and not incomplete
    return branches[0], path


@pytest.mark.parametrize('backend',['python','rust','compare'])
@pytest.mark.parametrize('way_name,relation_name,relation,label,source,flags',[
    ('Sachsengraben','Uffe',True,'Uffe','relation',[]),
    ('Uffe','Uffe',True,'Uffe','relation',[]),
    ('','Uffe',True,'Uffe','relation',['name_from_relation_missing_way_name']),
    ('Sachsengraben','',True,'Sachsengraben','way',[]),
    ('Sachsengraben','',False,'Sachsengraben','way',[]),
])
def test_relation_name_priority_and_fallbacks(backend,way_name,relation_name,relation,label,source,flags):
    if backend!='python' and not WORKER.is_file(): pytest.skip('Rust debug worker not built')
    branch,_=select(way_name,relation_name,backend,relation)
    assert branch.label==label and branch.name_source==source
    assert branch.qa_flags==flags
    assert branch.kind=='tributary' and branch.wikidata_id=='Q200680'
    assert branch.relation_id==(3824516 if relation else None)
    assert branch.junction_node_id==2 and branch.junction_km>0
    if backend!='python':
        reference,_=select(way_name,relation_name,'python',relation)
        assert asdict(branch)==asdict(reference)


@pytest.mark.parametrize('backend',['python','rust'])
def test_export_enriches_existing_tributary_regardless_of_way_name(backend):
    if backend!='python' and not WORKER.is_file(): pytest.skip('Rust debug worker not built')
    branch,path=select(backend=backend)
    model=RiverModel(wikidata_id='Q872343',name='Wieda',source_node_id=3,mouth_node_id=1,
                     main_length_km=1,main_path=path,branches=[branch])
    existing={'rank':'normal','mainsnak':{'snaktype':'value','datavalue':{'value':{'id':'Q200680'}}},'qualifiers':{}}
    entities={'Q872343':{'id':'Q872343','claims':{'P974':[existing]}},'Q200680':{'id':'Q200680','claims':{}}}
    before=deepcopy(entities)
    lines,rows=build_export(model,entities,diagram_retrieved='2026-10-27',osm_retrieved='2026-10-27')
    assert any(line.startswith('Q872343|P974|Q200680|P2148|') and 'https://flussdiagram.me/#wikidata=Q872343' in line for line in lines)
    row=next(row for row in rows if row['direction']=='Q872343 P974 Q200680')
    assert row['status']=='ready' and row['name']=='Uffe'
    assert entities==before


@pytest.mark.parametrize('backend',['python','rust'])
def test_wieda_svg_uses_uffe_relation_name(backend, tmp_path):
    if backend!='python' and not WORKER.is_file(): pytest.skip('Rust debug worker not built')
    branch,path=select(backend=backend)
    model=RiverModel(wikidata_id='Q872343',name='Wieda',source_node_id=3,mouth_node_id=1,
                     main_length_km=1,main_path=path,branches=[branch])
    output=tmp_path/'wieda.svg'
    render_svg(model,output,backend=backend,rust_command=str(WORKER))
    svg=output.read_text()
    assert 'Uffe' in svg
    assert 'Sachsengraben' not in svg
