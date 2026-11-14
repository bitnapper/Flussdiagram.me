"""Native standing-water selection, geodesy, directed ports and full exports."""
from copy import deepcopy
import json
from pathlib import Path
import pytest
from riverfahrplan import connected_waterbodies as water
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.osm import OsmWay,OsmNode,OsmRelation
from riverfahrplan.regional import build_regional_site
from riverfahrplan.resources import default_web_dir
from test_connected_waterbodies import fixture
from test_passage_nodes_rust import fixtures
worker=fixtures.worker


def data(case):
    d=fixture()
    if case=='nearby':
        for n in [4,5,6,7]:d.nodes[n].lat+=.1
    if case=='missing_node':del d.nodes[4]
    if case=='nonfinite':d.nodes[4].lon=float('nan')
    if case=='invalid':d.ways[20].node_ids=[4,6,5,7,4]
    if case=='reservoir':d.ways[20].tags={'landuse':'reservoir','name:de':'Stausee'}
    if case=='flowing_area':d.ways[20].tags['water']='river'
    if case=='stream_area':d.ways[20].tags['water']='stream'
    if case=='riverbank':d.ways[20].tags['waterway']='riverbank'
    if case=='bad_qid':d.ways[20].tags['wikidata']='Q0'
    if case=='identity_collision':d.ways[20].tags['wikidata']='Q1'
    if case=='no_success':return d,set()
    if case=='no_qid':d.ways[20].tags.pop('wikidata')
    if case in {'relation','island','inside_island','nested','unknown_role','missing_member','split_relation'}:
        d.relations[30]=OsmRelation(30,{'type':'multipolygon','natural':'water','water':'lake','name':'See'},[{'type':'way','ref':20,'role':'outer'}])
        if case=='nested':d.relations[30].members.append({'type':'relation','ref':31})
        if case=='unknown_role':d.relations[30].members[0]['role']='unknown'
        if case=='missing_member':d.relations[30].members.append({'type':'way','ref':999,'role':'outer'})
        if case in {'island','inside_island'}:
            for i,(x,y) in enumerate([(10.007,50.9995),(10.013,50.9995),(10.013,51.0005),(10.007,51.0005)],40):d.nodes[i]=OsmNode(i,x,y)
            d.ways[40]=OsmWay(40,[40,41,42,43,40],{})
            d.relations[30].members.append({'type':'way','ref':40,'role':'inner'})
            if case=='inside_island':d.ways[10].node_ids=[44,45];d.nodes[44]=OsmNode(44,10.008,51);d.nodes[45]=OsmNode(45,10.012,51)
        if case=='split_relation':
            d.ways[20].node_ids=[4,5,6];d.ways[21]=OsmWay(21,[6,7,4],{});d.relations[30].members.append({'type':'way','ref':21,'role':'outer'})
    if case in {'grouped','separate','overlap'}:
        for i,(x,y) in enumerate([(10.017,50.999),(10.019,50.999),(10.019,51.001),(10.017,51.001)],40):d.nodes[i]=OsmNode(i,x,y)
        d.ways[40]=OsmWay(40,[40,41,42,43,40],dict(d.ways[20].tags))
        if case=='overlap':
            for n in [40,41,42,43]:d.nodes[n].lon-=.005
        if case=='separate':d.ways[20].tags.pop('wikidata');d.ways[40].tags.pop('wikidata')
    if case in {'tangent','shared_tangent'}:
        d.nodes[1].lon,d.nodes[1].lat=10.002,51.003;d.nodes[2].lon,d.nodes[2].lat=10.004,51.001;d.nodes[3].lon,d.nodes[3].lat=10.002,51.002
        if case=='shared_tangent':d.ways[10].node_ids=[1,7]
    return d,{'Q1'}


def snapshot(root):
    return {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}


CASES=['base','nearby','missing_node','nonfinite','invalid','reservoir','flowing_area','stream_area','riverbank','bad_qid','identity_collision','no_success','no_qid',
       'relation','island','inside_island','nested','unknown_role','missing_member','split_relation','grouped','separate','overlap','tangent','shared_tangent']

