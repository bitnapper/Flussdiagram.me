from contextlib import nullcontext
import json
import os
from pathlib import Path

import pytest
from shapely.geometry import shape

from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from riverfahrplan.connected_waterbodies import publish_connected_waterbodies
from riverfahrplan.catalogue_tiles import write_web_catalogue
from riverfahrplan.catalogue import build_catalogue
from riverfahrplan.pipeline import load_dataset_file
from riverfahrplan.regional import build_regional_site
from riverfahrplan.resources import default_web_dir


def fixture():
    dataset = OsmDataset()
    for ident, (lon,lat) in enumerate([(10,51),(10.01,51),(10.02,51),
                                     (10.004,50.999),(10.016,50.999),(10.016,51.001),(10.004,51.001)],1):
        dataset.nodes[ident] = OsmNode(ident,lon,lat)
    dataset.ways[10] = OsmWay(10,[1,2,3],{'waterway':'stream','name':'Bach','wikidata':'Q1'})
    dataset.ways[20] = OsmWay(20,[4,5,6,7,4],{'natural':'water','water':'lake','name':'See','wikidata':'Q2'})
    return dataset


def publish(dataset, tmp_path):
    catalogue=build_catalogue(dataset, {'Q1'})
    manifest={'rivers':[]}
    count=publish_connected_waterbodies(dataset,catalogue,manifest,tmp_path,{'Q1'})
    return count,catalogue,manifest


def test_connected_lake_has_detail_area_polygon_and_radial_diagram(tmp_path):
    count,catalogue,manifest=publish(fixture(),tmp_path)
    assert count==1
    entry=manifest['rivers'][0]
    assert entry['entity_kind']=='waterbody' and entry['wikidata_id']=='Q2'
    assert entry['diagram_available'] and (tmp_path/entry['artifacts']['svg']).is_file()
    assert 'data-embedded="true"' in (tmp_path/entry['artifacts']['svg']).read_text()
    model=json.loads((tmp_path/entry['artifacts']['river_json']).read_text())
    assert 180000 < model['area_m2'] < 200000
    assert 'main_length_km' not in model and 'volume' not in model
    assert model['connections']==[{'river_id':'Q1','name':'Bach'}]
    assert model['diagram']['primary_selection']=='no_proven_outflow'
    assert all(p['direction']=='unknown' for p in model['diagram']['ports'])
    write_web_catalogue(catalogue,manifest,tmp_path)
    index=json.loads((tmp_path/'web-index.json').read_text())
    assert index['rivers'][0][-4:]==['waterbodies/Q2','waterbody',['Q1'],True]
    tile=json.loads((tmp_path/'catalogue-tiles'/index['tiles'][0][2]).read_text())
    assert any(f['geometry']['type'] in {'Polygon','MultiPolygon'} for f in tile['features'])


def test_nearby_lake_is_not_connected(tmp_path):
    dataset=fixture()
    for n in [4,5,6,7]:dataset.nodes[n].lat+=.1
    assert publish(dataset,tmp_path)[0]==0


def test_multipolygon_island_and_member_way_are_respected(tmp_path):
    dataset=fixture()
    dataset.relations[30]=OsmRelation(30,{'type':'multipolygon','natural':'water','water':'lake','name':'See'},
                                    [{'type':'way','ref':20,'role':'outer'}])
    assert publish(dataset,tmp_path)[0]==1  # tagged outer must not become second lake
    for ident,(lon,lat) in enumerate([(10.003,50.998),(10.017,50.998),(10.017,51.002),(10.003,51.002)],40):
        dataset.nodes[ident]=OsmNode(ident,lon,lat)
    dataset.ways[40]=OsmWay(40,[40,41,42,43,40],{})
    # Outer is enlarged; the old lake ring becomes an island around the route.
    dataset.relations[30].members=[{'type':'way','ref':40,'role':'outer'}, {'type':'way','ref':20,'role':'inner'}]
    dataset.nodes[44]=OsmNode(44,10.008,51)
    dataset.nodes[45]=OsmNode(45,10.012,51)
    dataset.ways[10].node_ids=[44,45]  # entire flowing segment lies inside the island
    assert publish(dataset,tmp_path)[0]==0


def test_missing_boundary_node_does_not_invent_area(tmp_path):
    dataset=fixture();del dataset.nodes[4]
    assert publish(dataset,tmp_path)[0]==0


def test_same_name_without_wikidata_keeps_separate_identities(tmp_path):
    dataset=fixture();dataset.ways[20].tags.pop('wikidata')
    for ident,(lon,lat) in enumerate([(10.017,50.999),(10.019,50.999),(10.019,51.001),(10.017,51.001)],40):
        dataset.nodes[ident]=OsmNode(ident,lon,lat)
    dataset.ways[40]=OsmWay(40,[40,41,42,43,40],dict(dataset.ways[20].tags))
    count,_,manifest=publish(dataset,tmp_path)
    assert count==2
    assert {e['river_id'] for e in manifest['rivers']}=={'W20','W40'}


