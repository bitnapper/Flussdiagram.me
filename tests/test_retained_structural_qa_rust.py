"""Retained structural QA preserves rules without a full OSM transport packet."""
import pytest
import native_test_api as qa
from riverfahrplan.resources import default_web_dir
from riverfahrplan.worker_session import RustWorkerSession
from test_graph_rust import worker, osmium, pbf_fixtures, reference
from test_native_regional_driver import artifacts
from test_structural_qa_rust import CASES, data

@pytest.mark.parametrize('change', [{'selected_ids': [7]}, {'extra': True}])
def test_invalid_operation_schema_is_rejected(worker, change):
    with RustWorkerSession(worker) as session:
        session.import_dataset('source', data('base'))
        with pytest.raises(ValueError):
            session.operation({'op': 'dataset_structural_qa', 'key': 'source', 'selected_ids': None, **change})
