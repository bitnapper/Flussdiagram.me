"""Native fingerprints preserve schema 1; warm cache never exports river records."""
from contextlib import closing
from copy import deepcopy
from types import SimpleNamespace
import json
import random
import pytest
from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from flussdiagramme.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import data, boundary, artifacts

@pytest.mark.parametrize('change', ['signature','river_id','key','schema_version','selection'])
def test_bad_acknowledgement_is_rejected(change, monkeypatch):
    session = SimpleNamespace()
    value = dict(schema_version=117,key='source',river_id='Q1',signature='a'*64,
                 selection=dict(schema_version=1,node_ids=[],way_ids=[],relation_ids=[]))
    value[change] = None
    session.operation = lambda *a,**kw:deepcopy(value)
    with pytest.raises(ValueError):
        RustWorkerSession.dataset_regional_fingerprint(session,'source','Q1',{}, {},include_selection=True)