@pytest.mark.parametrize('identity',['Q1','R777','W888'])
def test_prepare_transfers_only_selected_geometries(identity,worker,monkeypatch):
    from riverfahrplan import connected_waterbodies_rust as native
    d=fixture();catalogue=build_catalogue(d,{'Q1'})
    river=next(f for f in catalogue['features'] if f['properties'].get('wikidata_id')=='Q1')
    river['properties']['river_id']=identity
    outside=deepcopy(river);outside['properties']['river_id']='QOUTSIDE'
    no_geometry=deepcopy(river);no_geometry['geometry']=None
    catalogue['features'].extend([outside,no_geometry])
    before=deepcopy(catalogue);seen=[];original=native._run
    def checked(command,flag,request,timeout,*,decoder):
        if request.get('mode')=='prepare':
            seen.append(request)
            assert request['catalogue']['features']==[river]
        return original(command,flag,request,timeout,decoder=decoder)
    monkeypatch.setattr(native,'_run',checked)
    expected=water.prepare_waterbodies_python(d,catalogue,{identity})
    actual=native.prepare(d,catalogue,{identity},backend='compare',rust_command=worker,reference=lambda:expected)
    assert len(seen)==1 and catalogue==before
    assert json.dumps(actual,ensure_ascii=False)==json.dumps(expected,ensure_ascii=False)

@pytest.mark.parametrize('case',CASES)
@pytest.mark.parametrize('backend',['rust','compare'])
def test_complete_waterbody_publication_matches_reference(case,backend,worker,tmp_path):
    d,ids=data(case);outputs=[]
    for choice in ['python',backend]:
        root=tmp_path/choice;c=build_catalogue(d,ids);m={'rivers':[]};findings=[]
        count=water.publish_connected_waterbodies(d,c,m,root,ids,findings=findings,backend=choice,rust_command=worker)
        if case == 'stream_area':
            assert count == 0
        outputs.append((count,json.dumps(c,ensure_ascii=False),json.dumps(m,ensure_ascii=False),findings,snapshot(root)))
    assert outputs[0]==outputs[1]


@pytest.mark.parametrize('backend',['rust','compare'])
@pytest.mark.parametrize('standalone',[False,True])
def test_regional_native_publication_and_refresh_bytes(backend,standalone,worker,tmp_path):
    outputs=[]
    for choice in ['python',backend]:
        root=tmp_path/choice
        report=build_regional_site(fixture(),root,default_web_dir(),wikidata_ids=['Q1'],model_backend=choice,
                                   rust_command=worker,standalone_svg=standalone)
        assert report['summary']['failed_rivers']==0
        assert report['connected_waterbodies']['published']==1
        before=snapshot(root/'waterbodies')
        assert water.refresh_waterbody_diagrams(root,backend=choice,rust_command=worker)==1
        assert snapshot(root/'waterbodies')==before
        outputs.append({p:(root/p).read_bytes() for p in ['manifest.json','catalogue.geojson','web-index.json',
                      'waterbodies/Q2/waterbody.json','waterbodies/Q2/Q2.geojson','waterbodies/Q2/Q2.svg']})
    assert outputs[0]==outputs[1]


def test_native_geometry_metrics_and_ports_do_not_call_python_algorithms(worker,monkeypatch,tmp_path):
    root=tmp_path/'site'
    def forbidden(*a,**k):raise AssertionError('Python standing-water algorithm executed')
    for name in ['prepare_waterbodies_python','diagram_data_python','_area','_perimeter','_relation_polygon','Polygon','shape','unary_union','nearest_points']:
        monkeypatch.setattr(water,name,forbidden)
    report=build_regional_site(fixture(),root,default_web_dir(),wikidata_ids=['Q1'],model_backend='rust',rust_command=worker)
    assert report['connected_waterbodies']['published']==1
    assert water.refresh_waterbody_diagrams(root,backend='rust',rust_command=worker)==1


