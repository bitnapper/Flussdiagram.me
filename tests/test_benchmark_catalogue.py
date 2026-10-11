import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location('benchmark_catalogue',
    Path(__file__).parents[1]/'scripts/benchmark-catalogue.py')
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)


def arguments(tmp_path):
    source = tmp_path/'input.json'
    source.write_bytes((Path(__file__).parent/'fixtures/simple_river.json').read_bytes())
    binary = tmp_path/'worker'
    binary.write_text('binary fingerprint placeholder')
    report = tmp_path/'report.json'
    return source, report, ['--osm-input', str(source), '--rust-command', str(binary),
                            '--output', str(report), '--runs', '1']


def test_existing_report_is_never_overwritten(tmp_path):
    _, report, args = arguments(tmp_path)
    report.write_text('previous report')
    with pytest.raises(SystemExit):
        benchmark.main(args)
    assert report.read_text() == 'previous report'


def test_mismatch_is_a_failed_measurement_without_successful_median(tmp_path, monkeypatch):
    _, report, args = arguments(tmp_path)
    original = benchmark.build_catalogue
    def altered(dataset, geometry_backend, **kwargs):
        result = original(dataset)
        if geometry_backend == 'rust':
            result['features'][0]['properties']['name'] = 'changed'
        return result
    monkeypatch.setattr(benchmark, 'build_catalogue', altered)
    assert benchmark.main(args) == 1
    result = json.loads(report.read_text())
    assert result['status'] == 'failed'
    assert 'output differs' in result['error']
    assert 'median_seconds' not in result


def test_input_change_invalidates_an_otherwise_matching_measurement(tmp_path, monkeypatch):
    source, report, args = arguments(tmp_path)
    original = benchmark.build_catalogue
    def changed(dataset, **kwargs):
        source.write_text(source.read_text()+' ')
        return original(dataset)
    monkeypatch.setattr(benchmark, 'build_catalogue', changed)
    assert benchmark.main(args) == 1
    result = json.loads(report.read_text())
    assert result['status'] == 'failed'
    assert result['error'] == 'input changed during measurement'
    assert 'median_seconds' not in result


def test_pbf_comparison_uses_regional_filter_and_records_input_scope(tmp_path, monkeypatch):
    source, report, args = arguments(tmp_path)
    args[0] = '--pbf-input'
    dataset = benchmark.OsmDataset()
    dataset.merge_json(json.loads(source.read_text()))
    calls = []
    def load(path, command, expressions):
        calls.append((path, command, expressions))
        return dataset
    original = benchmark.build_catalogue
    monkeypatch.setattr(benchmark, 'load_pbf_dataset', load)
    monkeypatch.setattr(benchmark, 'build_catalogue', lambda data, **kwargs: original(data))
    assert benchmark.main(args) == 0
    assert calls == [(source, 'osmium', benchmark.REGIONAL_FILTER_EXPRESSIONS)]
    result = json.loads(report.read_text())
    assert result['options']['pbf_filter_expressions'] == list(benchmark.REGIONAL_FILTER_EXPRESSIONS)
    assert 'w/waterway' in result['options']['pbf_filter_expressions']
    assert result['dataset_counts'] == {'nodes':5, 'ways':3, 'relations':1}
