import json
import shutil

import pytest

from riverfahrplan.build_deferrals import BuildDeferrals
from riverfahrplan.build_cache import DatasetFingerprints
from riverfahrplan.pipeline import load_dataset_file
from riverfahrplan.resources import default_web_dir
from riverfahrplan.regional import build_regional_site
from pathlib import Path

FIXTURE = Path(__file__).parent / 'fixtures' / 'simple_river.json'


def test_changed_data_requires_review_until_explicitly_accepted(tmp_path):
    output = tmp_path / 'dist'
    first = BuildDeferrals(output)
    assert first.result('Q258109', 'Kleine Schweimke', 'before')['status'] == 'deferred'
    first.save()
    second = BuildDeferrals(output)
    assert not second.result('Q258109', 'Kleine Schweimke', 'before')['review']['data_changed']
    changed = second.result('Q258109', 'Kleine Schweimke', 'after')
    assert changed['status'] == 'review_required'
    assert changed['review']['reviewed_data_fingerprint'] == 'before'
    second.save()
    assert BuildDeferrals(output).result('Q258109', 'Kleine Schweimke', 'after')['status'] == 'review_required'
    assert first.result('Q123', 'Other', 'before') is None


@pytest.mark.parametrize('jobs', [1, 2])
@pytest.mark.parametrize('river_id', ['Q258109', 'Q91891598'])
def test_regional_deferrals_skip_render_and_survive_cleanup(tmp_path, monkeypatch, jobs, river_id):
    from riverfahrplan import regional
    dataset = load_dataset_file(FIXTURE)
    for objects in [dataset.ways, dataset.relations]:
        for obj in objects.values():
            if obj.tags.get('wikidata') == 'QTEST':
                obj.tags['wikidata'] = river_id

    def unexpected_render(*args, **kwargs):
        raise AssertionError('Deferred watercourse must not render')

    monkeypatch.setattr(regional, '_render_river_case', unexpected_render)
    output = tmp_path / 'dist'
    options = dict(wikidata_ids=[river_id], jobs=jobs)
    first = build_regional_site(dataset, output, default_web_dir(), **options)
    assert first['summary']['failed_rivers'] == 0
    assert first['summary']['deferred_rivers'] == 1
    assert first['summary']['rendered_rivers'] == 0
    assert first['rivers'][0]['status'] == 'deferred'
    assert not (output / 'rivers' / river_id / 'river.json').exists()
    shutil.rmtree(output)
    second = build_regional_site(dataset, output, default_web_dir(), **options)
    assert second['rivers'][0]['review']['baseline_created'] is False
    # Geometry changes count, not just relation tags or render settings.
    next(iter(dataset.nodes.values())).lon += .001
    changed = build_regional_site(dataset, output, default_web_dir(), **options)
    assert changed['summary']['review_required_rivers'] == 1
    assert changed['summary']['failed_rivers'] == 0
    assert changed['rivers'][0]['review']['data_changed'] is True
    saved = json.loads(Path(changed['review_state_path']).read_text())
    assert saved['rivers'][river_id]['data_fingerprint'] == first['rivers'][0]['review']['current_data_fingerprint']


def test_notification_reports_deferrals_and_reviews(tmp_path, monkeypatch, capsys):
    import sys
    report = tmp_path / 'report.json'
    report.write_text(json.dumps({'summary': {
        'rendered_rivers': 10, 'failed_rivers': 0, 'requested_rivers': 12,
        'deferred_rivers': 1, 'review_required_rivers': 1,
    }}))
    script = (Path(__file__).parents[1] / 'scripts' / 'notify-job.sh').read_text()
    python = script.split("<<'PY'\n", 1)[1].split('\nPY\n', 1)[0]
    monkeypatch.setattr(sys, 'argv', ['notify', str(report)])
    exec(compile(python, 'notify-job.sh embedded Python', 'exec'), {})
    output = capsys.readouterr().out
    assert '1 zurückgestellt, 1 erneut prüfen' in output
    assert output.endswith('0\n')  # wrapper still receives the render-error count