@pytest.mark.parametrize('failure',['schema','identity','area','geometry','objects','timeout'])
def test_invalid_native_plan_cannot_publish(failure,worker,monkeypatch,tmp_path):
    from riverfahrplan import connected_waterbodies_rust as native
    d=fixture();catalogue=build_catalogue(d,{'Q1'});manifest={'rivers':[]};before=deepcopy((catalogue,manifest))
    original=native._run
    def broken(command,flag,request,timeout,*,decoder):
        def corrupt(value):
            if failure=='schema':value['schema_version']=True
            elif failure=='timeout':raise ValueError('timeout')
            else:
                record=value['result']['records'][0]
                if failure=='identity':record['model']['river_id']='../../escape'
                if failure=='area':record['model']['area_m2']=-1
                if failure=='geometry':record['feature']['geometry']['type']='Point'
                if failure=='objects':record['model']['metadata']['osm_objects'][0]['osm_id']=999
            return decoder(value)
        return original(command,flag,request,timeout,decoder=corrupt)
    monkeypatch.setattr(native,'_run',broken)
    with pytest.raises(ValueError):water.publish_connected_waterbodies(d,catalogue,manifest,tmp_path/'site',{'Q1'},backend='rust',rust_command=worker)
    assert (catalogue,manifest)==before
    assert not (tmp_path/'site').exists()


@pytest.mark.parametrize('case',['through','source','mouth','unknown_order','qa_error','reversed','overlap_boundary','relocated_source','duplicate','fallback','multiple_outflows','unique_through'])
def test_native_directed_ports_and_primary_proof(case,worker):
    from test_waterbody_radial import inputs
    from riverfahrplan.connected_waterbodies_rust import ports
    identity={'object_type':'way','osm_id':10}
    body,polygon,rivers=inputs([[-1,1],[1,1],[3,1]])
    fallback={}
    if case=='source':body,polygon,rivers=inputs([[2,1],[3,1]],source=identity)
    if case=='mouth':body,polygon,rivers=inputs([[3,1],[2,1]],mouth=identity)
    if case=='unknown_order':body,polygon,rivers=inputs([[-1,1],[1,1],[3,1]],order=None)
    if case in {'qa_error','reversed'}:rivers[0][1]['metadata']={'qa_findings':[{'severity':'error'} if case=='qa_error' else {'code':'reversed_main_way'}]}
    if case=='overlap_boundary':body,polygon,rivers=inputs([[-1,0],[1,0],[3,0]])
    if case=='relocated_source':body,polygon,rivers=inputs([[2.1,1],[3,1]],source=identity)
    if case=='duplicate':rivers[0][2]['features']*=2
    if case=='fallback':
        fallback={'Q2':rivers[0][2]['features'][0]['geometry']}
        rivers[0][2]['features']=[]
    if case in {'multiple_outflows','unique_through'}:
        if case=='multiple_outflows':body,polygon,rivers=inputs([[1,1],[3,1]])
        extra=deepcopy(rivers[0]);extra[0]['river_id']='Q3';extra[0]['name']='Other'
        extra[2]['features'][0]['geometry']['coordinates']=[[1,1],[1,3]]
        rivers.append(extra)
    expected=water.diagram_data_python(body,polygon,rivers,fallback)
    actual=ports(body,polygon,rivers,fallback,backend='compare',rust_command=worker,reference=lambda:expected)
    assert json.dumps(actual,ensure_ascii=False)==json.dumps(expected,ensure_ascii=False)


def test_native_concave_shore_matches_python(worker):
    from test_waterbody_radial import concave_shore_inputs
    from riverfahrplan.connected_waterbodies_rust import ports
    from riverfahrplan.waterbody_radial import render_radial

    body, polygon, rivers = concave_shore_inputs()
    expected = water.diagram_data_python(body, polygon, rivers, {})
    data, primary, _ = ports(body, polygon, rivers, {}, backend='compare',
                             rust_command=worker, reference=lambda: expected)
    assert [p['shore_order'] for p in data['ports']] == [1, 0, 2, 3]
    svg = render_radial(data, primary, backend='compare', rust_command=worker)
    data['ports'].reverse()
    assert render_radial(data, primary, backend='compare', rust_command=worker) == svg
