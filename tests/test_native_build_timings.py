"""Live diagnostics survive long builds without counting cached worker timings."""
import json

import pytest

from test_native_river_build import execute, prepare, worker, osmium, pbf_fixtures, reference


@pytest.mark.parametrize('workers', [1, 2])
@pytest.mark.parametrize('areas', [False, True])
def test_live_timings_and_cached_outputs(workers, areas, worker, osmium, tmp_path):
    data = reference.load_case('simple_river.json')
    source = pbf_fixtures.make_pbf(data.to_overpass_json(), tmp_path/'input.pbf', osmium)
    output = tmp_path/'native'
    plan = prepare.plan([source], ['QTEST', 'QABSENT'], output, osmium_command=osmium,
                        workers=workers, batch_size=1, areas=areas)
    result = execute(worker, plan)
    assert result.returncode == 2, result.stderr
    report = json.loads(result.stdout)
    assert report['summary'] == dict(requested=2, rendered=1, failed=1)
    prefix = 'Rust: timing interval (seconds; worker sums overlap): '
    windows = [json.loads(line[len(prefix):]) for line in result.stderr.splitlines()
               if line.startswith(prefix)]
    assert len(windows) == 2
    live = report['live_timings']
    for kind, totals in live.items():
        for name, value in totals.items():
            assert value >= 0
            assert sum(w[kind].get(name, 0) for w in windows) == pytest.approx(value)
    assert live['wall_seconds']['model_batch'] == pytest.approx(sum(b['seconds'] for b in report['batches']))
    phases = report['rivers'][0]['phase_seconds']
    for name in ('river_json', 'svg', 'files_and_hashes', 'area_enrichment', 'publication'):
        assert name in phases
        assert live['job_phase_seconds'][name] == phases[name]
    assert (phases['area_enrichment'] > 0) == areas
    files = {p.name: p.read_bytes() for p in (output/'rivers/QTEST').glob('river.*')}
    plan['incremental'] = True
    result = execute(worker, plan)
    assert result.returncode == 2, result.stderr
    report = json.loads(result.stdout)
    assert report['cache']['reused'] == 1
    assert report['rivers'][0]['phase_seconds'] == {}
    assert 'svg' not in report['live_timings']['job_phase_seconds']
    assert 'publish_checkpoint' not in report['live_timings']['wall_seconds']
    assert files == {p.name: p.read_bytes() for p in (output/'rivers/QTEST').glob('river.*')}
    assert report == json.loads((output/'build-report.json').read_text())
