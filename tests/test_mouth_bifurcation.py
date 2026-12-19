"""Directed downstream splits use outgoing terminals, without a false crossbar."""
from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace
import xml.etree.ElementTree as ET
import pytest
import native_test_api as hydrology
from flussdiagramme.model import RiverBranch, RiverEvent, RiverModel
from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay
from native_test_api import SVG_LAYOUT_PRESETS, render_svg

def split_dataset(case="split"):
    nodes = {i: OsmNode(i, x, y) for i, (x, y) in enumerate(
        [(0, 1), (0, 0), (0, -1), (1, -1), (-1, 0), (1, 0)], 1)}
    ways = {10: OsmWay(10, [1, 2], {"waterway": "stream", "name": "Oberlauf"}),
            20: OsmWay(20, [2, 3], {"waterway": "stream", "name": "Unterlauf A", "wikidata": "Q101"})}
    if case != "single":
        paths = {"split": [2, 4], "incoming": [4, 2], "through": [4, 2, 6],
                 "repeated": [2, 4, 2, 6], "degenerate": [2], "pressure_inflow": [4, 2]}
        ways[30] = OsmWay(30, paths.get(case, [2, 4]), {
            "waterway": "pressurised" if case == "pressure_inflow" else "stream",
            "name": "Unterlauf B", "wikidata": "Q102"})
    if case == "three":
        ways[40] = OsmWay(40, [2, 5], {"waterway": "ditch", "name": "Dritter Abfluss"})
    return OsmDataset(nodes=nodes, ways=ways), SimpleNamespace(main_way_ids={10}), [2, 1]
