"""Retained structural QA preserves rules without a full OSM transport packet."""
import pytest
import native_test_api as qa
from flussdiagramme.resources import default_web_dir
from flussdiagramme.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import artifacts
from test_structural_qa_rust import CASES, data

@pytest.mark.parametrize('change', [{'selected_ids':[7]}, {'extra':True}])
def test_invalid_operation_schema_is_rejected(worker, change):
    with RustWorkerSession(worker) as session:
        session.import_dataset('source', data('base'))
        with pytest.raises(ValueError):
            session.operation({'op':'dataset_structural_qa', 'key':'source', 'selected_ids':None, **change})


@pytest.mark.parametrize('case', [
    'multiple', 'missing', 'missing_node', 'fgkz_common', 'main_way_metadata',
    'continuation_downstream', 'continuation_ambiguous', 'continuation_other_relation',
])
def test_retained_way_lookup_matches_standalone_findings(worker, case):
    from flussdiagramme.structural_qa_rust import collect

    dataset = data(case)
    with RustWorkerSession(worker) as session:
        session.import_dataset('source', dataset)
        for selected in (None, {'Q1'}, set()):
            expected = collect(dataset, selected, rust_command=worker)
            assert session.dataset_structural_qa('source', selected) == expected


def test_tributary_relations_warn_once_without_main_member_errors(worker):
    from flussdiagramme.structural_qa_rust import collect

    dataset = data('deprecated_tributary')
    warnings = collect(dataset, {'Q1'}, rust_command=worker)
    assert [f.code for f in warnings] == ['deprecated_waterway_tributary_relation']
    assert warnings[0].details == {'relation_ids': [21, 22, 23, 99]}
    assert warnings[0].severity == 'warning'
    dataset.relations[20].members.append({'type': 'relation', 'ref': 99, 'role': 'main_stream'})
    assert 'missing_main_relation_members' in {
        f.code for f in collect(dataset, {'Q1'}, rust_command=worker)
    }


def test_missing_water_type_for_ways_and_relations_respects_selection(worker):
    from flussdiagramme.structural_qa_rust import collect
    from flussdiagramme.osm import OsmRelation

    dataset = data('base')
    dataset.ways[11].tags = {'natural': 'water', 'water': '  '}
    dataset.relations[21] = OsmRelation(21, {'type': 'multipolygon', 'natural': 'water'}, [])
    dataset.relations[22] = OsmRelation(22, {'natural': 'water', 'water': 'lake'}, [])
    dataset.relations[23] = OsmRelation(23, {'natural': 'water', 'wikidata': 'Q3'}, [])
    with RustWorkerSession(worker) as session:
        session.import_dataset('water', dataset)
        for selection, expected in [(None, {'R21', 'W11', 'Q3'}), (set(), set()),
                                    ({'Q3', 'W11'}, {'Q3', 'W11'})]:
            findings = collect(dataset, selection, rust_command=worker)
            assert session.dataset_structural_qa('water', selection) == findings
            assert {f.wikidata_id for f in findings} == expected
            assert all(f.code == 'missing_water_type' and f.severity == 'warning' for f in findings)


def test_ambiguous_waterway_requires_standing_polygon_and_flow(worker):
    from flussdiagramme.osm import OsmRelation, OsmWay
    from flussdiagramme.structural_qa_rust import collect

    dataset = data("base")
    tags = {"natural": "water", "water": "pond", "waterway": "ditch"}
    dataset.ways[30] = OsmWay(30, [1, 2, 3], tags)
    dataset.ways[31] = OsmWay(31, [1, 2, 3, 1], dict(tags, water="river"))
    dataset.ways[32] = OsmWay(32, [1, 2, 3, 1], dict(tags, waterway="yes"))
    dataset.relations[33] = OsmRelation(33, dict(tags, type="multipolygon"), [])
    with RustWorkerSession(worker) as session:
        session.import_dataset("source", dataset)
        for selection, expected in [(None, [("relation", 33)]), ({"R33"}, [("relation", 33)]), (set(), [])]:
            rows = collect(dataset, selection, rust_command=worker)
            assert session.dataset_structural_qa("source", selection) == rows
            assert [(r.object_type, r.osm_id) for r in rows if r.code == "ambiguous_waterway_identity"] == expected
