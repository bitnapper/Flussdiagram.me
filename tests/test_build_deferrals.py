import json
import shutil
import pytest
from riverfahrplan.build_deferrals import BuildDeferrals
from riverfahrplan.resources import default_web_dir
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
