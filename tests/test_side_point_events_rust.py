"""Native point/structure/crossing selectors on primary and alternate side routes."""
import json
import subprocess
import pytest
from native_test_api import build_graph
from native_test_api import build_river_model
from flussdiagramme.osm import OsmDataset, OsmNode
from test_passage_nodes_rust import fixtures
worker,osmium,reference=fixtures.worker,fixtures.osmium,fixtures.reference
TAGS=[{}, {'name':'Unmapped'}, {'waterway':'weir'}, {'waterway':'dam'}, {'waterway':'waterfall'}, {'waterway':'rapids'},
      {'waterway':'lock_gate'}, {'waterway':'sluice_gate'}, {'waterway':'floodgate'}, {'waterway':'fish_pass'},
      {'barrier':'weir'}, {'barrier':'dam'}, {'natural':'spring'}, {'ford':'no'}, {'ford':''},
      {'man_made':'mineshaft','mineshaft_type':'air','disused':'yes'},
      {'man_made':'mineshaft','mineshaft_type':'access'}, {'man_made':'mineshaft','mineshaft_type':'other'},
      {'waterway':'weir','barrier':'dam','natural':'spring','ford':'yes','name':'Priorität 🦦'}]

def side_data(fork=False):
    d=reference.load_case('multiway_side_stream.json',False)
    d.merge_json({'elements':[
        {'type':'node','id':11,'lon':9.990,'lat':50.003,'tags':{'waterway':'weir','name':'Seitenwehr'}},
        {'type':'node','id':20,'lon':9.985,'lat':50.001},
        {'type':'node','id':21,'lon':9.980,'lat':50.002},
        {'type':'node','id':22,'lon':9.995,'lat':50.002},
        {'type':'way','id':204,'nodes':[20,10],'tags':{'waterway':'stream','name':'Zulauf'}},
        {'type':'way','id':205,'nodes':[11,10],'tags':{'waterway':'dam','name':'Seitendamm'}},
        {'type':'way','id':206,'nodes':[21,22],'tags':{'highway':'service','bridge':'yes','name':'Seitenbrücke'}},
    ]})
    if fork:
        d.merge_json({'elements':[
            {'type':'node','id':12,'lon':9.985,'lat':50.002,'tags':{'waterway':'weir','name':'Fork weir'}},
            {'type':'node','id':23,'lon':9.980,'lat':50.002},
            {'type':'way','id':210,'nodes':[11,12],'tags':{'waterway':'canal'}},
            {'type':'way','id':211,'nodes':[12,10],'tags':{'waterway':'canal'}},
            {'type':'way','id':212,'nodes':[23,12],'tags':{'waterway':'stream','name':'Fork child'}},
            {'type':'way','id':213,'nodes':[11,12],'tags':{'waterway':'weir','name':'Fork structure'}},
            {'type':'relation','id':901,'tags':{'type':'waterway','waterway':'canal','name':'Mühlkanal'},
             'members':[{'type':'way','ref':w,'role':''} for w in (201,202,203,210,211)]},
        ]})
    return d
