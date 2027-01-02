import json
from pathlib import Path
import subprocess
import sys

from test_catalogue_pbf import FIXTURES, make_pbf, native_tools


def test_changed_data_requires_review_until_explicitly_accepted(tmp_path, native_tools):
    worker, osmium = native_tools
    data = json.loads((FIXTURES / 'simple_river.json').read_text())
    relation = next(element for element in data['elements'] if element['type'] == 'relation')
    relation['tags']['wikidata'] = 'Q258109'
    source = make_pbf(data, tmp_path / 'before.pbf', osmium)
    node = next(element for element in data['elements'] if element['type'] == 'node' and element['id'] == 3)
    node['lat'] += 0.001
    changed_source = make_pbf(data, tmp_path / 'after.pbf', osmium)

    config = tmp_path / 'runtime.json'
    config_script = Path(__file__).parents[1] / 'scripts' / 'create-native-runtime-config.py'
    subprocess.run([sys.executable, str(config_script), str(config)], check=True)
    review_state = tmp_path / 'review.json'

    def build(pbf, output, ident='Q258109'):
        run = subprocess.run([
            worker, '--native-build', '--runtime-config', str(config),
            '--pbf-input', str(pbf), '--osmium-command', osmium,
            '--river-id', ident, '--output', str(tmp_path / output),
            '--jobs', '1', '--review-state', str(review_state),
        ], capture_output=True, text=True, timeout=120)
        assert run.returncode == 0, run.stderr
        assert 'Privat' not in run.stdout + run.stderr
        row, = json.loads(run.stdout)['rivers']
        return row

    first = build(source, 'first')
    assert first['status'] == 'deferred'
    assert first['review']['baseline_created']
    baseline = review_state.read_bytes()

    unchanged = build(source, 'same')
    assert unchanged['status'] == 'deferred'
    assert not unchanged['review']['data_changed']
    assert not unchanged['review']['baseline_created']

    changed = build(changed_source, 'changed')
    assert changed['status'] == 'review_required'
    assert changed['review']['data_changed']
    assert changed['review']['reviewed_data_fingerprint'] == first['review']['reviewed_data_fingerprint']
    assert review_state.read_bytes() == baseline

    state = json.loads(baseline)
    state['decisions'] = {'Q258109': dict(category='other', reason='Neue Begründung')}
    state['annotations'] = {'Q258109': dict(note='Privat')}
    review_state.write_text(json.dumps(state))
    edited = build(source, 'edited')
    assert edited['reason'] == 'Neue Begründung'
    state['decisions'] = {}
    review_state.write_text(json.dumps(state))
    assert build(source, 'released')['status'] == 'ok'

    relation['tags']['wikidata'] = 'Q12345'
    added = make_pbf(data, tmp_path / 'added.pbf', osmium)
    state['decisions']['Q12345'] = dict(category='other', reason='Neuer Sonderfall')
    state['annotations']['Q12345'] = dict(note='Privat')
    review_state.write_text(json.dumps(state))
    new = build(added, 'new', 'Q12345')
    assert new['status'] == 'deferred' and new['review']['baseline_created']
    assert json.loads(review_state.read_text())['annotations'] == state['annotations']


def test_notification_reports_deferrals_and_reviews(tmp_path, capsys):
    from flussdiagramme.notification_report import print_summary, read_report
    report = tmp_path / 'report.json'
    report.write_text(json.dumps({'summary': {
        'rendered_rivers': 10, 'failed_rivers': 0, 'requested_rivers': 12,
        'deferred_rivers': 1, 'review_required_rivers': 1,
    }}))
    with report.open('rb') as stream:
        print_summary(read_report(stream))
    output = capsys.readouterr().out
    assert '1 zurückgestellt, 1 erneut prüfen' in output
    assert output.endswith('0\n')  # wrapper still receives the render-error count
