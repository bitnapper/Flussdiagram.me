"""Real model/CLI/regional backend parity and cache invalidation."""
import json
from copy import deepcopy
from pathlib import Path
import shutil
import sys

import pytest

from riverfahrplan import cli, pipeline, regional, metadata, qa, geojson
from riverfahrplan.build_cache import backend_fingerprint, STATE_FILE
from riverfahrplan.resources import default_web_dir
from test_passage_nodes_rust import fixtures

worker = fixtures.worker
reference = fixtures.reference


def run_case(dataset, identity, directory, backend, worker):
    directory.mkdir()
    model = pipeline.process(identity, dataset, directory / "river.json", directory / "river.svg",
                             geojson_path=directory / "river.geojson", model_backend=backend,
                             rust_command=worker)
    return model.as_dict(), [(directory / name).read_bytes() for name in
                            ("river.json", "river.svg", "river.geojson")]


@pytest.mark.parametrize("name,filename,identity,old", reference.CASES)
@pytest.mark.parametrize("backend", ["rust", "compare", "native"])
def test_complete_pipeline_matches_python_artifacts(name, filename, identity, old, backend, worker, tmp_path):
    data = reference.load_case(filename, old)
    expected = run_case(data, identity, tmp_path / "python", "python", worker)
    assert run_case(data, identity, tmp_path / backend, backend, worker) == expected


