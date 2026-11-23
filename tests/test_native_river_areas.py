"""Checkpoint enriched files using the independent Python area geometry reference."""
from copy import deepcopy
import json
import os
import signal
import subprocess
import time
import pytest
from riverfahrplan.osm import OsmDataset
from riverfahrplan.pbf import load_pbf_dataset, REGIONAL_FILTER_EXPRESSIONS, BOUNDARY_FILTER_EXPRESSIONS
from test_native_river_build import worker, osmium, pbf_fixtures, reference, execute, checked
from test_native_river_build import data as two_rivers
from test_native_river_cache import artifacts, STATE

def dataset(case='relation'):
    result = reference.load_case('simple_river.json')
    elements = []
    points = [(9.98, 49.99), (10.02, 49.99), (10.02, 50.03), (9.98, 50.03)]
    if case == 'boundary':
        points = [(9.98, 49.99), (10, 49.99), (10, 50.03), (9.98, 50.03)]
    if case == 'touch':
        points = [(10, 50.02), (10.02, 50.02), (10.02, 50.03), (10, 50.03)]
    for n, (lon, lat) in enumerate(points, 1000):
        elements.append(dict(type='node', id=n, lon=lon, lat=lat))
    tags = dict(boundary='protected_area', name='Schutz 🦖', wikidata='Q20')
    if case in ('admin', 'level2', 'level4'):
        tags = dict(boundary='administrative', admin_level={'admin': '8', 'level2': '2', 'level4': '4'}[case], name='Gebiet')
    elements.append(dict(type='way', id=5000, nodes=[1000, 1001, 1002, 1003, 1000], tags=tags.copy() if case == 'way' else {}))
    if case != 'way':
        members = [dict(type='way', ref=5000, role='outer')]
        if case == 'hole':
            for n, (lon, lat) in enumerate([(9.99, 49.995), (10.01, 49.995), (10.01, 50.025), (9.99, 50.025)], 1010):
                elements.append(dict(type='node', id=n, lon=lon, lat=lat))
            elements.append(dict(type='way', id=5001, nodes=[1010, 1011, 1012, 1013, 1010]))
            members.append(dict(type='way', ref=5001, role='inner'))
        if case == 'nested':
            members.append(dict(type='relation', ref=9999, role='outer'))
        if case == 'missing_outer':
            members[0]['ref'] = 9999
        if case == 'open':
            elements[-1]['nodes'] = [1000, 1001, 1002]
        elements.append(dict(type='relation', id=6000, tags={'type': 'multipolygon', **tags}, members=members))
    result.merge_json(dict(elements=elements))
    return result
