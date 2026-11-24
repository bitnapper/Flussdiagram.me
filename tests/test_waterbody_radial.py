import json
from pathlib import Path
from xml.etree import ElementTree
import pytest

def inputs(coords, order='source_to_mouth', source=None, mouth=None):
    body = {'river_id':'Q1','name':'See','area_m2':100,
            'metadata':{'osm_objects':[{'object_type':'way','osm_id':10}]}}
    polygon = {'type':'Polygon','coordinates':[[[0,0],[2,0],[2,2],[0,2],[0,0]]]}
    river = ({'river_id':'Q2','name':'Bach'}, {'source_waterbody':source,'mouth_receiver':mouth},
             {'features':[{'properties':{'feature_type':'main_stem','coordinate_order':order},
                           'geometry':{'type':'LineString','coordinates':coords}}]})
    return body, polygon, [river]

def concave_shore_inputs():
    body, polygon, _ = inputs([])
    polygon['coordinates'] = [[[0, 0], [6, 0], [6, 6], [4, 6], [4, 2],
                               [2, 2], [2, 6], [0, 6], [0, 0]]]
    identity = {'object_type': 'way', 'osm_id': 10}
    rivers = []
    for qid, coords, terminal in [
        ('Q2', [[3, 5], [2, 5]], 'mouth'),
        ('Q3', [[-1, 4], [0, 4]], 'mouth'),
        ('Q4', [[3, 4], [4, 4]], 'mouth'),
        ('Q5', [[6, 4], [7, 4]], 'source'),
    ]:
        _, _, [river] = inputs(coords, **{terminal: identity})
        river[0].update(river_id=qid, name=qid)
        rivers.append(river)
    return body, polygon, rivers
