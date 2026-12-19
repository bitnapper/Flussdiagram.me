import xml.etree.ElementTree as ET
import pytest
from flussdiagramme.model import RiverModel, RiverEvent, RiverBranch
from native_test_api import _build_render_plan, SVG_LAYOUT_PRESETS, render_svg

def make_model():
    return RiverModel(
        wikidata_id="Q1", name="Labelprüfung", mouth_node_id=1,
        source_node_id=2, main_length_km=32, main_path=[1, 2],
        events=[
            RiverEvent(node_id=1, kind="mouth", km=0, label=None),
            RiverEvent(node_id=2, kind="source", km=32, label=None),
            RiverEvent(node_id=3, kind="bridge", km=31.8,
                       label="Professor-Dr.-Franke-Brücke"),
            RiverEvent(node_id=4, kind="bridge", km=2.2, label=None),
        ],
        branches=[RiverBranch(
            way_id=10, kind="side_stream", label=None,
            junction_node_id=5, junction_km=31.9, side="left",
            rejoin_node_id=6, rejoin_km=.1,
            connections=[{"node_id": 5, "km": 31.9, "role": "outlet"},
                         {"node_id": 6, "km": .1, "role": "inlet"}],
            path_node_ids=[5, 20, 6],
        )],
    )
