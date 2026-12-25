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
