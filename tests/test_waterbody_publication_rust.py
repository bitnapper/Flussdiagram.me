"""One publication job preserves reference bytes and validates before adoption."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from riverfahrplan import connected_waterbodies as water
from riverfahrplan import waterbody_publication_rust as native
from riverfahrplan.worker_session import RustWorkerSession
from test_connected_waterbodies_rust import CASES, data
from test_graph_rust import worker

def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}

def river_files(root, manifest, variant='valid'):
    directory = root / 'custom'
    directory.mkdir(parents=True, exist_ok=True)
    model = {'metadata': {'qa_findings': []}, 'source_waterbody': None, 'mouth_receiver': None}
    if variant == 'qa':
        model['metadata']['qa_findings'] = [{'code': 'reversed_main_way', 'severity': 'error'}]
    if variant in {'source', 'mouth'}:
        model['source_waterbody' if variant == 'source' else 'mouth_receiver'] = {'object_type': 'way', 'osm_id': 20}
    geometry = {'type': 'LineString', 'coordinates': [[10.0, 51.0], [10.01, 51.0], [10.02, 51.0]]}
    if variant == 'multiline':
        geometry = {'type': 'MultiLineString', 'coordinates': [geometry['coordinates']]}
    geo = {'features': [{'properties': {'feature_type': 'main_stem', 'coordinate_order': 'source_to_mouth'}, 'geometry': geometry}]}
    (directory / 'river.json').write_text(json.dumps(model))
    (directory / 'river.geojson').write_text(json.dumps(geo))
    manifest['rivers'] = [{'wikidata_id': 'Q1', 'artifacts': {'river_json': 'custom/river.json', 'geojson': 'custom/river.geojson'}}]
    if variant == 'bad_model':
        (directory / 'river.json').write_text('{')
    if variant == 'bad_geo':
        (directory / 'river.geojson').write_text('{')
    if variant == 'missing':
        (directory / 'river.json').unlink()
