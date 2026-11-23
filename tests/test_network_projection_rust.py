"""Association, projection arithmetic, tie keys and full-model parity."""
import copy
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys
import networkx as nx
import pytest
from riverfahrplan import feature_specs
from native_test_api import build_graph
from native_test_api import build_river_model
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation

def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result
fixtures = module('projection_graph_fixtures', 'test_graph_rust.py')
reference = fixtures.reference
worker = fixtures.worker
osmium = fixtures.osmium

