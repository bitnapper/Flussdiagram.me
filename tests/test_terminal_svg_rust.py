"""Native source and mouth geometric SVG fragments."""
from copy import deepcopy
import pytest
from flussdiagramme import river_render_plan_rust as native
import native_test_api as svg
from flussdiagramme.model import RiverModel, RiverBranch, MouthReceiver, SourceBranch, RiverPassage
from test_graph_rust import worker, reference
from test_metro_render_plan_rust import fixture_model
from test_river_render_plan_rust import options
VARIANTS = ['none', 'receiver_left', 'receiver_right', 'receiver_unknown', 'continuation',
            'lake', 'suppressed', 'co_inflow', 'waterbody', 'donor_left', 'donor_right',
            'donor_unknown', 'source_continuation', 'formation_two', 'formation_many']

def model_for(variant):
    model = RiverModel('Q1', 'Test', 1, 2, 10., [])
    if variant.startswith('receiver_') or variant in ['continuation', 'lake', 'suppressed', 'co_inflow']:
        model.mouth_receiver = MouthReceiver('way', 900, 'Vorfluter MW 🦕 & <See>', 'river',
                                            bank={'receiver_left':'left', 'receiver_right':'right'}.get(variant))
    if variant == 'continuation': model.mouth_receiver.connection_kind = 'continuation'
    if variant in ['lake', 'suppressed']: model.mouth_receiver.kind = 'lake'
    if variant == 'suppressed':
        model.passages = [RiverPassage('way', 900, 'lake', 'See', 2, 3, 0., 1.)]
    if variant == 'co_inflow':
        model.branches = [RiverBranch(900, 'transfer', 'Abfluss', 2, 0., path_node_ids=[2, 20], transfer_role='source'),
                          RiverBranch(901, 'transfer', 'Zufluss', 2, 0., path_node_ids=[30, 2], transfer_role='destination')]
    if variant == 'waterbody': model.source_waterbody = MouthReceiver('way', 902, 'Quellsee & <Wasser>', 'lake')
    if variant.startswith('donor_') or variant == 'source_continuation':
        model.source_donor = MouthReceiver('way', 903, 'Quellfluss MW 🐈 & <Fluss>', 'river',
                                          flow_direction={'donor_left':'left','donor_right':'right'}.get(variant))
    if variant == 'source_continuation': model.source_donor.connection_kind = 'continuation'
    if variant.startswith('formation_'):
        count = 2 if variant == 'formation_two' else 4
        model.source_branches = [SourceBranch('Sehr langer MW 🦕 Quellname & <Quelle> ' + str(i), 2**80+i) for i in range(count)]
    return model
