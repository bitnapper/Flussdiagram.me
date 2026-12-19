"""Real model/CLI/regional backend parity and cache invalidation."""
import json
from copy import deepcopy
from pathlib import Path
import shutil
import sys
import pytest
from flussdiagramme import cli
import native_test_api as qa
from flussdiagramme.resources import default_web_dir
from test_passage_nodes_rust import fixtures
worker = fixtures.worker
reference = fixtures.reference

def test_repeated_diagnostics_preserve_each_original_field_order(worker):
    from test_model_qa_rust import prepared
    data, graph, model = prepared('diagnostics')
    for key in ('terminal_connection_diagnostics', 'incomplete_side_stream_paths'):
        original = model.metadata[key][0]
        model.metadata[key].append(dict(reversed(list(original.items()))))
    expected = qa.collect_osm_qa_findings(data, graph, model)
    actual = qa.collect_osm_qa_findings(data, graph, model, backend='rust', rust_command=worker)
    assert json.dumps([f.as_dict() for f in actual]) == json.dumps([f.as_dict() for f in expected])