def test_full_build_keeps_river_results_and_publishes_connected_lake(tmp_path):
    dataset=fixture()
    dataset.ways[20].tags.update({'alt_name':'Stausee', 'name:source':'Messtischblatt'})
    messages=[]
    report=build_regional_site(dataset,tmp_path/'dist',default_web_dir(),wikidata_ids=['Q1'],progress=messages.append)
    assert report['summary']['rendered_rivers']==1 and report['summary']['failed_rivers']==0
    assert report['connected_waterbodies']['published']==1
    assert (tmp_path/'dist/waterbodies/Q2/waterbody.json').is_file()
    lake=json.loads((tmp_path/'dist/waterbodies/Q2/waterbody.json').read_text())
    assert {p['direction'] for p in lake['diagram']['ports']}=={'inflow','outflow'}
    assert lake['diagram']['primary_outflow_id']=='Q1'
    index=json.loads((tmp_path/'dist/web-index.json').read_text())
    lake_row=next(row for row in index['rivers'] if row[0]=='Q2')
    assert lake_row[1]=='See' and lake_row[9]=='Bach'
    assert lake_row[11]==['Stausee']
    assert (tmp_path/'dist/waterbodies/Q2/Q2.svg').is_file()
    river=json.loads((tmp_path/'dist/rivers/Q1/river.json').read_text())
    assert river['main_length_km'] > 0 and river['main_path']


def test_boundary_tangency_requires_shared_osm_node(tmp_path):
    dataset=fixture()
    dataset.nodes[1].lon,dataset.nodes[1].lat=10.002,51.003
    dataset.nodes[2].lon,dataset.nodes[2].lat=10.004,51.001
    dataset.nodes[3].lon,dataset.nodes[3].lat=10.002,51.002
    assert publish(dataset,tmp_path)[0]==0
    dataset.ways[10].node_ids=[1,7]
    assert publish(dataset,tmp_path)[0]==1


def test_polygon_tile_clipping_keeps_area_and_drops_boundary_only_pieces():
    from riverfahrplan.catalogue_tiles import _polygons
    from shapely.geometry import GeometryCollection, Polygon, LineString
    polygon=Polygon([(0,0),(1,0),(1,1),(0,0)])
    line=LineString([(2,0),(2,1)])
    assert _polygons(line) is None
    assert _polygons(GeometryCollection([polygon,line])).equals(polygon)


def test_polygonize_warning_identifies_osm_object_without_dropping_valid_result(tmp_path, monkeypatch):
    import warnings
    import riverfahrplan.connected_waterbodies as module
    from shapely.geometry import Polygon
    dataset = fixture()
    dataset.relations[30] = OsmRelation(30, {'type':'multipolygon', 'natural':'water',
                                           'water':'lake', 'name':'See'},
                                       [{'type':'way', 'ref':20, 'role':'outer'}])
    def warned_polygon(dataset, obj):
        warnings.warn('invalid value encountered in polygonize', RuntimeWarning)
        return Polygon([(dataset.nodes[n].lon, dataset.nodes[n].lat) for n in dataset.ways[20].node_ids])
    monkeypatch.setattr(module, '_relation_polygon', warned_polygon)
    findings = []
    catalogue = build_catalogue(dataset, {'Q1'})
    with warnings.catch_warnings(record=True) as leaked:
        warnings.simplefilter('always')
        count = publish_connected_waterbodies(dataset, catalogue, {'rivers':[]}, tmp_path,
                                              {'Q1'}, findings=findings)
    assert count == 1 and not leaked
    assert findings == [{'code':'waterbody_geometry_warning', 'object_type':'relation',
                         'osm_id':30, 'name':'See',
                         'detail':'RuntimeWarning: invalid value encountered in polygonize'}]


def test_geos_error_skips_only_affected_waterbody_and_records_identity(tmp_path, monkeypatch):
    import riverfahrplan.connected_waterbodies as module
    from shapely.errors import GEOSException
    dataset = fixture()
    dataset.relations[30] = OsmRelation(30, {'type':'multipolygon', 'natural':'water', 'water':'lake'},
                                       [{'type':'way', 'ref':20, 'role':'outer'}])
    dataset.ways[40] = OsmWay(40, [4,5,6,7,4], {'natural':'water', 'water':'pond'})
    def fail(*args):
        raise GEOSException('TopologyException: test geometry')
    monkeypatch.setattr(module, '_relation_polygon', fail)
    findings = []
    assert publish_connected_waterbodies(dataset, build_catalogue(dataset, {'Q1'}),
                                        {'rivers':[]}, tmp_path, {'Q1'}, findings=findings) == 1
    assert findings[0]['osm_id'] == 30
    assert findings[0]['code'] == 'waterbody_geometry_error'


