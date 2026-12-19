"""Exact structural QA messages, evidence and ordering from raw OSM records."""
import pytest
import native_test_api as qa
from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from test_passage_nodes_rust import fixtures
worker = fixtures.worker
reference = fixtures.reference

def data(case):
    d = OsmDataset()
    for ident in [1, 2, 3]: d.nodes[ident] = OsmNode(ident, 10, 50)
    d.ways[10] = OsmWay(10, [1, 2, 3], {"waterway": "river"})
    d.ways[11] = OsmWay(11, [3, 2], {"waterway": "stream"})
    d.relations[20] = OsmRelation(20, {"type": "waterway", "waterway": "river", "wikidata": "Q1"},
                                 [{"type": "way", "ref": 10, "role": "main_stream"}])
    rel = d.relations[20]
    if case == "multiple":
        d.relations[19] = OsmRelation(19, dict(rel.tags), list(rel.members))
        d.relations[21] = OsmRelation(21, {**rel.tags, "wikidata": "Q0"}, [])
    if case == "side_only": rel.members = [{"type": "way", "ref": 11, "role": "side_stream"}]
    if case == "nested": rel.members = [{"type": "relation", "ref": 99, "role": "main_stream"}]
    if case == "empty": rel.members = []
    if case == "null_ref": rel.members = [{"type": "way", "ref": None, "role": "alien"}]
    if case == "unknown": rel.members += [{"type": "node", "ref": 1, "role": "Z"}, {"type": "way", "ref": 11, "role": "A"}]
    if case == "duplicate": rel.members += [dict(rel.members[0]), {"type": "node", "ref": 1}, {"type": "node", "ref": 1}]
    if case == "missing": rel.members += [{"type": kind, "ref": 99} for kind in ["way", "relation", "node", "unknown"]]
    if case == "missing_node": d.ways[10].node_ids = [1, 99, 98, 99]
    if case == "unsupported": d.ways[10].tags = {"waterway": "dam"}
    if case == "inherited": d.ways[10].tags = {}
    if case == "untyped_empty": d.ways[10].tags = {"waterway": ""}
    if case == "untyped_blocked": d.ways[10].tags = {"natural": ""}
    if case == "untyped_no_parent": d.ways[10].tags = {}; rel.tags["waterway"] = "other"
    if case == "pressurised": d.ways[10].tags["waterway"] = "pressurised"
    if case == "structure": rel.tags["barrier"] = "dam"
    if case == "deprecated_tributary":
        for ident, tags in [
            (23, {"type": "waterway", "waterway": "stream"}),
            (21, {"type": "waterway", "waterway": "stream"}),
            (22, {"type": "waterway", "waterway": "dam"}),
        ]:
            d.relations[ident] = OsmRelation(ident, tags, [])
            rel.members.append({"type": "relation", "ref": ident, "role": "tributary"})
        rel.members.extend([
            {"type": "relation", "ref": 23, "role": "tributary"},
            {"type": "way", "ref": 11, "role": "tributary"},
            {"type": "relation", "ref": 99, "role": "tributary"},
        ])
    if case.startswith("fgkz_"):
        rel.members.append({"type": "way", "ref": 11, "role": "main_stream"})
        d.ways[10].tags["ref:fgkz"] = "0012"
        if case in {"fgkz_common", "fgkz_incomplete", "fgkz_nested"}:
            d.ways[11].tags["ref:fgkz"] = "0012"
        if case in {"fgkz_duplicate", "fgkz_distinct"}:
            rel.tags["ref:fgkz"] = "0012"
            d.ways[11].tags["ref:fgkz"] = "00120"
        if case == "fgkz_distinct":
            d.ways[10].tags["ref:fgkz"] = "0012;0013"
        if case == "fgkz_distinct_without_relation":
            d.ways[11].tags["ref:fgkz"] = "00120"
        if case == "fgkz_list":
            rel.tags["ref:fgkz"] = " 0013; 0012 "
            d.ways[10].tags["ref:fgkz"] = "0012;0013"
        if case == "fgkz_incomplete":
            del d.ways[11]
        if case == "fgkz_nested":
            rel.members.append({"type": "relation", "ref": 99, "role": "main_stream"})
    if case == "main_way_metadata":
        d.ways[10].tags.update({
            "image": "https://example.org/river.jpg", "wikimedia_commons": "Category:River",
            "wikipedia": "de:Fluss", "tunnel": "yes", "layer": "-1",
            "name": "Fluss", "wikidata": "Q1", "operator": "Verband",
        })
        rel.tags["wikipedia"] = "de:Fluss"
        rel.members.append({"type": "way", "ref": 11, "role": "side_stream"})
        d.ways[11].tags["image"] = "https://example.org/side.jpg"
    if case == "main_way_metadata_distinct":
        rel.tags["image"] = "https://example.org/river.jpg"
        d.ways[10].tags.update({"image": "https://example.org/section.jpg", "wikipedia": " "})
    if case.startswith("continuation_"):
        rel.tags["name"] = "Testbach"
        d.nodes[4] = OsmNode(4, 10, 51)
        d.ways[11] = OsmWay(11, [3, 4], {"waterway": "stream", "name": " Testbach "})
        if case == "continuation_upstream":
            d.ways[11].node_ids = [4, 1]
        if case == "continuation_against_flow":
            d.ways[11].node_ids.reverse()
        if case == "continuation_inner_contact":
            d.ways[11].node_ids = [2, 4]
        if case == "continuation_other_relation":
            d.relations[21] = OsmRelation(21, {"type": "waterway", "wikidata": "Q2"}, [
                {"type": "way", "ref": "11", "role": "main_stream"},
            ])
        if case == "continuation_other_identity":
            d.ways[11].tags["wikidata"] = "Q2"
        if case == "continuation_ambiguous":
            d.ways[12] = OsmWay(12, [3, 4], dict(d.ways[11].tags))
        if case == "continuation_incomplete":
            rel.members.append({"type": "way", "ref": 99, "role": "main_stream"})
        if case == "continuation_existing_member":
            rel.members.append({"type": "way", "ref": 11, "role": "side_stream"})
    if case == "fallback": rel.tags.pop("wikidata")
    if case == "empty_identity": rel.tags["wikidata"] = ""
    if case == "unicode": rel.tags["wikidata"] = "Fluss 🦦"
    if case == "null_role": rel.members[0]["role"] = None
    if case == "numeric_ref": rel.members[0]["ref"] = "١_٠"
    if case == "unknown_type": rel.members = [{"ref": 10}, {"ref": 10}]
    return d
FGKZ_CASES = ["fgkz_common", "fgkz_duplicate", "fgkz_distinct", "fgkz_distinct_without_relation",
              "fgkz_list", "fgkz_incomplete", "fgkz_nested", "fgkz_partial"]
CONTINUATION_CASES = [
    "continuation_downstream", "continuation_upstream", "continuation_against_flow",
    "continuation_inner_contact", "continuation_other_relation", "continuation_other_identity",
    "continuation_ambiguous", "continuation_incomplete", "continuation_existing_member",
]
METADATA_CASES = ["main_way_metadata", "main_way_metadata_distinct"]
CASES = ["base", "multiple", "side_only", "nested", "empty", "null_ref", "unknown",
         "duplicate", "missing", "missing_node", "unsupported", "inherited", "untyped_empty",
         "untyped_blocked", "untyped_no_parent", "pressurised", "structure", "fallback",
         "empty_identity", "unicode", "null_role", "numeric_ref", "unknown_type", "deprecated_tributary", *FGKZ_CASES, *METADATA_CASES, *CONTINUATION_CASES]
