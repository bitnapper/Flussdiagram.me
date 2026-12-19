"""Native public-object selection preserves Python roles and opaque tags."""
from types import SimpleNamespace as NS
import json
import subprocess
import pytest
from native_test_api import build_graph
from native_test_api import build_river_model
from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures
worker = fixtures.worker
reference = fixtures.reference

def example(identity="Q1"):
    dataset = OsmDataset()
    for ident in range(1, 8):
        dataset.nodes[ident] = OsmNode(ident, 10., 50., {"z": "Straße 🦦", "a": {"opaque": [1, None]}})
    for ident in range(10, 15):
        dataset.ways[ident] = OsmWay(ident, [], {"name": "", "number": 3})
    dataset.relations[20] = OsmRelation(20, {"wikidata": "Q1"}, [])
    dataset.relations[21] = OsmRelation(21, {}, [])
    def event(kind, ident, node=None, boundary=None):
        return NS(object_type=kind, osm_id=ident, node_id=node,
                  boundary_object_type="relation", boundary_osm_id=boundary)
    side = event("way", 12, 7, 21)
    branch = NS(way_id=11, way_ids=[11, 12, 999], relation_id=21,
                junction_node_id=3, side_events=[side, side], side_tributaries=[NS(way_id=14)])
    model = NS(wikidata_id=identity, mouth_node_id=1, source_node_id=2,
               events=[event("way", 10, 3, 20), event(None, None, 4), event("unknown", 5)],
               branches=[branch], passages=[event("node", 5)],
               mouth_receiver=event("way", 12), source_waterbody=event("relation", 21),
               source_donor=event("node", 6),
               source_branches=[NS(way_id=13, way_ids=[12, 13], relation_id=21)])
    return dataset, model
