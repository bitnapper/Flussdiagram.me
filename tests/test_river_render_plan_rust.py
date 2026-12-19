"""Native plan decisions and byte-identical compact/wide SVG publication."""
from copy import deepcopy
import json
import random
import sys
import pytest
import native_test_api as svg
from flussdiagramme import river_render_plan_rust as native
from native_test_api import build_graph
from native_test_api import build_river_model
from flussdiagramme.model import RiverModel, RiverEvent, RiverBranch, RiverPassage, MouthReceiver, SourceBranch
from test_graph_rust import worker, reference

def options(**overrides):
    return dict(debug=False, embedded=False, legend=False,
                show_unnamed_tributaries=False, show_fish_passes=False,
                vertical_scale='uniform', **overrides)

def crowded_model(seed):
    rng = random.Random(seed)
    model = RiverModel('QTEST', 'Modell', 1, 2, 4., [2, 1])
    for i in range(20):
        node = rng.randrange(1, 8)
        km = rng.choice([0., 1., 2., 4., rng.random() * 4])
        kind = rng.choice(['tributary', 'distributary', 'waterway_contact', 'side_stream', 'transfer'])
        b = RiverBranch(i + 10, kind, rng.choice(['Bach', '', None]), node, km,
                        side=rng.choice(['left', 'right', None]),
                        waterway_type=rng.choice(['stream', 'fish_pass']),
                        transfer_role=rng.choice(['source', 'destination', None]))
        if kind == 'side_stream':
            b.rejoin_km = rng.random() * 4
            b.connections = [{'km': rng.random() * 4, 'node_id': i + 100}]
            b.side_tributaries = [RiverBranch(i + 100, 'tributary', rng.choice(['Kind', None]), 100, rng.random() * 4)]
            b.side_events = [RiverEvent(i + 200, rng.random() * 4, rng.choice(['weir', 'ford', 'fish_pass']), rng.choice(['Objekt', '']))]
        model.branches.append(b)
        model.events.append(RiverEvent(node, km, rng.choice(['weir', 'source', 'mouth', 'fish_pass']), 'Name',
                                       object_type=rng.choice(['node', 'way']), osm_id=i + 300))
    for i in range(8):
        low = rng.choice([0., 1., 2.])
        high = rng.choice([2., 3., 4.])
        model.passages.append(RiverPassage('way', i + 400, 'lake', 'See', 1, 2, low, high))
    return model
