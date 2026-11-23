"""Native model finalization preserves identity, ties and empty-value semantics."""
from dataclasses import asdict
import itertools
import json
import subprocess
import pytest
from riverfahrplan.model import RiverBranch, RiverEvent, MouthReceiver, RiverSource
from test_passage_nodes_rust import fixtures
worker, osmium, reference = (fixtures.worker, fixtures.osmium, fixtures.reference)

def records():
    branches = [RiverBranch(i, 'tributary', str(i), i, km) for i, km in enumerate([2.0, 0.0, 2.0, -0.0, 1.0, 2.0], 1)]
    events = [RiverEvent(i, km, 'weir', str(i), object_type=kind, osm_id=oid) for i, (km, kind, oid) in enumerate([(2.0, 'way', 2), (0.0, 'node', None), (2.0, 'way', 2), (-0.0, 'node', 0), (2.0, 'ä', 1), (2.0, 'z', 1), (2.0, 'way', -1)])]
    return (events, branches)

@pytest.mark.parametrize('mutation', ['schema', 'mode', 'extra', 'nan', 'branch_extra'])
def test_bad_requests(mutation, worker):
    request = {'schema_version': 35, 'mode': 'finalize', 'donor': None, 'mouth': None, 'has_waterbody': False, 'has_formation': False, 'events': [], 'branches': [], 'identities': {}}
    if mutation == 'schema':
        request['schema_version'] = 34
    if mutation == 'mode':
        request['mode'] = 'other'
    if mutation == 'extra':
        request['extra'] = 1
    if mutation == 'nan':
        request['events'] = [{'km': float('nan'), 'object_type': 'node', 'osm_id': 1}]
    if mutation == 'branch_extra':
        request['branches'] = [{'way_id': 1, 'way_ids': [], 'relation_id': None, 'river_id': None, 'wikidata_id': None, 'junction_km': 0.0, 'extra': 1}]
    result = subprocess.run([str(worker), '--model-finalize'], input=json.dumps(request), text=True, capture_output=True)
    assert result.returncode != 0 and (not result.stdout)
