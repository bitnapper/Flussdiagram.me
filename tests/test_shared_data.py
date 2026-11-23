"""One data source across languages without merging reference algorithms."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import pytest
from riverfahrplan.model_rules import WAY_EVENT_RULES, STRUCTURE_EVENT_RULES
from riverfahrplan.shared_data import PAINT, WATER_RULES, RADIAL_CSS
from riverfahrplan.structure_relations import is_waterway_relation
from riverfahrplan.osm import OsmRelation
from riverfahrplan.waterway_selection import is_flowing_waterway, CATALOGUE_WATERWAYS
from test_diversion_source_743 import branches

def test_shared_resources_do_not_import_reference_graph_or_renderer():
    script = "\nimport importlib.abc, sys\nclass Block(importlib.abc.MetaPathFinder):\n    def find_spec(self, fullname, *args):\n        if fullname in {'networkx','riverfahrplan.graph','riverfahrplan.svg_renderer'}:\n            raise AssertionError(fullname)\nsys.meta_path.insert(0,Block())\nfrom riverfahrplan.shared_data import PAINT,WATER_RULES,RADIAL_CSS\nfrom riverfahrplan.model_rules import WAY_EVENT_RULES\nassert PAINT['events']['weir']=='Wehr' and WATER_RULES['area_events']['fish_pass']=='fish_pass'\nassert 'svg.waterbody-diagram' in RADIAL_CSS and WAY_EVENT_RULES\n"
    subprocess.run([sys.executable, '-c', script], check=True)

def test_generated_native_profile_uses_shared_structure_rules():
    profile = json.loads(Path(__file__).parents[1].joinpath('rust/catalogue-geometry/native-defaults.json').read_text())
    way_rules, relation_rules = ([], [])

    def visit(value):
        if isinstance(value, dict):
            if 'way_rules' in value:
                way_rules.append(value['way_rules'])
            if 'relation_rules' in value:
                relation_rules.append(value['relation_rules'])
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(profile['model_configuration'])
    assert way_rules and relation_rules
    assert all((rules == WATER_RULES['way_events'] for rules in way_rules))
    assert all((rules == WATER_RULES['structure_events'] for rules in relation_rules))