def test_native_pipeline_does_not_use_python_qa_metadata_or_geojson(worker, monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        raise AssertionError("Python algorithm executed")
    data = reference.load_case("simple_river.json")
    expected = run_case(data, "QTEST", tmp_path / "python", "python", worker)
    monkeypatch.setattr(metadata, "collect_osm_metadata_python", forbidden)
    monkeypatch.setattr(qa, "collect_osm_qa_findings_python", forbidden)
    monkeypatch.setattr(geojson, "river_geojson_python", forbidden)
    assert run_case(data, "QTEST", tmp_path / "rust", "rust", worker) == expected


@pytest.mark.parametrize("case", ["base", "reverse", "two_components", "competing_external"])
@pytest.mark.parametrize("identity", ["QSOURCE", "QTARGET"])
def test_transfer_pipeline_retains_nested_json_field_order(case, identity, worker, tmp_path):
    from test_transfers_rust import data
    dataset = data(case)
    assert run_case(dataset, identity, tmp_path / "rust", "rust", worker) == run_case(dataset, identity, tmp_path / "python", "python", worker)


@pytest.mark.parametrize("fork", [False, True])
def test_alternate_side_routes_retain_nested_json_field_order(fork, worker, tmp_path):
    from test_side_point_events_rust import side_data
    dataset = side_data(fork)
    assert run_case(dataset, "QTEST", tmp_path / "rust", "rust", worker) == run_case(dataset, "QTEST", tmp_path / "python", "python", worker)


@pytest.mark.parametrize("jobs", [1, 2])
@pytest.mark.parametrize("backend", ["rust", "compare", "native"])
def test_regional_serial_and_parallel_model_backends(jobs, backend, worker, tmp_path):
    data = reference.load_case("simple_river.json")
    second = deepcopy(data.to_overpass_json())
    for item in second['elements']:
        item['id'] += 100000
        if item['type'] == 'node':
            item['lon'] += .1
        if 'nodes' in item:
            item['nodes'] = [node + 100000 for node in item['nodes']]
        for member in item.get('members', []):
            member['ref'] = int(member['ref']) + 100000
        if item.get('tags', {}).get('wikidata') == 'QTEST':
            item['tags']['wikidata'] = 'QOTHER'
    data.merge_json(second)
    snapshots = []
    for choice in ["python", backend]:
        root = tmp_path / choice
        result = regional.build_regional_site(data, root, default_web_dir(), wikidata_ids=["QTEST", "QOTHER"],
                    jobs=jobs, model_backend=choice, rust_command=worker)
        assert result["summary"]["failed_rivers"] == 0
        assert result['summary']['rendered_rivers'] == 2
        assert result["backends"]["components"]["model"] == choice
        snapshots.append([(root / path).read_bytes() for path in
                          ["rivers/QTEST/river.json", "rivers/QTEST/QTEST.svg", "rivers/QTEST/QTEST.geojson", "manifest.json"]])
    assert snapshots[0] == snapshots[1]


def test_native_cache_tracks_backend_and_worker_and_compare_recomputes(worker, tmp_path):
    data = reference.load_case("simple_river.json")
    root = tmp_path / "site"
    executable = tmp_path / "worker"
    shutil.copy2(worker, executable)
    def build(choice):
        return regional.build_regional_site(data, root, default_web_dir(), wikidata_ids=["QTEST"],
                    model_backend=choice, rust_command=executable, incremental=True)
    assert build("python")["summary"]["reused_rivers"] == 0
    assert build("rust")["summary"]["reused_rivers"] == 0
    assert build("rust")["summary"]["reused_rivers"] == 1
    state = json.loads((root / "rivers/QTEST" / STATE_FILE).read_text())
    assert state["backends"]["components"]["model"] == "rust"
    with executable.open("ab") as stream:
        stream.write(b"\ncache invalidation probe\n")
    assert build("rust")["summary"]["reused_rivers"] == 0
    assert build("compare")["summary"]["reused_rivers"] == 0
    assert build("compare")["summary"]["reused_rivers"] == 0
    assert build("python")["summary"]["reused_rivers"] == 0


def test_missing_worker_fails_before_publishing_or_using_cached_output(tmp_path):
    data = reference.load_case("simple_river.json")
    output = tmp_path / "river.json"
    output.write_bytes(b"previous")
    with pytest.raises(ValueError, match="rust-command"):
        pipeline.process("QTEST", data, output, tmp_path / "river.svg", model_backend="rust")
    assert output.read_bytes() == b"previous"
    with pytest.raises(ValueError, match="not found"):
        regional.build_regional_site(data, tmp_path / "site", default_web_dir(), model_backend="rust", rust_command="/absent/worker")
    assert not (tmp_path / "site").exists()


def test_native_resume_is_rejected_and_python_resume_recalculates_native_state(worker, tmp_path):
    data = reference.load_case("simple_river.json")
    options = dict(wikidata_ids=["QTEST"], rust_command=worker)
    with pytest.raises(ValueError, match="resume"):
        regional.build_regional_site(data, tmp_path, default_web_dir(), model_backend="rust", resume=True, **options)
    regional.build_regional_site(data, tmp_path, default_web_dir(), model_backend="rust", **options)
    result = regional.build_regional_site(data, tmp_path, default_web_dir(), resume=True, **options)
    assert result["summary"]["reused_rivers"] == 0


@pytest.mark.parametrize("backend", ["rust", "compare", "native"])
def test_cli_exports_with_selected_model_backend(backend, worker, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["riverfahrplan", "QTEST", "--osm-input",
        str(fixtures.ROOT / "tests/fixtures/simple_river.json"), "--model-backend", backend,
        "--rust-command", str(worker), "--river-json-output", str(tmp_path / "river.json"),
        "--svg-output", str(tmp_path / "river.svg"), "--geojson-output", str(tmp_path / "river.geojson"), "--quiet"])
    assert cli.main() == 0
    assert json.loads((tmp_path / "river.geojson").read_text())["schema_version"] == 2


def test_runtime_changes_invalidate_native_fingerprint(worker, monkeypatch, tmp_path):
    from riverfahrplan import passage_polygons, underground_flags
    library = tmp_path / "runtime.so"
    library.write_bytes(b"runtime one")
    monkeypatch.setattr(underground_flags, "proj_runtime", lambda: (str(library), "v1"))
    monkeypatch.setattr(passage_polygons, "geos_runtime", lambda: (str(library), "v1"))
    before = backend_fingerprint({"model": "rust"}, worker)
    library.write_bytes(b"runtime two")
    assert backend_fingerprint({"model": "rust"}, worker) != before


def test_repeated_diagnostics_preserve_each_original_field_order(worker):
    from test_model_qa_rust import prepared
    data, graph, model = prepared('diagnostics')
    for key in ('terminal_connection_diagnostics', 'incomplete_side_stream_paths'):
        original = model.metadata[key][0]
        model.metadata[key].append(dict(reversed(list(original.items()))))
    expected = qa.collect_osm_qa_findings(data, graph, model)
    actual = qa.collect_osm_qa_findings(data, graph, model, backend='rust', rust_command=worker)
    assert json.dumps([f.as_dict() for f in actual]) == json.dumps([f.as_dict() for f in expected])
