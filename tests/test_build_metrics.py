import gzip
import json
from riverfahrplan.build_metrics import write_build_metrics


def test_summary_is_bounded_and_details_preserve_every_record(tmp_path):
    rivers = [{'wikidata_id': f'Q{i}', 'name': 'Fluss', 'status': 'ok',
               'seconds': float(i), 'preparation_seconds': .25,
               'render_seconds': .75, 'phase_seconds': {'model_stages_seconds': {'passages_seconds': .5}},
               'preparation_phase_seconds': {'subset_seconds': .125}}
              for i in range(150)]
    original = {'schema_version': 1, 'total_run_seconds': 42, 'rivers': rivers}
    write_build_metrics(tmp_path, original)
    summary = json.loads((tmp_path/'build-metrics.json').read_text())
    with gzip.open(tmp_path/'build-metrics-details.json.gz', 'rt') as stream:
        assert json.load(stream) == original
    assert len(summary['rivers']) == 100
    assert summary['river_count'] == 150
    assert [r['wikidata_id'] for r in summary['rivers']] == [f'Q{i}' for i in range(50,150)]
    assert summary['river_time_totals']['phase_seconds']['model_stages_seconds']['passages_seconds'] == 75
    assert summary['river_time_totals']['preparation_phase_seconds']['subset_seconds'] == 18.75
    assert summary['total_run_seconds'] == 42
    assert original['schema_version'] == 1
    # A subsequent empty build replaces both files and carries no stale records.
    write_build_metrics(tmp_path, {'schema_version':1, 'rivers':[]})
    assert json.loads((tmp_path/'build-metrics.json').read_text())['river_count'] == 0
    with gzip.open(tmp_path/'build-metrics-details.json.gz', 'rt') as stream:
        assert json.load(stream)['rivers'] == []
