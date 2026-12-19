"""A smaller adapter request must preserve full-source standing-water results."""
from copy import deepcopy
import json
import pytest
from flussdiagramme import connected_waterbodies as water
from flussdiagramme import connected_waterbodies_rust as native
from flussdiagramme.osm import OsmNode, OsmWay, OsmRelation
from test_connected_waterbodies_rust import CASES, data, worker

def add_unrelated_objects(dataset):
    for ident in range(10000, 11000):
        dataset.nodes[ident] = OsmNode(ident, 12., 52.)
    for ident, tags in [(900, {'highway': 'path'}),
                        (901, {'natural': 'water', 'water': 'river'}),
                        (902, {'natural': 'water', 'waterway': 'riverbank'})]:
        dataset.ways[ident] = OsmWay(ident, [10000, 10001, 10002, 10003, 10000], tags)
    dataset.ways[903] = OsmWay(903, [10004, 10005], {'natural': 'water', 'water': 'pond'})
    dataset.relations[904] = OsmRelation(904, {'type': 'multipolygon', 'natural': 'water',
                                             'water': 'river'},
                                       [{'type': 'way', 'ref': 901, 'role': 'outer'}])
    dataset.relations[905] = OsmRelation(905, {'waterway': 'stream'},
                                       [{'type': 'way', 'ref': 900, 'role': ''}])

def test_no_selected_geometry_needs_no_dataset_scan():
    class UnreadableDataset:
        def __getattr__(self, name):
            raise AssertionError(f'unneeded source access: {name}')

    scoped = native._preparation_dataset(UnreadableDataset(), [])
    assert scoped.to_overpass_json() == {'elements': []}
