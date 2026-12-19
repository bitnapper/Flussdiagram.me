import json
from pathlib import Path

import pytest
from shapely.geometry import box, mapping

from flussdiagramme.catchments import prepare_catchment, publish_catchment, download_nlwkn


def feature(code, polygon):
    return {'type':'Feature', 'properties':{'gkz':code}, 'geometry':mapping(polygon)}


def data():
    return {'type':'FeatureCollection','source':{'name':'Test source','url':'https://example.org','license':'Test'},
            'features':[feature('482',box(10,51,12,52)),feature('4821',box(10,51,11,52)),feature('4822',box(11,51,12,52))]}


def river():
    return {'branches':[{'kind':'tributary','label':'Bach','way_id':10,'way_ids':[10],'relation_id':20,'junction_node_id':3}],
            'metadata':{'osm_objects':[{'object_type':'relation','osm_id':20,'tags':{'ref:fgkz':'4822'}}]}}


def test_nested_totals_are_not_double_counted_and_identity_is_preserved():
    result=prepare_catchment(data(),river(),'482')
    assert result['coverage']=='complete'
    assert len(result['features'])==2
    assert result['total_area_km2'] == pytest.approx(sum(f['properties']['area_km2'] for f in result['features']))
    part=next(f for f in result['features'] if f['properties']['role']=='tributary')
    assert part['properties']['osm_way_ids']==[10]
    assert part['properties']['osm_relation_ids']==[20]
    assert part['properties']['name']=='Bach'
    assert result['source']['name']=='Test source'


def test_gaps_are_explicit_and_missing_identity_is_not_guessed():
    raw=data();raw['features'].pop()
    result=prepare_catchment(raw,{},'482')
    assert result['coverage']=='partial'
    assert result['features'][0]['properties']['role']=='other'
    assert result['features'][0]['properties']['osm_way_ids']==[]


def test_overlapping_siblings_fail_before_publication():
    raw=data();raw['features'][2]=feature('4822',box(10.5,51,12,52))
    with pytest.raises(ValueError,match='Overlapping'):
        prepare_catchment(raw,river(),'482')


@pytest.mark.parametrize('invalid',[{}, {'features':[]}, {'features':[feature('bad',box(10,51,11,52))]}])
def test_missing_provenance_is_rejected(invalid):
    with pytest.raises(ValueError):prepare_catchment(invalid,{},'482')


def test_polygon_holes_reduce_area():
    raw=data();raw['features']=[feature('482',box(10,51,12,52).difference(box(10.2,51.2,10.4,51.4)))]
    result=prepare_catchment(raw,{},'482')
    full=prepare_catchment(data(),{},'482')
    assert result['total_area_km2'] < full['total_area_km2']


def test_ambiguous_code_does_not_choose_a_tributary():
    model = river()
    model['branches'].append({**model['branches'][0], 'relation_id': 21})
    model['metadata']['osm_objects'].append(
        {'object_type': 'relation', 'osm_id': 21, 'tags': {'ref:fgkz': '4822'}})
    with pytest.raises(ValueError, match='Ambiguous tributary catchment code 4822'):
        prepare_catchment(data(), model, '482')


def test_side_stream_codes_are_not_counted_as_independent_tributaries():
    model=river();model['branches'][0]['kind']='side_stream'
    result=prepare_catchment(data(),model,'482')
    assert len(result['features'])==1
    assert result['features'][0]['properties']['role']=='other'


def test_index_preserves_other_rivers_and_uses_content_versions(tmp_path):
    value=prepare_catchment(data(),river(),'482')
    first=publish_catchment(tmp_path,'Q701512',value)
    second=publish_catchment(tmp_path,'Q1',value)
    index=json.loads((tmp_path/'catchments-index.json').read_text())
    assert set(index['rivers'])=={'Q701512','Q1'}
    assert publish_catchment(tmp_path,'Q701512',value)==first
    assert second.exists()
    with pytest.raises(ValueError):publish_catchment(tmp_path,'../../bad',value)


def test_download_rejects_service_errors_and_sql_fragments():
    class Session:
        def get(self,*args,**kwargs):return self
        def raise_for_status(self):pass
        def json(self):return {'error':{'message':'failed'}}
    with pytest.raises(ValueError,match='query failed'):download_nlwkn('482',Session())
    with pytest.raises(ValueError,match='Invalid'):download_nlwkn("482' OR 1=1",Session())


def test_small_boundary_sliver_is_removed_and_reported():
    raw=data();raw['features'][2]=feature('4822',box(10.999999,51,12,52))
    result=prepare_catchment(raw,river(),'482')
    assert 0 < result['removed_overlap_km2'] < .01
    polygons=[__import__('shapely').geometry.shape(f['geometry']) for f in result['features']]
    assert polygons[0].intersection(polygons[1]).area == 0