def test_waterbody_cli_uses_one_configured_rust_session(tmp_path, monkeypatch):
    from riverfahrplan import connected_waterbodies, web_assets, worker_session

    worker = object()
    calls = []

    def session(command):
        calls.append(command)
        return nullcontext(worker)

    def render(output, *, backend, rust_command):
        assert (output, backend, rust_command) == (tmp_path, "rust", worker)
        return 1

    monkeypatch.setenv("BUILD_RUST_COMMAND", "configured-worker")
    monkeypatch.setattr(worker_session, "RustWorkerSession", session)
    monkeypatch.setattr(connected_waterbodies, "refresh_waterbody_diagrams", render)
    monkeypatch.setattr(web_assets, "prepare_web_site", lambda *args, **kwargs: ({}, 1))
    assert web_assets.main([str(tmp_path), "--waterbody-diagrams"]) == 0
    assert calls == ["configured-worker"]


def test_site_update_generates_existing_waterbody_diagrams_without_rerendering_rivers(tmp_path, monkeypatch):
    worker = os.environ.get("RIVERFAHRPLAN_TEST_RUST_COMMAND")
    if not worker:
        pytest.skip("optional Rust worker required")
    from riverfahrplan import connected_waterbodies
    from riverfahrplan.web_assets import main
    output=tmp_path/'dist'
    build_regional_site(fixture(),output,default_web_dir(),wikidata_ids=['Q1'])
    river_path=output/'rivers/Q1/Q1.svg'
    before=(river_path.read_bytes(), river_path.stat().st_mtime_ns)
    manifest_path=output/'manifest.json'
    manifest=json.loads(manifest_path.read_text())
    lake=next(e for e in manifest['rivers'] if e.get('entity_kind')=='waterbody')
    (output/lake['artifacts'].pop('svg')).unlink()
    lake['diagram_available']=False
    manifest_path.write_text(json.dumps(manifest))
    def forbidden(*args, **kwargs):
        pytest.fail("Python standing-water geometry or ports were called")

    monkeypatch.setattr(connected_waterbodies, "diagram_data_python", forbidden)
    monkeypatch.setattr(connected_waterbodies, "_perimeter", forbidden)
    assert main([str(output), '--waterbody-diagrams', '--rust-command', worker]) == 0
    manifest=json.loads(manifest_path.read_text())
    lake=next(e for e in manifest['rivers'] if e.get('entity_kind')=='waterbody')
    assert lake['diagram_available'] and (output/lake['artifacts']['svg']).is_file()
    row=next(r for r in json.loads((output/'web-index.json').read_text())['rivers'] if r[0]=='Q2')
    assert row[8] is True
    assert before==(river_path.read_bytes(), river_path.stat().st_mtime_ns)
    feature=next(f for f in json.loads((output/'catalogue.geojson').read_text())['features'] if f['id']=='Q2')
    assert feature['properties']['diagram_available']


def test_optional_standalone_lake_has_heading_and_web_svg_does_not(tmp_path):
    from riverfahrplan.connected_waterbodies import refresh_waterbody_diagrams
    output=tmp_path/'dist'
    build_regional_site(fixture(),output,default_web_dir(),wikidata_ids=['Q1'],standalone_svg=True)
    entry=next(e for e in json.loads((output/'manifest.json').read_text())['rivers'] if e.get('entity_kind')=='waterbody')
    assert 'class="heading"' not in (output/entry['artifacts']['svg']).read_text()
    export=output/entry['artifacts']['standalone_svg']
    assert 'class="heading"' in export.read_text()
    refresh_waterbody_diagrams(output)
    assert export.is_file() and 'class="heading"' in export.read_text()


def test_geodesic_perimeter_includes_island_shores():
    from shapely.geometry import Polygon, MultiPolygon
    from riverfahrplan.connected_waterbodies import _perimeter
    outer = [(10,51),(10.01,51),(10.01,51.01),(10,51.01),(10,51)]
    island = [(10.002,51.002),(10.004,51.002),(10.004,51.004),(10.002,51.004),(10.002,51.002)]
    plain, hole = Polygon(outer), Polygon(outer,[island])
    assert _perimeter(hole) > _perimeter(plain)
    assert abs(_perimeter(hole)-_perimeter(plain)-_perimeter(Polygon(island))) < .0001
    assert abs(_perimeter(MultiPolygon([plain]))-_perimeter(plain)) < .0001
