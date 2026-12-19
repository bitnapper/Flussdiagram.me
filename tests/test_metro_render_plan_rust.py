"""Native metro rotated geometry, collisions and byte parity."""
from copy import deepcopy
import pytest
from flussdiagramme import river_render_plan_rust as native
import native_test_api as svg
from flussdiagramme.model import RiverBranch, RiverEvent, MouthReceiver, SourceBranch
from test_graph_rust import worker, reference
from test_river_render_plan_rust import options, crowded_model
from test_label_footprint_regression import make_model
from test_metro_regressions_259 import simple_model
from test_metro_regressions_261 import model_with_side_features

def fixture_model(case):
    from native_test_api import build_graph
    from native_test_api import build_river_model
    name, filename, identity, old = case
    data = reference.load_case(filename, old)
    if name == 'equal_paths':
        del data.ways[13]
    return build_river_model(data, build_graph(data, identity), identity)