@pytest.mark.parametrize('geometry',[
    {'type':'Point','coordinates':[10,51]},
    {'type':'Polygon','coordinates':[[[500000,5700000],[500100,5700000],[500100,5700100],[500000,5700000]]]},
    {'type':'Polygon','coordinates':[[[10,51,2],[11,51,2],[11,52,2],[10,51,2]]]},
])
def test_non_wgs84_or_nonpolygon_data_are_rejected(geometry):
    raw=data();raw['features'][1]['geometry']=geometry
    with pytest.raises(ValueError):prepare_catchment(raw,{},'482')


def test_catchment_de_repairs_area_preserving_ring_and_records_change():
    from shapely.geometry import Polygon
    from flussdiagramme import catchment_de
    from flussdiagramme.catchments import area_km2

    square = box(10, 51, 10.01, 51.01)
    # A retraced spur gives a GeometryCollection with the original area and a line.
    spiked = Polygon([(10, 51), (10.01, 51), (10.01, 51.01), (10.005, 51.01),
                      (10.005, 51.02), (10.005, 51.01), (10, 51.01), (10, 51)])
    assert not spiked.is_valid
    item = feature('4821', spiked)
    item['properties']['official_area_km2'] = round(area_km2(square), 3)
    collapsed = feature('4822', Polygon([(10, 51), (10.01, 51), (10.02, 51), (10, 51)]))
    collapsed['properties']['official_area_km2'] = 0
    dataset = {'source': catchment_de.SOURCE, 'features': [item, collapsed]}
    result = prepare_catchment(dataset, {}, '482')
    assert result['total_area_km2'] == pytest.approx(area_km2(square), abs=1e-5)
    assert result['geometry_repairs'] == {'repaired': 1, 'skipped_zero_area': 1}
    assert 'Geometrien repariert' in result['source']['changes']

    item['properties']['official_area_km2'] *= 2
    with pytest.raises(ValueError, match='changes area beyond tolerance'):
        prepare_catchment(dataset, {}, '482')



def test_catchment_de_unions_only_within_the_same_displayed_part():
    from flussdiagramme import catchment_de
    from flussdiagramme.catchments import area_km2

    polygon = box(10, 51, 10.02, 51.01)
    dataset = {'source': catchment_de.SOURCE,
               'features': [feature('4821', polygon), feature('4822', polygon)]}
    result = prepare_catchment(dataset, {}, '482')
    assert result['total_area_km2'] == pytest.approx(area_km2(polygon), abs=1e-6)
    assert result['within_part_overlap_km2'] == pytest.approx(area_km2(polygon), abs=1e-6)

    with pytest.raises(ValueError, match='overlap between displayed parts 4822 and other'):
        prepare_catchment(dataset, river(), '482')



def test_same_osm_relation_at_two_junctions_has_one_catchment():
    model = river()
    branch = model['branches'][0]
    model['branches'].append({**branch, 'way_id': 11, 'way_ids': [11], 'junction_node_id': 4})
    result = prepare_catchment(data(), model, '482')
    parts = [f['properties'] for f in result['features'] if f['properties']['role'] == 'tributary']
    assert len(parts) == 1
    assert parts[0]['osm_relation_ids'] == [20]
    assert parts[0]['osm_way_ids'] == [10, 11]
    assert parts[0]['junction_node_ids'] == [3, 4]
    assert 'junction_node_ids' not in branch




def test_catchment_de_repairs_when_geos_linework_fails(monkeypatch):
    from shapely.errors import GEOSException
    from shapely.geometry import Polygon
    from flussdiagramme import catchment_de, catchments

    polygon = Polygon([(10, 51), (10.01, 51), (10.01, 51.01), (10.005, 51.01),
                       (10.005, 51.02), (10.005, 51.01), (10, 51.01), (10, 51)])
    item = feature('4821', polygon)
    area = catchments.area_km2(polygon)
    item['properties']['official_area_km2'] = round(area, 3)

    def fail(_):
        raise GEOSException('Overlay input is mixed-dimension')

    monkeypatch.setattr(catchments, 'make_valid', fail)
    dataset = {'source': catchment_de.SOURCE, 'features': [item]}
    result = prepare_catchment(dataset, {}, '482')
    assert result['geometry_repairs']['repaired'] == 1
    assert result['total_area_km2'] == pytest.approx(area, abs=1e-5)


def test_catchment_de_uses_official_watercourse_code_for_marked_basin():
    from flussdiagramme import catchment_de

    item = feature('48229!', box(10, 51, 10.01, 51.01))
    item['properties']['official_watercourse_code'] = '4822'
    dataset = {'source': catchment_de.SOURCE, 'features': [item]}
    result = prepare_catchment(dataset, river(), '482')
    assert result['features'][0]['id'] == '4822'
    assert 'fehlerhafter Gebietskennzahl' in result['source']['changes']

    item['properties']['official_watercourse_code'] = '4823'
    with pytest.raises(ValueError, match='Invalid catchment code'):
        prepare_catchment(dataset, river(), '482')
