import random

import pytest

from riverfahrplan.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
import riverfahrplan.regional as regional


def network(seed):
    rng = random.Random(seed)
    d = OsmDataset()
    for i in range(100):
        d.nodes[i] = OsmNode(i, 10+i*.00001, 51)
    d.ways[1] = OsmWay(1, [0,1], {'waterway':'stream','wikidata':'Q1'})
    for i in range(2,100):
        d.ways[i] = OsmWay(i, rng.sample(range(100), 3), {'waterway':'stream'})
    return d


@pytest.mark.parametrize('seed', [0,17,92])
def test_neighborhood_keeps_previous_three_hop_selection(seed):
    d = network(seed)
    index = regional.RegionalDatasetIndex(d)
    expected = {1}
    frontier = {0,1}
    for _ in range(regional.NETWORK_HOPS):
        candidates = index._ways_at_nodes(frontier)
        expected.update(candidates)
        frontier = {n for w in candidates for n in d.ways[w].node_ids}
    actual = index.subset_for('Q1')
    assert set(actual.ways) == expected
    assert set(actual.nodes) == {n for w in expected for n in d.ways[w].node_ids}


def test_transfer_hints_are_computed_once_and_select_same_relations(monkeypatch):
    d = network(17)
    d.relations[10] = OsmRelation(10, tags={'type':'waterway','destination':'Q2'},
                                 members=[{'type':'way','ref':2,'role':'main_stream'}])
    d.relations[11] = OsmRelation(11, tags={'type':'waterway'},
                                 members=[{'type':'way','ref':3,'role':'side_stream'}])
    calls = []
    original = regional.transfer_hint_relation_ids
    def tracked(dataset, relation_ids):
        calls.append(set(relation_ids))
        return original(dataset, relation_ids)
    monkeypatch.setattr(regional, 'transfer_hint_relation_ids', tracked)
    index = regional.RegionalDatasetIndex(d)
    assert index.transfer_relation_ids == {10,11}
    first = index.subset_for('Q1')
    second = index.subset_for('Q1')
    assert first == second
    assert len(calls) == 1
    timings = {}
    index.subset_for('Q1', timings)
    assert set(timings) == {'main_members_seconds','neighborhood_seconds',
        'spatial_candidates_seconds','connected_relations_seconds',
        'boundary_structures_seconds','materialization_seconds','spatial_query_stages_seconds'}
