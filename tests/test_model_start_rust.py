"""Native composed model prefix; Python only passes paths and rule config."""
from dataclasses import asdict
import json
import random
import pytest
from native_test_api import build_graph
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS
from riverfahrplan.worker_session import RustWorkerSession
from riverfahrplan.osm import OsmWay
from test_graph_rust import worker, osmium, pbf_fixtures
from test_terminal_connections import dataset as terminal_dataset
from test_terminal_water_veto_rust import data as veto_dataset

def receiver(value):
    if value is None:
        return None
    return {k: v for k, v in asdict(value).items() if k in {'object_type', 'osm_id', 'name', 'kind', 'bank', 'wikidata_id'}}

def test_retained_component_pointer_escapes_errors_and_root(worker):
    with RustWorkerSession(worker) as session:
        value = {'a/b': {'~key': [None, {'東京': '🦕'}]}}
        session.put('value', value)
        assert session.get('value', pointer='/a~1b/~0key/1/東京') == '🦕'
        assert session.get('value', pointer='/a~1b/~0key/0') is None
        assert session.get('value') == value
        for pointer in ['missing', '/a~1b/~0key/999', '/a~1b/~0key/-1']:
            with pytest.raises(ValueError, match='pointer'):
                session.get('value', pointer=pointer)
        assert session.get('value') == value
