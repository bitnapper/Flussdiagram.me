import json
from types import SimpleNamespace

import pytest

from flussdiagramme import wikidata_tributaries as exporter


def setup_export(tmp_path, monkeypatch):
    source = tmp_path / 'river.json'; source.write_text('{}')
    model = SimpleNamespace(wikidata_id='Q1', entity_kind='river', name='Testfluss', branches=[])
    rows = [dict(name='Bach', qid='Q1', direction='Zufluss', property='P403', status='review', reason='Unklare Zuordnung')]
    captured = []
    monkeypatch.setattr(exporter, 'load_import_model', lambda *a, **kw: captured.append(kw['protected_paths']) or model)
    monkeypatch.setattr(exporter, '_source_coordinates', lambda *a, **kw: None)
    monkeypatch.setattr(exporter, 'identities', lambda *a: set())
    monkeypatch.setattr(exporter, 'relation_candidates', lambda *a: set())
    monkeypatch.setattr(exporter, 'fetch_entities', lambda *a, **kw: {})
    monkeypatch.setattr(exporter, 'build_export', lambda *a, **kw: ([], rows))
    args = ['--river-json', str(source), '--quickstatements', str(tmp_path / 'out.qs'), '--review', str(tmp_path / 'out.md')]
    return source, rows, captured, args


def test_additional_json_review_preserves_markdown_and_protected_paths(tmp_path, monkeypatch):
    _, rows, protected, args = setup_export(tmp_path, monkeypatch)
    target = tmp_path / 'review.json'
    assert exporter.main([*args, '--review-json', str(target)]) == 0
    assert json.loads(target.read_text()) == {'schema_version': 1, 'rows': rows}
    assert target.resolve() in protected[0]
    assert (tmp_path / 'out.md').is_file() and (tmp_path / 'out.qs').is_file()


def test_json_review_is_optional(tmp_path, monkeypatch):
    _, _, _, args = setup_export(tmp_path, monkeypatch)
    assert exporter.main(args) == 0
    assert not (tmp_path / 'review.json').exists()


@pytest.mark.parametrize('target_name', ['river.json', 'out.qs', 'out.md'])
def test_json_output_cannot_alias_input_or_another_output(tmp_path, monkeypatch, target_name):
    source, _, _, args = setup_export(tmp_path, monkeypatch)
    with pytest.raises(SystemExit):
        exporter.main([*args, '--review-json', str(tmp_path / target_name)])
    assert source.read_text() == '{}'
