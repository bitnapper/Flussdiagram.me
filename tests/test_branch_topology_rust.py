"""Native branch kinds, side geometry and directed connection roles."""
from copy import deepcopy
import json
import math
import random
import subprocess
import sys
import pytest
import native_test_api as hydrology
from riverfahrplan.osm import OsmDataset, OsmNode
from test_passage_nodes_rust import fixtures
from test_terminal_connections import dataset as full_dataset
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def geometry(case):
    d = OsmDataset()
    for n, (x, y) in {1: (0.0, 0.0), 2: (0.0, 1.0), 3: (0.0, 2.0), 4: (1.0, 1.0), 5: (-1.0, 1.0)}.items():
        d.nodes[n] = OsmNode(n, x, y)
    path = [1, 2, 3]
    junction = 2
    route = [4, 2, 5]
    main = set(path)
    if case == 'first':
        junction = 1
        route = [1, 4]
    if case == 'last':
        junction = 3
        route = [3, 4]
    if case == 'no_contact':
        route = [4, 5]
    if case == 'main_neighbors':
        route = [1, 2, 3]
    if case == 'missing_outer':
        del d.nodes[4]
    if case == 'previous_priority':
        route = [5, 2, 4]
    if case == 'next_after_main':
        route = [1, 2, 4]
    if case == 'repeat_route':
        route = [1, 2, 3, 2, 4]
    if case == 'repeat_path':
        path = [1, 2, 3, 2, 1]
    if case == 'singleton':
        path = [2]
        main = {2}
    if case == 'collinear':
        d.nodes[4].lon = 0.0
    if case == 'huge_finite':
        d.nodes[1].lon = -1e+308
        d.nodes[3].lon = 1e+308
        d.nodes[4].lon = 1e+308
        d.nodes[4].lat = 1e+308
    return (d, path, junction, route, main)
