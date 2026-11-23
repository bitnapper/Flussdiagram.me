"""Native main-course event pictograms and their identity/markup boundary."""
from copy import deepcopy
import pytest
from riverfahrplan import river_render_plan_rust as native
import native_test_api as svg
from riverfahrplan.model import RiverEvent, RiverModel
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_river_render_plan_rust import options

def event_model(kind, identity='node'):
    event = RiverEvent(123, 4.0, kind, 'Name MW 🦕 & <Objekt>')
    if identity == 'way':
        event.object_type = 'way'
        event.osm_id = 2 ** 80
    if identity == 'relation':
        event.object_type = 'relation'
        event.osm_id = 2 ** 80 + 1
    if identity == 'none':
        event.object_type = None
        event.node_id = None
    return RiverModel('Q1', 'Test', 1, 2, 10.0, [], events=[event])
