"""Named Way candidates inherit identity only from an owning waterway relation."""
from pathlib import Path
import os
from types import SimpleNamespace as NS

import pytest

from riverfahrplan import qa
from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation


@pytest.fixture(params=['python', 'rust', 'compare'])
def backend(request):
    worker = os.environ.get('RIVERFAHRPLAN_TEST_RUST_COMMAND')
    if request.param != 'python' and (not worker or not Path(worker).is_file()):
        pytest.skip('set RIVERFAHRPLAN_TEST_RUST_COMMAND to the compiled worker')
    return request.param, worker


def candidate(tags=None, role='main_stream', member_type='way'):
    dataset = OsmDataset()
    dataset.nodes = {n: OsmNode(n, 10, 50 + n / 1000) for n in [1, 2, 3]}
    dataset.ways = {10: OsmWay(10, [1, 2], {'waterway': 'river', 'wikidata': 'Q1'}),
                    1233490694: OsmWay(1233490694, [2, 3], {'waterway': 'stream', 'name': 'Röthenbach'})}
    dataset.relations[20] = OsmRelation(20, tags if tags is not None else {
        'type': 'waterway', 'waterway': 'stream', 'wikidata': 'Q2'},
        [{'type': member_type, 'ref': 1233490694, 'role': role}])
    branch = NS(label='Röthenbach', name='Röthenbach', relation_id=None, way_id=1233490694,
                way_ids=[], waterway_type='stream')
    model = NS(wikidata_id='Q1', main_path=[1, 2], branches=[branch], source_branches=[],
               passages=[], source_waterbody=None, mouth_receiver=None, metadata={})
    result = NS(main_way_ids={10}, main_edge_keys={(1, 2)})
    return dataset, result, model


def warnings(args, backend):
    mode, worker = backend
    return [f for f in qa.collect_osm_qa_findings(*args, backend=mode, rust_command=worker)
            if f.code == 'named_waterway_without_wikidata']


@pytest.mark.parametrize('role', [None, '', 'main_stream', 'side_stream', 'anabranch'])
@pytest.mark.parametrize('kind', ['branch', 'source', 'passage'])
def test_members_of_identified_waterways_are_not_candidates(backend, role, kind):
    dataset, result, model = candidate(role=role)
    if kind == 'source':
        model.source_branches, model.branches = model.branches, []
    if kind == 'passage':
        model.branches = []
        model.passages = [NS(label='Röthenbach', object_type='way', osm_id=1233490694)]
    assert not warnings((dataset, result, model), backend)
    assert 'wikidata' not in dataset.ways[1233490694].tags


@pytest.mark.parametrize('tags,role,member_type', [
    ({'type': 'waterway', 'waterway': 'stream'}, 'main_stream', 'way'),
    ({'type': 'waterway', 'wikidata': ''}, 'main_stream', 'way'),
    ({'type': 'route', 'route': 'hiking', 'wikidata': 'Q2'}, '', 'way'),
    ({'type': 'waterway', 'waterway': 'dam', 'wikidata': 'Q2'}, 'main_stream', 'way'),
    ({'type': 'waterway', 'wikidata': 'Q2'}, 'tributary', 'way'),
    ({'type': 'waterway', 'wikidata': 'Q2'}, 'distributary', 'way'),
    ({'type': 'waterway', 'wikidata': 'Q2'}, 'unknown', 'way'),
    ({'type': 'waterway', 'wikidata': 'Q2'}, 'main_stream', 'relation'),
    ({'type': 'waterway', 'wikidata': 'Q2'}, 'main_stream', 'node'),
])
def test_unrelated_relation_does_not_hide_missing_identity(backend, tags, role, member_type):
    findings = warnings(candidate(tags, role, member_type), backend)
    assert len(findings) == 1
    assert findings[0].object_type == 'way' and findings[0].osm_id == 1233490694


def test_only_actual_members_are_covered(backend):
    dataset, result, model = candidate()
    dataset.relations[20].members[0]['ref'] = 999
    assert len(warnings((dataset, result, model), backend)) == 1
